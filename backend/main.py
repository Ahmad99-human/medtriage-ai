import os
import re
import json
import base64
import hashlib
import secrets
from typing import Optional
import joblib
import numpy as np
import pandas as pd
from datetime import datetime, timedelta
from dotenv import load_dotenv
from scipy.sparse import hstack, csr_matrix
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
from fastapi import FastAPI, UploadFile, File, Form, Depends, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from groq import Groq
from sqlalchemy import create_engine, Column, String, Integer, Text, DateTime, Boolean, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base, Session

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
# Groq models. Change them in .env if Groq retires a model (Llama 4 Scout was shut down on 17 July 2026).
CHAT_MODEL = os.getenv("CHAT_MODEL", "openai/gpt-oss-120b")
OCR_MODEL = os.getenv("OCR_MODEL", "qwen/qwen3.8-27b")
MAX_LAB_IMAGE_MB = 4
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./medtriage.db")

# Doctor account seeded on first run. Change these in .env.
DOCTOR_USERNAME = os.getenv("DOCTOR_USERNAME", "doctor")
DOCTOR_PASSWORD = os.getenv("DOCTOR_PASSWORD", "doctor123")
DOCTOR_NAME = os.getenv("DOCTOR_NAME", "Dr. Ayesha Khan")
DOCTOR_SPECIALTY = os.getenv("DOCTOR_SPECIALTY", "General OPD")
# Reception desk account, also seeded on first run.
RECEPTION_USERNAME = os.getenv("RECEPTION_USERNAME", "reception")
RECEPTION_PASSWORD = os.getenv("RECEPTION_PASSWORD", "reception123")
RECEPTION_NAME = os.getenv("RECEPTION_NAME", "Reception Desk")
SESSION_HOURS = 12
# Letters and digits that are hard to confuse on a printed slip (no 0/O, 1/I/L)
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class PatientRecord(Base):
    __tablename__ = "patients"

    token = Column(String, primary_key=True, index=True)
    name = Column(String, default="Walk-in Patient")
    age = Column(Integer, default=36)
    wait_estimate = Column(String, default="12 mins")
    urgency = Column(String, default="Moderate")
    symptom_type = Column(String, default="Awaiting input...")
    symptom_duration = Column(String, default="Awaiting input...")
    symptom_severity = Column(String, default="Awaiting input...")
    candidate_conditions = Column(Text, default="[]")
    lab_results = Column(Text, default="[]")
    doctor_decision = Column(Text, nullable=True)
    phone = Column(String, nullable=True)
    gender = Column(String, nullable=True)
    access_code = Column(String, nullable=True)   # secret code printed on the token slip
    created_at = Column(String, nullable=True)    # ISO time the patient was registered


class Doctor(Base):
    __tablename__ = "doctors"

    username = Column(String, primary_key=True, index=True)
    full_name = Column(String, nullable=False)
    specialty = Column(String, default="General OPD")
    password_hash = Column(String, nullable=False)
    role = Column(String, default="doctor")       # "doctor" or "reception"


class DoctorSession(Base):
    __tablename__ = "doctor_sessions"

    session_token = Column(String, primary_key=True, index=True)
    username = Column(String, index=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)


class Message(Base):
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    patient_token = Column(String, index=True, nullable=False)
    sender = Column(String, nullable=False)  # "doctor" or "patient"
    sender_name = Column(String, default="")
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.now)
    is_read = Column(Boolean, default=False)


Base.metadata.create_all(bind=engine)


def ensure_columns():
    """Add columns introduced after the first release to an existing database (keeps old data)."""
    new_columns = {
        "patients": {"phone": "VARCHAR", "gender": "VARCHAR", "access_code": "VARCHAR", "created_at": "VARCHAR"},
        "doctors": {"role": "VARCHAR"},
    }
    insp = inspect(engine)
    with engine.begin() as conn:
        for table, cols in new_columns.items():
            existing = {c["name"] for c in insp.get_columns(table)}
            for col, col_type in cols.items():
                if col not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}"))


ensure_columns()


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt = stored.split("$", 1)[0]
    return secrets.compare_digest(hash_password(password, salt), stored)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def seed_initial_patients():
    db = SessionLocal()
    if db.query(PatientRecord).count() == 0:
        sample_patients = [
            PatientRecord(
                token="T-101",
                name="Ali Raza",
                age=48,
                wait_estimate="6 mins",
                urgency="High Priority",
                symptom_type="Severe Chest Tightness, Shortness of Breath",
                symptom_duration="2 Hours",
                symptom_severity="9/10 (High)",
                candidate_conditions=json.dumps(["Hypertension (54.0%)", "Bronchial Asthma (28.5%)"]),
                lab_results=json.dumps([
                    {"test": "Troponin-I", "value": "0.08 ng/mL", "range": "< 0.04", "status": "Abnormal (High)"},
                    {"test": "Hemoglobin", "value": "14.1 g/dL", "range": "13.2 - 16.6", "status": "Normal"}
                ]),
                doctor_decision=None
            ),
            PatientRecord(
                token="T-102",
                name="Fatima Noor",
                age=29,
                wait_estimate="15 mins",
                urgency="Moderate",
                symptom_type="Migraine, Mild Nausea",
                symptom_duration="2 Days",
                symptom_severity="5/10 (Moderate)",
                candidate_conditions=json.dumps(["Migraine (68.2%)", "Cervical Spondylosis (14.5%)"]),
                lab_results=json.dumps([
                    {"test": "Hemoglobin", "value": "12.4 g/dL", "range": "12.0 - 15.5", "status": "Normal"}
                ]),
                doctor_decision=None
            )
        ]
        db.add_all(sample_patients)
        db.commit()
    db.close()

def seed_doctor_account():
    db = SessionLocal()
    if db.query(Doctor).count() == 0:
        db.add(Doctor(
            username=DOCTOR_USERNAME,
            full_name=DOCTOR_NAME,
            specialty=DOCTOR_SPECIALTY,
            password_hash=hash_password(DOCTOR_PASSWORD),
            role="doctor",
        ))
        db.commit()
    db.close()

def seed_reception_account():
    db = SessionLocal()
    if not db.get(Doctor, RECEPTION_USERNAME):
        db.add(Doctor(
            username=RECEPTION_USERNAME,
            full_name=RECEPTION_NAME,
            specialty="OPD Reception",
            password_hash=hash_password(RECEPTION_PASSWORD),
            role="reception",
        ))
        db.commit()
    db.close()

seed_initial_patients()
seed_doctor_account()
seed_reception_account()

BACKEND_VERSION = "2.3 (lab reader fits free plan)"
app = FastAPI(title="MedTriage AI Cloud Backend", version=BACKEND_VERSION)
print(f"MedTriage backend {BACKEND_VERSION} is starting: reception desk and access codes are enabled.")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

groq_client = Groq(api_key=GROQ_API_KEY)

triage_bundle = joblib.load("triage_model_bundle.joblib")
waittime_bundle = joblib.load("waittime_model_bundle.joblib")

tfidf = triage_bundle["tfidf"]
urgency_model = triage_bundle["urgency_model"]
disease_model = triage_bundle["disease_model"]
urgency_encoder = triage_bundle["urgency_encoder"]
disease_encoder = triage_bundle["disease_encoder"]
red_flag_keywords = triage_bundle["red_flag_keywords"]
stop_words = set(triage_bundle.get("stop_words", ENGLISH_STOP_WORDS)) - {"no", "not", "nor", "never", "without", "cannot"}

waittime_model = waittime_bundle["waittime_model"]
wait_feature_cols = waittime_bundle["feature_cols"]
default_avg_dur = waittime_bundle["default_avg_dur"]

class ChatRequest(BaseModel):
    token: str
    message: str
    history: list = []
    code: str = ""

class RegisterRequest(BaseModel):
    name: str
    age: int
    gender: Optional[str] = None
    phone: Optional[str] = None

class VerifyRequest(BaseModel):
    token: str
    code: str = ""

class DecisionRequest(BaseModel):
    token: str
    diagnosis: str
    action: str
    notes: str

class LoginRequest(BaseModel):
    username: str
    password: str

class MessageRequest(BaseModel):
    text: str

def clean_clinical_text(text: str) -> str:
    words = "".join(ch if ch.isalpha() or ch.isspace() else " " for ch in str(text).lower()).split()
    return " ".join([w for w in words if w not in stop_words and len(w) > 1])

def extract_red_flags(text: str) -> csr_matrix:
    t = text.lower()
    flags = [[int(any(kw in t for kw in keywords)) for keywords in red_flag_keywords.values()]]
    return csr_matrix(flags)

def run_ml_triage(english_symptom_summary: str, queue_pos: int, age: int = 38):
    cleaned = clean_clinical_text(english_symptom_summary)
    vec = tfidf.transform([cleaned])
    flags = extract_red_flags(cleaned)
    features = hstack([vec, flags])

    urg_idx = urgency_model.predict(features)[0]
    predicted_urgency = urgency_encoder.inverse_transform([urg_idx])[0]

    dis_probs = disease_model.predict_proba(features)[0]
    top3_idx = np.argsort(dis_probs)[::-1][:3]
    top3_conditions = [
        f"{disease_encoder.inverse_transform([i])[0]} ({round(float(dis_probs[i]) * 100, 1)}%)"
        for i in top3_idx
    ]

    now = datetime.now()
    wait_row = pd.DataFrame([{
        "queue_position": queue_pos,
        "in_consult": 1 if queue_pos > 0 else 0,
        "elapsed_in_room": 6.0 if queue_pos > 0 else 0.0,
        "prev_avg_dur": default_avg_dur,
        "checkin_hour": now.hour + now.minute / 60.0,
        "arrival_offset_mins": -5.0,
        "day_of_week": now.weekday(),
        "age": age,
        "scheduling_interval": 3,
    }])[wait_feature_cols]

    est_wait = round(float(np.clip(waittime_model.predict(wait_row)[0], 2.0, 120.0)))
    return predicted_urgency, top3_conditions, est_wait

SYSTEM_PROMPT = """
You are the intake assistant inside a hospital OPD in Lahore, Pakistan.

IMPORTANT CONTEXT: The patient (or a relative typing for them) has ALREADY checked in
at THIS hospital with a token number and is waiting in the OPD queue. A doctor here will
see them. Everything you collect is sent straight to that doctor's dashboard.

WHO IS THE PATIENT:
- The person typing may be the patient OR a friend/relative typing for them
  (e.g. "mera dost", "meri ammi", "my brother", "mere bete ko").
- If someone else is the patient, ALWAYS ask about THAT person in the third person
  ("Aapke dost ko kahan chot lagi hai?", "Kya aapki ammi ko bukhar hai?"),
  never "aap ko". Keep this for the whole conversation unless they say otherwise.
- Write "suggestions" from the typer's point of view about the patient
  (e.g. "Usay sar par chot lagi hai", not "Mujhe chot lagi hai").
- In extracted_summary.type and english_clinical_text, describe the patient's symptoms and
  mention who reported them if it is not the patient (e.g. "Fell down stairs, pain in leg
  (reported by friend)").

Your only jobs:
1. Collect (1) main symptoms, (2) duration, (3) severity. Ask ONE short question at a time.
2. Keep the patient calm and tell them their information is going to the doctor.
3. For a fall, accident or injury, first ask about danger signs: head injury, loss of
   consciousness, vomiting, heavy bleeding, or being unable to move a limb. Then ask where
   it hurts.

Rules:
- NEVER tell the patient to go to a hospital, ER or clinic, or to call an ambulance.
  They are already inside the hospital.
- NEVER diagnose, name diseases, or suggest medicines.
- If the patient describes a danger sign (loss of consciousness, head injury, chest pain,
  difficulty breathing, seizure/fits, heavy bleeding, signs of stroke, severe allergic
  reaction), set "emergency": true. Your reply must say their case has been marked URGENT
  for the doctor, and that they should immediately tell the nearest nurse or the reception
  desk. Keep it calm and short.
- Reply in the same language style as the patient (English or Roman Urdu), 1-2 sentences.
- "suggestions" must be 3 short ANSWERS the patient could give to YOUR question, written as
  the patient would say them (e.g. "Kal raat se", "Bohat tez dard hai"). Never put advice or
  actions in suggestions.

Always respond strictly in valid JSON with this exact schema:
{
  "reply": "Your short reply to the patient",
  "suggestions": ["Possible patient answer 1", "Possible patient answer 2", "Possible patient answer 3"],
  "extracted_summary": {
    "type": "Extracted symptom type or 'Awaiting input...'",
    "duration": "Extracted duration or 'Awaiting input...'",
    "severity": "Extracted severity or 'Awaiting input...'"
  },
  "english_clinical_text": "Concise English clinical description of ALL symptoms so far, for ML classification",
  "severity_level": "unknown | mild | moderate | severe",
  "emergency": false
}

severity_level rules: "severe" = 7-10 out of 10, or words like severe, unbearable, bohat tez,
shadeed, bardasht se bahar. "moderate" = 4-6 out of 10, or theek theek, kaafi. "mild" = 1-3,
or halka, thoda sa. "unknown" until the patient has told you how bad it is.
"""

# Danger signs that always send a patient to the top of the doctor's queue,
# whatever the ML model predicts (the training data has no emergency cases).
RED_FLAG_TERMS = [
    "unconscious", "loss of consciousness", "lost consciousness", "fainted",
    "behosh", "behoshi", "behshi", "beyhosh", "bayhosh", "behush",
    "head injury", "sar par chot", "sir par chot", "sar pe chot", "sir pe chot",
    "chest pain", "seene mein dard", "seene me dard", "seenay mein dard",
    "can't breathe", "cannot breathe", "difficulty breathing", "shortness of breath",
    "saans nahi", "saans lene mein mushkil", "saans lene me mushkil",
    "seizure", "fits", "daura", "dora para",
    "heavy bleeding", "bohat khoon", "bohot khoon",
    "stroke", "paralysis", "falij",
    "anaphylaxis", "throat swelling", "gala band",
]

_RED_FLAG_RE = re.compile(r"\b(" + "|".join(re.escape(t) for t in RED_FLAG_TERMS) + r")")

def has_red_flag(*texts) -> bool:
    t = " ".join(str(x) for x in texts if x).lower()
    return bool(_RED_FLAG_RE.search(t))

URGENCY_RANK = {"Low": 0, "Moderate": 1, "High Priority": 2}
SEVERITY_FLOOR = {"severe": "High Priority", "moderate": "Moderate"}

_SEVERE_WORDS = re.compile(r"\b(severe|unbearable|excruciating|worst|bohat tez|bohot tez|shadeed|bardasht se bahar|bahut tez)\b")
_MODERATE_WORDS = re.compile(r"\b(moderate|kaafi|kafi|theek theek)\b")
_SCORE = re.compile(r"\b(10|[0-9])\s*(?:/|out of|mein se|me se)\s*10\b")

def severity_level_from(ai_level, severity_text) -> str:
    """Normalise severity: trust the LLM's level, fall back to reading the summary text."""
    level = str(ai_level or "").strip().lower()
    if level in ("mild", "moderate", "severe"):
        return level
    t = str(severity_text or "").lower()
    m = _SCORE.search(t)
    if m:
        n = int(m.group(1))
        return "severe" if n >= 7 else "moderate" if n >= 4 else "mild"
    if _SEVERE_WORDS.search(t):
        return "severe"
    if _MODERATE_WORDS.search(t):
        return "moderate"
    return "unknown"

def combine_urgency(ml_urgency: str, severity_level: str, emergency: bool):
    """Final urgency = the highest of: ML prediction, severity floor, emergency rule."""
    final, source = ml_urgency, "ml_model"
    floor = SEVERITY_FLOOR.get(severity_level)
    if floor and URGENCY_RANK.get(floor, 0) > URGENCY_RANK.get(final, 0):
        final, source = floor, "reported_severity"
    if emergency and final != "High Priority":
        final, source = "High Priority", "danger_sign"
    elif emergency:
        source = "danger_sign"
    return final, source

def format_patient(record: PatientRecord):
    return {
        "token": record.token,
        "name": record.name,
        "age": record.age,
        "waitEstimate": record.wait_estimate,
        "urgency": record.urgency,
        "symptoms": {
            "type": record.symptom_type,
            "duration": record.symptom_duration,
            "severity": record.symptom_severity,
        },
        "candidateConditions": json.loads(record.candidate_conditions or "[]"),
        "labResults": json.loads(record.lab_results or "[]"),
        "decision": json.loads(record.doctor_decision) if record.doctor_decision else None,
        "phone": record.phone,
        "gender": record.gender,
        "registeredAt": record.created_at,
    }

def format_message(msg: Message):
    return {
        "id": msg.id,
        "sender": msg.sender,
        "senderName": msg.sender_name,
        "text": msg.text,
        "createdAt": msg.created_at.isoformat(timespec="seconds") if msg.created_at else None,
        "read": bool(msg.is_read),
    }

def count_unread(db: Session, token: str, from_sender: str) -> int:
    return db.query(Message).filter(
        Message.patient_token == token,
        Message.sender == from_sender,
        Message.is_read == False,  # noqa: E712
    ).count()

def thread_for(db: Session, token: str, mark_read_from: Optional[str] = None):
    msgs = db.query(Message).filter(Message.patient_token == token).order_by(Message.created_at, Message.id).all()
    if mark_read_from:
        changed = False
        for m in msgs:
            if m.sender == mark_read_from and not m.is_read:
                m.is_read = True
                changed = True
        if changed:
            db.commit()
    return [format_message(m) for m in msgs]

def staff_role(doc: Doctor) -> str:
    return doc.role or "doctor"   # accounts created before roles existed are doctors

def format_doctor(doc: Doctor):
    return {"username": doc.username, "name": doc.full_name, "specialty": doc.specialty, "role": staff_role(doc)}

def staff_from_header(authorization: Optional[str], db: Session) -> Optional[Doctor]:
    """The signed-in staff account for this request, or None."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    session = db.get(DoctorSession, authorization.removeprefix("Bearer ").strip())
    if not session or session.expires_at < datetime.now():
        return None
    return db.get(Doctor, session.username)

def require_staff(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)) -> Doctor:
    """Any signed-in hospital staff: doctor or reception."""
    staff = staff_from_header(authorization, db)
    if not staff:
        raise HTTPException(status_code=401, detail="Sign in required")
    return staff

def require_doctor(staff: Doctor = Depends(require_staff)) -> Doctor:
    """Doctors only: the queue, decisions and doctor messages."""
    if staff_role(staff) != "doctor":
        raise HTTPException(status_code=403, detail="Doctors only")
    return staff

def check_patient_access(db: Session, token: str, code: Optional[str]) -> PatientRecord:
    """A patient may only open their own record: token must exist and the slip code must match."""
    record = db.query(PatientRecord).filter(PatientRecord.token == token.strip().upper()).first()
    if not record:
        raise HTTPException(status_code=404, detail="Token not found. Please check your slip or ask at reception.")
    if record.access_code and (code or "").strip().upper() != record.access_code:
        raise HTTPException(status_code=403, detail="That code does not match this token.")
    return record

def next_token(db: Session) -> str:
    numbers = [int(m.group(1)) for (t,) in db.query(PatientRecord.token).all() if (m := re.fullmatch(r"T-(\d+)", t or ""))]
    return f"T-{max(numbers + [100]) + 1}"

@app.get("/")
def health_check():
    return {"status": "MedTriage AI Backend Running", "version": BACKEND_VERSION, "database": "Connected"}

# ---------- Doctor authentication ----------

@app.post("/api/doctor/login")
def doctor_login(req: LoginRequest, db: Session = Depends(get_db)):
    doctor = db.get(Doctor, req.username.strip().lower())
    if not doctor or not verify_password(req.password, doctor.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect username or password")
    db.query(DoctorSession).filter(DoctorSession.expires_at < datetime.now()).delete()
    session = DoctorSession(
        session_token=secrets.token_urlsafe(32),
        username=doctor.username,
        expires_at=datetime.now() + timedelta(hours=SESSION_HOURS),
    )
    db.add(session)
    db.commit()
    return {"sessionToken": session.session_token, "doctor": format_doctor(doctor)}

@app.get("/api/doctor/me")
def doctor_me(doctor: Doctor = Depends(require_staff)):
    return {"doctor": format_doctor(doctor)}

@app.post("/api/doctor/logout")
def doctor_logout(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    if authorization and authorization.startswith("Bearer "):
        db.query(DoctorSession).filter(
            DoctorSession.session_token == authorization.removeprefix("Bearer ").strip()
        ).delete()
        db.commit()
    return {"status": "signed_out"}

@app.post("/api/chat")
def chat_intake(req: ChatRequest, db: Session = Depends(get_db)):
    check_patient_access(db, req.token, req.code)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    # Send enough history that the AI remembers who the patient is (e.g. "mera dost")
    for msg in req.history[-20:]:
        role = "user" if msg.get("sender") == "patient" else "assistant"
        messages.append({"role": role, "content": msg.get("text", "")})
    messages.append({"role": "user", "content": req.message})

    completion = groq_client.chat.completions.create(
        model=CHAT_MODEL,
        messages=messages,
        response_format={"type": "json_object"},
        temperature=0.4,
    )

    ai_json = json.loads(completion.choices[0].message.content)
    english_text = ai_json.get("english_clinical_text") or req.message
    total_patients = db.query(PatientRecord).count()

    record = db.query(PatientRecord).filter(PatientRecord.token == req.token).first()
    queue_pos = total_patients if record else total_patients + 1

    urgency, conditions, wait_mins = run_ml_triage(english_text, queue_pos, record.age if record and record.age else 38)
    summary = ai_json.get("extracted_summary", {})

    # Safety override: danger signs always go to the top of the doctor's queue.
    # Checks the AI's flag, this message, the summary, and what was recorded earlier.
    emergency = bool(ai_json.get("emergency")) or has_red_flag(
        english_text,
        req.message,
        json.dumps(summary),
        record.symptom_type if record else "",
    )
    severity_level = severity_level_from(ai_json.get("severity_level"), summary.get("severity", ""))
    ml_urgency = urgency
    urgency, urgency_source = combine_urgency(ml_urgency, severity_level, emergency)

    if not record:
        record = PatientRecord(token=req.token, name=f"Walk-in Patient ({req.token})", age=36)
        db.add(record)

    record.wait_estimate = f"{wait_mins} mins"
    record.urgency = urgency
    record.symptom_type = summary.get("type", english_text)
    record.symptom_duration = summary.get("duration", "Recent")
    record.symptom_severity = summary.get("severity", "Moderate")
    record.candidate_conditions = json.dumps(conditions)
    db.commit()

    return {
        "reply": ai_json.get("reply", "Shukriya, mazeed batayein?"),
        "suggestions": ai_json.get("suggestions", []),
        "summary": summary,
        "triage": {
            "urgency": urgency,
            "conditions": conditions,
            "wait_mins": wait_mins,
            "queue_position": queue_pos,
            "emergency": emergency,
            "ml_urgency": ml_urgency,
            "severity_level": severity_level,
            "urgency_source": urgency_source,
        },
    }

# ---------- Lab report verification (our own rule layer on top of the vision model) ----------

ALLOWED_LAB_STATUS = {"Normal", "Abnormal (High)", "Abnormal (Low)", "Manual Verification Required"}
_NUM = r"[-+]?\d+(?:\.\d+)?"

def _first_number(text):
    m = re.search(_NUM, str(text or "").replace(",", ""))
    return float(m.group()) if m else None

def parse_reference_range(text):
    """'4.5 - 11.0', '4.5–11', '4.5 to 11', '< 0.04', '<=200', '> 60' -> (low, high); None if unreadable."""
    t = str(text or "").replace(",", "").replace("–", "-").replace("—", "-").replace("≤", "<=").replace("≥", ">=").lower().strip()
    m = re.search(rf"({_NUM})\s*(?:-|to)\s*({_NUM})", t)
    if m:
        low, high = float(m.group(1)), float(m.group(2))
        return (min(low, high), max(low, high))
    m = re.search(rf"(?:<=?|up to|less than|below)\s*({_NUM})", t)
    if m:
        return (None, float(m.group(1)))
    m = re.search(rf"(?:>=?|more than|above)\s*({_NUM})", t)
    if m:
        return (float(m.group(1)), None)
    return None

def status_from_range(value, ref_range):
    """Decide Normal / High / Low from the numbers themselves. None when it can't be decided."""
    v = _first_number(value)
    r = parse_reference_range(ref_range)
    if v is None or r is None:
        return None
    low, high = r
    if high is not None and v > high:
        return "Abnormal (High)"
    if low is not None and v < low:
        return "Abnormal (Low)"
    return "Normal"

def verify_lab_results(labs):
    """The vision model reads the report; this code re-checks every value against its range.
    statusSource tells the doctor which one decided the flag."""
    checked = []
    for lab in labs if isinstance(labs, list) else []:
        if not isinstance(lab, dict) or not lab.get("test"):
            continue
        ai_status = str(lab.get("status", "")).strip()
        if ai_status not in ALLOWED_LAB_STATUS:
            ai_status = "Manual Verification Required"
        rule_status = None if ai_status == "Manual Verification Required" else status_from_range(lab.get("value"), lab.get("range"))
        checked.append({
            "test": str(lab.get("test", "")).strip(),
            "value": str(lab.get("value", "")).strip(),
            "range": str(lab.get("range", "")).strip(),
            "status": rule_status or ai_status,
            "aiStatus": ai_status,
            "statusSource": "range check" if rule_status else "ai",
            "corrected": bool(rule_status and rule_status != ai_status),
        })
    return checked

# ---------- Reading lab images ----------

def extract_json_object(text: str) -> dict:
    """Pulls the JSON object out of a model reply, even if it added thinking or ``` fences around it."""
    if not text:
        raise ValueError("empty reply from the vision model")
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("the vision model did not return JSON")
        return json.loads(text[start:end + 1])

def short_error(exc: Exception) -> str:
    msg = str(getattr(exc, "message", "") or exc)
    status = getattr(exc, "status_code", None)
    msg = re.sub(r"\s+", " ", msg).strip()
    if len(msg) > 160:
        msg = msg[:157] + "..."
    return f"{status}: {msg}" if status else (msg or exc.__class__.__name__)

def shrink_data_url(image_url: str, max_side: int = 1280) -> str:
    """Re-encodes the image smaller (needs Pillow). Returns the original if Pillow is missing."""
    try:
        from io import BytesIO
        from PIL import Image
    except ImportError:
        return image_url
    raw = base64.b64decode(image_url.split(",", 1)[1])
    img = Image.open(BytesIO(raw))
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    out = BytesIO()
    img.save(out, format="JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("utf-8")

def read_lab_image(prompt: str, image_url: str, token: str) -> dict:
    """
    Reads a lab report photo with the Groq vision model, staying inside the free plan (8K tokens per minute):
      - thinking is switched off and the reply is capped, so the request stays small
      - if Groq says the request is too large, the photo is shrunk and the reply cap lowered, then retried
      - if strict JSON mode fails, it retries as plain text and the JSON is cut out of the reply
    """
    use_json, use_reasoning_off, max_tokens, shrunk = True, True, 2048, False
    last_exc: Exception = RuntimeError("no attempt made")
    for attempt in range(5):
        extra = {}
        if use_json:
            extra["response_format"] = {"type": "json_object"}
        if use_reasoning_off:
            extra["reasoning_effort"] = "none"
            if use_json:
                extra["reasoning_format"] = "hidden"
        try:
            res = groq_client.chat.completions.create(
                model=OCR_MODEL,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": image_url}},
                    ],
                }],
                temperature=0.1,
                max_completion_tokens=max_tokens,
                **extra,
            )
            parsed = extract_json_object(res.choices[0].message.content or "")
            if not isinstance(parsed, dict):
                raise ValueError("the vision model returned a list, not an object")
            return parsed
        except Exception as exc:
            last_exc = exc
            msg = str(exc).lower()
            status = getattr(exc, "status_code", None)
            print(f"[ocr-lab] attempt {attempt + 1} failed for {token}: {short_error(exc)}")
            if "too large" in msg or status == 413:
                if shrunk and max_tokens <= 1024:
                    break
                if not shrunk:
                    image_url, shrunk = shrink_data_url(image_url), True
                max_tokens = 1024 if max_tokens <= 1536 else 1536
            elif status == 429:
                break  # real per-minute / per-day limit: retrying now only burns the quota
            elif status == 400 and "reasoning" in msg and use_reasoning_off:
                use_reasoning_off = False
            elif use_json:
                use_json = False
            else:
                break
    raise last_exc

def friendly_lab_error(exc: Exception) -> str:
    msg = str(exc).lower()
    status = getattr(exc, "status_code", None)
    if "too large" in msg:
        return "The photo is too big for the free AI plan. Crop it to just the results table and try again."
    if status == 429:
        return "The AI reader is busy (free plan limit). Wait one minute and try again."
    if status == 401:
        return "The AI key is not valid. Check GROQ_API_KEY in the backend .env file."
    return f"The report could not be read ({short_error(exc)}). Try again, or ask the lab desk to upload it."

@app.post("/api/ocr-lab")
async def upload_lab_report(
    token: str = Form(...),
    file: UploadFile = File(...),
    code: str = Form(""),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    # Lab/hospital staff may upload for any registered token; a patient needs their slip code.
    token = token.strip().upper()
    if staff_from_header(authorization, db):
        if not db.query(PatientRecord).filter(PatientRecord.token == token).first():
            raise HTTPException(status_code=404, detail="Token not found. Register the patient at reception first.")
    else:
        check_patient_access(db, token, code)
    image_bytes = await file.read()
    if len(image_bytes) > MAX_LAB_IMAGE_MB * 1024 * 1024:
        return JSONResponse(
            status_code=413,
            content={"status": "error", "detail": f"The photo is larger than {MAX_LAB_IMAGE_MB} MB. Take it again at a lower size, or crop it to the report."},
        )
    b64_img = base64.b64encode(image_bytes).decode("utf-8")
    mime_type = file.content_type or "image/png"

    ocr_prompt = """
    Extract all laboratory test names, measured values with units, and reference ranges from this lab report image.
    Compare each value against its reference range and set status strictly to one of:
    "Normal", "Abnormal (High)", "Abnormal (Low)", or "Manual Verification Required" if blurred/unreadable.
    Read every row of the table. Do not explain anything; reply with only the JSON object, no other text.
    Keep "value" and "range" short, exactly as printed.
    Respond strictly in JSON format:
    {
      "labResults": [
        {"test": "WBC Count", "value": "14.8 x10^3/uL", "range": "4.5 - 11.0", "status": "Abnormal (High)"}
      ]
    }
    """

    image_url = f"data:{mime_type};base64,{b64_img}"
    try:
        parsed = read_lab_image(ocr_prompt, image_url, token)
        extracted_labs = verify_lab_results(parsed.get("labResults", []))
    except Exception as exc:
        print(f"[ocr-lab] {OCR_MODEL} failed for {token}: {short_error(exc)}")
        # Never save placeholder values into a patient's record: the doctor would read them as real.
        return JSONResponse(
            status_code=502,
            content={"status": "error", "detail": friendly_lab_error(exc)},
        )

    if not extracted_labs:
        return JSONResponse(
            status_code=422,
            content={"status": "error", "detail": "No lab values were found in this image. Upload a clearer photo of the report."},
        )

    record = db.query(PatientRecord).filter(PatientRecord.token == token).first()
    record.lab_results = json.dumps(extracted_labs)
    db.commit()

    return {"status": "success", "token": token, "labResults": extracted_labs}

# ---------- Doctor-only endpoints ----------

@app.get("/api/queue")
def get_queue(db: Session = Depends(get_db), doctor: Doctor = Depends(require_doctor)):
    priority_rank = {"High Priority": 0, "Moderate": 1, "Low": 2}
    records = db.query(PatientRecord).all()
    patients = []
    for r in records:
        p = format_patient(r)
        p["unreadMessages"] = count_unread(db, r.token, "patient")
        patients.append(p)
    patients.sort(key=lambda p: (p["decision"] is not None, priority_rank.get(p["urgency"], 3)))
    return {"patients": patients}

@app.post("/api/decision")
def save_doctor_decision(req: DecisionRequest, db: Session = Depends(get_db), doctor: Doctor = Depends(require_doctor)):
    record = db.query(PatientRecord).filter(PatientRecord.token == req.token).first()
    if not record:
        raise HTTPException(status_code=404, detail="Patient not found")
    record.doctor_decision = json.dumps({
        "diagnosis": req.diagnosis,
        "action": req.action,
        "notes": req.notes,
        "doctorName": doctor.full_name,
        "updatedAt": datetime.now().strftime("%I:%M %p"),
    })
    db.commit()
    return {"status": "success", "decision": json.loads(record.doctor_decision)}

@app.get("/api/doctor/messages/{token}")
def doctor_get_messages(token: str, mark_read: bool = False, db: Session = Depends(get_db), doctor: Doctor = Depends(require_doctor)):
    return {"messages": thread_for(db, token, "patient" if mark_read else None)}

@app.post("/api/doctor/messages/{token}")
def doctor_send_message(token: str, req: MessageRequest, db: Session = Depends(get_db), doctor: Doctor = Depends(require_doctor)):
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Message is empty")
    if not db.query(PatientRecord).filter(PatientRecord.token == token).first():
        raise HTTPException(status_code=404, detail="Patient not found")
    msg = Message(patient_token=token, sender="doctor", sender_name=doctor.full_name, text=text)
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return {"message": format_message(msg)}

# ---------- Patient endpoints (identified by OPD token) ----------

@app.post("/api/patient/verify")
def verify_patient(req: VerifyRequest, db: Session = Depends(get_db)):
    """Used by the check-in page: is this token + code valid?"""
    record = check_patient_access(db, req.token, req.code)
    return {"ok": True, "token": record.token, "name": record.name}

@app.get("/api/patient/{token}")
def get_patient_status(token: str, code: str = "", db: Session = Depends(get_db)):
    record = check_patient_access(db, token, code)
    data = format_patient(record)
    data["unreadMessages"] = count_unread(db, record.token, "doctor")
    return data

@app.get("/api/patient/{token}/messages")
def patient_get_messages(token: str, code: str = "", mark_read: bool = False, db: Session = Depends(get_db)):
    record = check_patient_access(db, token, code)
    return {"messages": thread_for(db, record.token, "doctor" if mark_read else None)}

@app.post("/api/patient/{token}/messages")
def patient_send_message(token: str, req: MessageRequest, code: str = "", db: Session = Depends(get_db)):
    record = check_patient_access(db, token, code)
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Message is empty")
    msg = Message(patient_token=record.token, sender="patient", sender_name=record.name, text=text)
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return {"message": format_message(msg)}

# ---------- Reception desk ----------

@app.post("/api/reception/register")
def register_patient(req: RegisterRequest, db: Session = Depends(get_db), staff: Doctor = Depends(require_staff)):
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Enter the patient's name")
    if req.age < 0 or req.age > 120:
        raise HTTPException(status_code=422, detail="Enter an age between 0 and 120")
    record = PatientRecord(
        token=next_token(db),
        name=name,
        age=req.age,
        gender=(req.gender or "").strip() or None,
        phone=(req.phone or "").strip() or None,
        access_code="".join(secrets.choice(CODE_ALPHABET) for _ in range(4)),
        created_at=datetime.now().isoformat(timespec="seconds"),
        urgency="Awaiting triage",
        wait_estimate="Not yet estimated",
    )
    db.add(record)
    db.commit()
    return {
        "token": record.token,
        "accessCode": record.access_code,
        "name": record.name,
        "age": record.age,
        "gender": record.gender,
        "phone": record.phone,
        "registeredAt": record.created_at,
    }

@app.get("/api/reception/patients")
def reception_patients(db: Session = Depends(get_db), staff: Doctor = Depends(require_staff)):
    records = db.query(PatientRecord).all()
    records.sort(key=lambda r: r.created_at or "", reverse=True)
    return {"patients": [
        {
            "token": r.token,
            "name": r.name,
            "age": r.age,
            "gender": r.gender,
            "phone": r.phone,
            "accessCode": r.access_code,
            "registeredAt": r.created_at,
            "urgency": r.urgency,
            "seen": r.doctor_decision is not None,
        }
        for r in records
    ]}

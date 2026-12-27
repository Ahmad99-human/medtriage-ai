import os
import re
import json
import base64
from io import BytesIO
import hashlib
import secrets
import threading
import time
import unicodedata
from typing import Optional
import httpx
import joblib
import numpy as np
import pandas as pd
from datetime import datetime, timedelta
from dotenv import load_dotenv
from scipy.sparse import hstack, csr_matrix
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
from fastapi import FastAPI, UploadFile, File, Form, Depends, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from PIL import Image, ImageOps
from pydantic import BaseModel
from sqlalchemy import create_engine, Column, String, Integer, Text, DateTime, Boolean, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base, Session

load_dotenv()

# The AI runs on this computer through Ollama. Nothing patients write or upload leaves it.
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")          # must support pictures ("vision")
# 0 = processor only. Small graphics cards crash while reading pictures. Set to -1 to let Ollama decide.
OLLAMA_NUM_GPU = int(os.getenv("OLLAMA_NUM_GPU", "0"))
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "4096"))
OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "600"))        # seconds
MAX_LAB_IMAGE_MB = 4
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./medtriage.db")

# Passwords that used to be written in this file. Anyone who has seen the code knows them.
OLD_DEFAULT_PASSWORDS = ("doctor123", "reception123")
MIN_PASSWORD_LENGTH = 10


def staff_password(name: str) -> str:
    """Staff passwords come only from .env; the backend will not start with a missing or weak one."""
    value = os.getenv(name, "").strip()
    if len(value) < MIN_PASSWORD_LENGTH or value in OLD_DEFAULT_PASSWORDS:
        raise SystemExit(
            f"{name} is missing or too weak. Set {name} in backend/.env "
            f"(at least {MIN_PASSWORD_LENGTH} characters), then start the backend again."
        )
    return value


# Staff accounts. To change a password, change it in .env and restart the backend.
DOCTOR_USERNAME = os.getenv("DOCTOR_USERNAME", "doctor").strip().lower()
DOCTOR_PASSWORD = staff_password("DOCTOR_PASSWORD")
DOCTOR_NAME = os.getenv("DOCTOR_NAME", "Dr. Ayesha Khan")
DOCTOR_SPECIALTY = os.getenv("DOCTOR_SPECIALTY", "General OPD")
RECEPTION_USERNAME = os.getenv("RECEPTION_USERNAME", "reception").strip().lower()
RECEPTION_PASSWORD = staff_password("RECEPTION_PASSWORD")
RECEPTION_NAME = os.getenv("RECEPTION_NAME", "Reception Desk")
SESSION_HOURS = 12
# Letters and digits that are hard to confuse on a printed slip (no 0/O, 1/I/L)
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

def new_access_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))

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
    urgency_source = Column(String, nullable=True)  # why: "danger_sign", "reported_severity" or "ml_model"
    ml_urgency = Column(String, nullable=True)      # what the ML model said on its own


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
        "patients": {"phone": "VARCHAR", "gender": "VARCHAR", "access_code": "VARCHAR", "created_at": "VARCHAR",
                     "urgency_source": "VARCHAR", "ml_urgency": "VARCHAR"},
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

def ensure_access_codes():
    """Every patient needs a slip code, including the samples and records made before codes existed."""
    db = SessionLocal()
    for record in db.query(PatientRecord).all():
        if not record.access_code:
            record.access_code = new_access_code()
    db.commit()
    db.close()

def sync_staff_account(username: str, password: str, full_name: str, specialty: str, role: str):
    """Create the account, or bring its password in line with .env. A changed password signs everyone out."""
    db = SessionLocal()
    account = db.get(Doctor, username)
    if not account:
        db.add(Doctor(
            username=username,
            full_name=full_name,
            specialty=specialty,
            password_hash=hash_password(password),
            role=role,
        ))
    elif not verify_password(password, account.password_hash):
        account.password_hash = hash_password(password)
        db.query(DoctorSession).filter(DoctorSession.username == username).delete()
    db.commit()
    db.close()

def lock_default_password_accounts():
    """Any other account still on an old default password gets a random one, so it can't be used."""
    db = SessionLocal()
    for account in db.query(Doctor).all():
        if any(verify_password(p, account.password_hash) for p in OLD_DEFAULT_PASSWORDS):
            account.password_hash = hash_password(secrets.token_urlsafe(32))
            db.query(DoctorSession).filter(DoctorSession.username == account.username).delete()
            print(f"Account '{account.username}' was using an old default password and has been locked.")
    db.commit()
    db.close()

seed_initial_patients()
ensure_access_codes()
sync_staff_account(DOCTOR_USERNAME, DOCTOR_PASSWORD, DOCTOR_NAME, DOCTOR_SPECIALTY, "doctor")
sync_staff_account(RECEPTION_USERNAME, RECEPTION_PASSWORD, RECEPTION_NAME, "OPD Reception", "reception")
lock_default_password_accounts()

BACKEND_VERSION = "3.0 (local AI with Ollama)"
app = FastAPI(title="MedTriage AI Cloud Backend", version=BACKEND_VERSION)
print(f"MedTriage backend {BACKEND_VERSION} is starting: reception desk and access codes are enabled.")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AIError(Exception):
    """The local AI could not answer. The message is safe to show on screen."""


def ask_ollama(messages: list, schema: dict, max_tokens: int, temperature: float = 0.2) -> dict:
    """One request to the local model. The JSON schema makes Ollama return exactly these fields."""
    try:
        res = httpx.post(
            f"{OLLAMA_URL}/api/chat",
            json={
                "model": OLLAMA_MODEL,
                "messages": messages,
                "stream": False,
                "think": False,
                "format": schema,
                "keep_alive": "2h",   # loading the model is slow, so keep it in memory
                "options": {
                    "temperature": temperature,
                    "num_ctx": OLLAMA_NUM_CTX,
                    "num_predict": max_tokens,
                    "num_gpu": OLLAMA_NUM_GPU,
                },
            },
            timeout=httpx.Timeout(OLLAMA_TIMEOUT, connect=5),
        )
        data = res.json()
    except httpx.ConnectError:
        raise AIError("The AI is not running. Open the Ollama app on the server computer and try again.")
    except httpx.TimeoutException:
        raise AIError("The AI took too long to answer. Try again in a moment.")
    except (httpx.HTTPError, ValueError) as exc:
        raise AIError(f"The AI connection failed ({exc.__class__.__name__}). Try again.")
    if res.status_code == 404:
        raise AIError(f"The AI model is not installed. Run: ollama pull {OLLAMA_MODEL}")
    if res.status_code != 200 or data.get("error"):
        print(f"[ollama] {res.status_code}: {data.get('error')}")
        raise AIError("The AI stopped while working. Try again in a moment.")
    if data.get("done_reason") == "length":
        raise AIError("The AI's answer was cut off. Try again.")
    try:
        answer = json.loads(data["message"]["content"])
    except (KeyError, TypeError, ValueError):
        raise AIError("The AI gave an unreadable answer. Try again.")
    if not isinstance(answer, dict):
        raise AIError("The AI gave an unreadable answer. Try again.")
    return answer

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

def run_ml_triage(english_symptom_summary: str):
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

    return predicted_urgency, top3_conditions

# ---------- Queue order and waiting time ----------

QUEUE_RANK = {"High Priority": 0, "Moderate": 1, "Low": 2}   # anything else (not triaged yet) comes last

def queue_order(record: PatientRecord):
    """One order for everyone: the doctor's list and the position shown to patients."""
    number = re.search(r"\d+", record.token or "")
    return (
        record.doctor_decision is not None,
        QUEUE_RANK.get(record.urgency, 3),
        record.created_at or "",
        int(number.group()) if number else 0,
    )

def waiting_patients(db: Session) -> list:
    """Triaged patients the doctor has not seen yet, first in line first."""
    records = db.query(PatientRecord).filter(PatientRecord.doctor_decision.is_(None)).all()
    return sorted((r for r in records if r.urgency in QUEUE_RANK), key=queue_order)

def queue_position(db: Session, token: str) -> Optional[int]:
    """1 = next in line. None when the patient is already seen or not triaged yet."""
    tokens = [r.token for r in waiting_patients(db)]
    return tokens.index(token) + 1 if token in tokens else None

def refresh_wait_estimates(db: Session):
    """Re-estimate every waiting patient. Call it whenever the queue changes."""
    waiting = waiting_patients(db)
    if not waiting:
        return
    now = datetime.now()
    rows = pd.DataFrame([{
        "queue_position": ahead,   # the model was trained on the number of patients AHEAD
        "in_consult": 1 if ahead > 0 else 0,
        "elapsed_in_room": 6.0 if ahead > 0 else 0.0,
        "prev_avg_dur": default_avg_dur,
        "checkin_hour": now.hour + now.minute / 60.0,
        "arrival_offset_mins": -5.0,
        "day_of_week": now.weekday(),
        "age": r.age if r.age is not None else 38,
        "scheduling_interval": 3,
    } for ahead, r in enumerate(waiting)])[wait_feature_cols]
    for r, mins in zip(waiting, np.clip(waittime_model.predict(rows), 2.0, 120.0)):
        r.wait_estimate = f"{round(float(mins))} mins"
    db.commit()

def wait_minutes(record: PatientRecord) -> Optional[int]:
    m = re.match(r"(\d+) mins", record.wait_estimate or "")
    return int(m.group(1)) if m else None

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
- A danger sign the patient says they do NOT have ("no chest pain", "behosh nahi hua") is not
  an emergency. In english_clinical_text write it as "No chest pain" or "Denies chest pain".
- Reply in the same language style as the patient (English or Roman Urdu), 1-2 sentences.
- "suggestions" must be 3 short ANSWERS the patient could give to YOUR question, written as
  the patient would say them (e.g. "Kal raat se", "Bohat tez dard hai"). Never put advice or
  actions in suggestions.

Respond with one compact JSON object, no line breaks. Fill the fields in this order:
1. "english_clinical_text": short English clinical description of ALL symptoms so far.
2. "extracted_summary": {"type", "duration", "severity"} in short English, from EVERYTHING the
   patient has said so far. "kal raat se" means duration "since last night". Write
   "Awaiting input..." only for something the patient has not mentioned at all.
3. "severity_level": unknown, mild, moderate or severe.
4. "emergency": true or false.
5. "reply": your short reply. Ask only about something still "Awaiting input...". Never ask again
   about something already answered. If nothing is missing, thank them and say the doctor has it.
6. "suggestions": 3 short possible answers to your question, in the patient's language.

severity_level rules: "severe" = 7-10 out of 10, or words like severe, unbearable, bohat tez,
shadeed, bardasht se bahar. "moderate" = 4-6 out of 10, or theek theek, kaafi. "mild" = 1-3,
or halka, thoda sa. "unknown" until the patient has told you how bad it is.
"""

_TEXT = {"type": "string"}
CHAT_SCHEMA = {   # the model fills these in order: facts first, so the reply can use them
    "type": "object",
    "properties": {
        "english_clinical_text": _TEXT,
        "extracted_summary": {
            "type": "object",
            "properties": {"type": _TEXT, "duration": _TEXT, "severity": _TEXT},
            "required": ["type", "duration", "severity"],
        },
        "severity_level": {"type": "string", "enum": ["unknown", "mild", "moderate", "severe"]},
        "emergency": {"type": "boolean"},
        "reply": _TEXT,
        "suggestions": {"type": "array", "items": _TEXT, "maxItems": 3},
    },
    "required": ["english_clinical_text", "extracted_summary", "severity_level", "emergency", "reply", "suggestions"],
}

def warm_up_ai():
    """Load the model and the instructions at startup, so the first patient doesn't wait for it."""
    try:
        ask_ollama(
            [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "Hello"}], CHAT_SCHEMA, 400
        )
        print(f"[ollama] {OLLAMA_MODEL} is ready.")
    except AIError as exc:
        print(f"[ollama] Not ready: {exc}")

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

# Denied symptoms ("no chest pain", "seene mein dard nahi hai") must not count as present.
# When the wording is unclear the symptom is kept: a false alarm is safer than a missed emergency.
_OTHER_SYMPTOMS = [
    "fever", "high fever", "cough", "vomiting", "nausea", "headache", "dizziness", "bleeding",
    "swelling", "weakness", "numbness", "rash", "diarrhea", "diarrhoea", "injury", "breathlessness",
    "palpitations", "blurred vision", "wheezing", "chills", "pain",
]
_DANGER = "(?:" + "|".join(re.escape(t) for t in sorted(RED_FLAG_TERMS, key=len, reverse=True)) + ")"
_SYMPTOM = "(?:" + "|".join(re.escape(t) for t in sorted(RED_FLAG_TERMS + _OTHER_SYMPTOMS, key=len, reverse=True)) + r")\w*\b"
_ITEM = (
    r"(?:(?:any|an?|the|known|reported|associated|current|recent|signs? of|symptoms? of|history of|episodes? of|evidence of)\s+)*"
    + _SYMPTOM
)
# "no A", "no A or B", "denies A, B, or C". A comma list without "or" stops at the first item,
# because "no fever, chest pain since morning" means the chest pain is real.
_DENIED_EN = re.compile(
    r"(?:\b(?:no|not|denies|denied|denying|without|never had|(?:not|never) (?:have|having|had))|n't (?:have|had))\s+"
    + _ITEM + rf"(?:(?:\s*,\s*{_ITEM})*\s*,?\s*n?or\s+{_ITEM}(?:\s+n?or\s+{_ITEM})*)?"
)
_DENIED_EN_UNDO = re.compile(
    r"\s*(?:before|earlier|until|till|previously|initially|at first|yesterday|relief|improvement|medicine|anymore|any more)\b"
)
_DENIED_UR = re.compile(
    r"\b" + _DANGER + r"\w*(?:\s+(?:bhi|bilkul|wagera))*\s+(?:nahi|nahin|nai)"
    r"(?=\s*(?:$|[,.;!])|\s+(?:hai|hain|hua|hui|huwa|hoi|ho raha|ho rahi|hota|hoti|lagi|laga|para|pada|aya|aaya)\b"
    r"(?!\s+(?:tha|thi|kam|theek|thik|khatam|band|control|bardasht|pehle)\b))"
)

# The same danger signs in Urdu script, which is what voice input produces.
_UR_GAP = r"(?:(?!نہیں)\w+\s+){0,2}"   # "سینے میں بہت تیز درد"
_DANGER_URDU = "(?:" + "|".join([
    r"بے\s?ہوش", r"بیہوش", r"ہوش\s+(?:نہیں|کھو)", r"غشی",
    r"سر\s+(?:پر|پہ|میں)\s+" + _UR_GAP + r"چوٹ",
    r"(?:سینے|سینہ|چھاتی)\s+(?:میں|پر)\s+" + _UR_GAP + r"(?:درد|دباؤ|جکڑن)", r"چیسٹ\s+پین",
    r"دل\s+کا\s+دورہ", r"ہارٹ\s+اٹیک",
    r"سانس\s+(?:نہیں|پھول|رک|اکھڑ)", r"سانس\s+لینے\s+میں\s+" + _UR_GAP + r"(?:دشواری|مشکل|تکلیف|مسئلہ)", r"دم\s+گھٹ",
    r"دور(?:ہ|ے)\s+(?:پڑ|آ)", r"مرگی",
    r"بہت\s+(?:زیادہ\s+)?خون", r"خون\s+(?:بہہ?\b|نہیں\s+رک|کی\s+الٹی)",
    r"فالج", r"منہ\s+ٹیڑھا",
    r"گلا\s+(?:بند|سوج)",
]) + ")"
_RED_FLAG_URDU_RE = re.compile(r"\b" + _DANGER_URDU)
_DENIED_URDU = re.compile(
    r"\b" + _DANGER_URDU + r"\w*(?:\s+(?:بھی|بالکل|وغیرہ))*\s+نہیں"
    r"(?=\s*(?:$|[,.;!،؛۔])|\s+(?:ہے|ہیں|ہوا|ہوئی|ہوئے|ہو\s+رہا|ہو\s+رہی|ہوتا|ہوتی|لگی|لگا|پڑا|پڑی|پڑے|آیا|آئی)\b"
    r"(?!\s+(?:تھا|تھی|تھے|کم|ٹھیک|ختم|بند|کنٹرول|برداشت|پہلے)\b))"
)
_URDU_LETTERS = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ه": "ہ", "ة": "ہ", "ۃ": "ہ", "\u200c": " ", "\u200d": None, "\u2019": "'"})

def normalise_text(text) -> str:
    """Lower case, one spelling per Urdu letter (keyboards differ), no vowel marks."""
    t = unicodedata.normalize("NFC", str(text or "")).lower().translate(_URDU_LETTERS)
    return re.sub("[\u064b-\u0652\u0670]", "", t)

def remove_denied_symptoms(text) -> str:
    t = normalise_text(text)
    t = _DENIED_EN.sub(lambda m: m.group() if _DENIED_EN_UNDO.match(t, m.end()) else " . ", t)
    return _DENIED_URDU.sub(" . ", _DENIED_UR.sub(" . ", t))

def has_red_flag(*texts) -> bool:
    remaining = [remove_denied_symptoms(x) for x in texts if x]
    return any(_RED_FLAG_RE.search(t) or _RED_FLAG_URDU_RE.search(t) for t in remaining)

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
        "urgencySource": record.urgency_source,
        "mlUrgency": record.ml_urgency,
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

class GuessLimiter:
    """Blocks repeated wrong guesses. Counts are in memory, so they reset when the backend restarts."""
    WINDOW = 15 * 60       # seconds
    PER_DEVICE = 5         # wrong guesses for one account from one device
    PER_ACCOUNT = 30       # wrong guesses for one account from everywhere

    def __init__(self):
        self._lock = threading.Lock()
        self._wrong = {}   # key -> times of recent wrong guesses

    def check(self, account: str, device: str, is_correct) -> bool:
        """Runs is_correct() unless blocked. The lock stops parallel requests from slipping past the limit."""
        with self._lock:
            cutoff = time.monotonic() - self.WINDOW
            if len(self._wrong) > 5000:
                self._wrong = {k: v for k, v in self._wrong.items() if v[-1] > cutoff}
            keys = {(account, device): self.PER_DEVICE, (account, None): self.PER_ACCOUNT}
            recent = {k: [t for t in self._wrong.get(k, []) if t > cutoff] for k in keys}
            for k, limit in keys.items():
                if len(recent[k]) >= limit:
                    minutes = int((recent[k][-limit] - cutoff) // 60) + 1
                    raise HTTPException(
                        status_code=429,
                        detail=f"Too many wrong attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
                    )
            if is_correct():
                self._wrong.pop((account, device), None)
                return True
            for k in keys:
                self._wrong[k] = recent[k] + [time.monotonic()]
            return False

login_limiter = GuessLimiter()
code_limiter = GuessLimiter()

def device_of(request: Request) -> str:
    return request.client.host if request.client else "unknown"

def check_patient_access(db: Session, token: str, code: Optional[str], request: Request) -> PatientRecord:
    """A patient may only open their own record: token must exist and the slip code must match."""
    record = db.query(PatientRecord).filter(PatientRecord.token == token.strip().upper()).first()
    if not record:
        raise HTTPException(status_code=404, detail="Token not found. Please check your slip or ask at reception.")
    given = (code or "").strip().upper().encode()
    expected = record.access_code or ""
    if not code_limiter.check(
        record.token, device_of(request), lambda: bool(expected) and secrets.compare_digest(given, expected.encode())
    ):
        raise HTTPException(status_code=403, detail="That code does not match this token.")
    return record

def next_token(db: Session) -> str:
    numbers = [int(m.group(1)) for (t,) in db.query(PatientRecord.token).all() if (m := re.fullmatch(r"T-(\d+)", t or ""))]
    return f"T-{max(numbers + [100]) + 1}"

with SessionLocal() as _db:
    refresh_wait_estimates(_db)

threading.Thread(target=warm_up_ai, daemon=True).start()

@app.get("/")
def health_check():
    return {"status": "MedTriage AI Backend Running", "version": BACKEND_VERSION, "database": "Connected"}

# ---------- Doctor authentication ----------

@app.post("/api/doctor/login")
def doctor_login(req: LoginRequest, request: Request, db: Session = Depends(get_db)):
    username = req.username.strip().lower()
    doctor = db.get(Doctor, username)
    if not login_limiter.check(
        username, device_of(request), lambda: bool(doctor) and verify_password(req.password, doctor.password_hash)
    ):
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
def chat_intake(req: ChatRequest, request: Request, db: Session = Depends(get_db)):
    record = check_patient_access(db, req.token, req.code, request)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    # Send enough history that the AI remembers who the patient is (e.g. "mera dost")
    for msg in req.history[-20:]:
        role = "user" if msg.get("sender") == "patient" else "assistant"
        messages.append({"role": role, "content": msg.get("text", "")})
    messages.append({"role": "user", "content": req.message})

    try:
        ai_json = ask_ollama(messages, CHAT_SCHEMA, 500)
    except AIError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    english_text = ai_json.get("english_clinical_text") or req.message
    urgency, conditions = run_ml_triage(remove_denied_symptoms(english_text))
    summary = ai_json.get("extracted_summary", {})

    # Safety override: danger signs always go to the top of the doctor's queue.
    # Checks the AI's flag, this message, the summary, and what was recorded earlier.
    # Once a danger sign is recorded it stays until the doctor has seen the patient.
    still_flagged = record.urgency_source == "danger_sign" and not record.doctor_decision
    emergency = still_flagged or bool(ai_json.get("emergency")) or has_red_flag(
        english_text,
        req.message,
        *summary.values(),
        record.symptom_type,
    )
    severity_level = severity_level_from(ai_json.get("severity_level"), summary.get("severity", ""))
    ml_urgency = urgency
    urgency, urgency_source = combine_urgency(ml_urgency, severity_level, emergency)

    record.urgency = urgency
    record.urgency_source = urgency_source
    record.ml_urgency = ml_urgency
    record.symptom_type = summary.get("type", english_text)
    record.symptom_duration = summary.get("duration", "Recent")
    record.symptom_severity = summary.get("severity", "Moderate")
    record.candidate_conditions = json.dumps(conditions)
    db.commit()
    refresh_wait_estimates(db)   # a new urgency can move other patients too
    position = queue_position(db, record.token)

    return {
        "reply": ai_json.get("reply", "Shukriya, mazeed batayein?"),
        "suggestions": ai_json.get("suggestions", []),
        "summary": summary,
        "triage": {
            "urgency": urgency,
            "conditions": conditions,
            "wait_mins": wait_minutes(record) if position else None,
            "queue_position": position,
            "emergency": emergency,
            "ml_urgency": ml_urgency,
            "severity_level": severity_level,
            "urgency_source": urgency_source,
        },
    }

# ---------- Lab report verification (our own rule layer on top of the vision model) ----------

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
    """The vision model reads the report; this code compares every value with its range."""
    checked = []
    for lab in labs if isinstance(labs, list) else []:
        if not isinstance(lab, dict) or not lab.get("test"):
            continue
        # The model only copies the table. Our code decides the flag from the numbers;
        # anything it can't decide goes to the doctor for a manual check.
        rule_status = None if lab.get("readable") is False else status_from_range(lab.get("value"), lab.get("range"))
        checked.append({
            "test": str(lab.get("test", "")).strip(),
            "value": str(lab.get("value", "")).strip(),
            "range": str(lab.get("range", "")).strip(),
            "status": rule_status or "Manual Verification Required",
            "statusSource": "range check" if rule_status else "unreadable",
        })
    return checked

# ---------- Reading lab images ----------

LAB_SCHEMA = {
    "type": "object",
    "properties": {
        "labResults": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"test": _TEXT, "value": _TEXT, "range": _TEXT, "readable": {"type": "boolean"}},
                "required": ["test", "value", "range", "readable"],
            },
        }
    },
    "required": ["labResults"],
}

LAB_PROMPT = """Copy every row of the results table in this lab report image.
For each row give the test name, the measured value with its unit, and the reference range, exactly as printed.
Do not calculate, correct or guess. If a value or range is blurred or missing, set "readable" to false."""

LAB_IMAGE_SIDE = 1000   # longest side in pixels; larger pictures take much longer to read

def prepare_lab_image(image_bytes: bytes) -> str:
    img = ImageOps.exif_transpose(Image.open(BytesIO(image_bytes)))   # phone photos can be stored sideways
    img = img.convert("RGB")
    img.thumbnail((LAB_IMAGE_SIDE, LAB_IMAGE_SIDE), Image.Resampling.LANCZOS)
    out = BytesIO()
    img.save(out, format="PNG")
    return base64.b64encode(out.getvalue()).decode("ascii")

def read_lab_image(image_bytes: bytes) -> list:
    try:
        image = prepare_lab_image(image_bytes)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise AIError("This file could not be opened as a picture. Use a JPG or PNG photo of the report.")
    answer = ask_ollama([{"role": "user", "content": LAB_PROMPT, "images": [image]}], LAB_SCHEMA, 1800, temperature=0)
    return verify_lab_results(answer.get("labResults"))

@app.post("/api/ocr-lab")
async def upload_lab_report(
    request: Request,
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
        check_patient_access(db, token, code, request)
    image_bytes = await file.read()
    if len(image_bytes) > MAX_LAB_IMAGE_MB * 1024 * 1024:
        return JSONResponse(
            status_code=413,
            content={"status": "error", "detail": f"The photo is larger than {MAX_LAB_IMAGE_MB} MB. Take it again at a lower size, or crop it to the report."},
        )
    try:
        # Reading takes a while; a worker thread keeps the rest of the site responsive meanwhile.
        extracted_labs = await run_in_threadpool(read_lab_image, image_bytes)
    except AIError as exc:
        print(f"[ocr-lab] failed for {token}: {exc}")
        # Never save placeholder values into a patient's record: the doctor would read them as real.
        return JSONResponse(status_code=502, content={"status": "error", "detail": str(exc)})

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
    records = sorted(db.query(PatientRecord).all(), key=queue_order)
    patients = []
    for r in records:
        p = format_patient(r)
        p["unreadMessages"] = count_unread(db, r.token, "patient")
        patients.append(p)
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
    refresh_wait_estimates(db)   # everyone behind this patient moves up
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
def verify_patient(req: VerifyRequest, request: Request, db: Session = Depends(get_db)):
    """Used by the check-in page: is this token + code valid?"""
    record = check_patient_access(db, req.token, req.code, request)
    return {"ok": True, "token": record.token, "name": record.name}

@app.get("/api/patient/{token}")
def get_patient_status(token: str, request: Request, code: str = "", db: Session = Depends(get_db)):
    record = check_patient_access(db, token, code, request)
    data = format_patient(record)
    data["unreadMessages"] = count_unread(db, record.token, "doctor")
    data["queuePosition"] = queue_position(db, record.token)
    data["waitMins"] = wait_minutes(record) if data["queuePosition"] else None
    return data

@app.get("/api/patient/{token}/messages")
def patient_get_messages(token: str, request: Request, code: str = "", mark_read: bool = False, db: Session = Depends(get_db)):
    record = check_patient_access(db, token, code, request)
    return {"messages": thread_for(db, record.token, "doctor" if mark_read else None)}

@app.post("/api/patient/{token}/messages")
def patient_send_message(token: str, req: MessageRequest, request: Request, code: str = "", db: Session = Depends(get_db)):
    record = check_patient_access(db, token, code, request)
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
        access_code=new_access_code(),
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

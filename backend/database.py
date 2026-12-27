"""Database tables, the sample patients, and how records are sent to the website."""
import json
from datetime import datetime
from typing import Optional

from sqlalchemy import create_engine, Column, String, Integer, Text, DateTime, Boolean, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base, Session

from config import DATABASE_URL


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

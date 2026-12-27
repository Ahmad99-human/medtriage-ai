"""Staff sign-in (doctor and reception), and the doctor's console."""
import json
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from auth import device_of, format_doctor, login_limiter, require_doctor, require_staff, verify_password
from config import SESSION_HOURS
from database import (
    Doctor, DoctorSession, Message, PatientRecord, count_unread, format_message, format_patient, get_db, thread_for,
)
from routes import MessageRequest
from triage import queue_order, refresh_wait_estimates

router = APIRouter()


class LoginRequest(BaseModel):
    username: str
    password: str


class DecisionRequest(BaseModel):
    token: str
    diagnosis: str
    action: str
    notes: str


# ---------- Doctor authentication ----------
@router.post("/api/doctor/login")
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


@router.get("/api/doctor/me")
def doctor_me(doctor: Doctor = Depends(require_staff)):
    return {"doctor": format_doctor(doctor)}


@router.post("/api/doctor/logout")
def doctor_logout(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    if authorization and authorization.startswith("Bearer "):
        db.query(DoctorSession).filter(
            DoctorSession.session_token == authorization.removeprefix("Bearer ").strip()
        ).delete()
        db.commit()
    return {"status": "signed_out"}


# ---------- Doctor-only endpoints ----------
@router.get("/api/queue")
def get_queue(db: Session = Depends(get_db), doctor: Doctor = Depends(require_doctor)):
    records = sorted(db.query(PatientRecord).all(), key=queue_order)
    patients = []
    for r in records:
        p = format_patient(r)
        p["unreadMessages"] = count_unread(db, r.token, "patient")
        patients.append(p)
    return {"patients": patients}


@router.post("/api/decision")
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


@router.get("/api/doctor/messages/{token}")
def doctor_get_messages(token: str, mark_read: bool = False, db: Session = Depends(get_db), doctor: Doctor = Depends(require_doctor)):
    return {"messages": thread_for(db, token, "patient" if mark_read else None)}


@router.post("/api/doctor/messages/{token}")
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

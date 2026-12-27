"""Reception desk: register a patient, give them a token and slip code, and list everyone."""
import re
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from auth import new_access_code, require_staff
from database import Doctor, PatientRecord, get_db

router = APIRouter()


class RegisterRequest(BaseModel):
    name: str
    age: int
    gender: Optional[str] = None
    phone: Optional[str] = None


def next_token(db: Session) -> str:
    numbers = [int(m.group(1)) for (t,) in db.query(PatientRecord.token).all() if (m := re.fullmatch(r"T-(\d+)", t or ""))]
    return f"T-{max(numbers + [100]) + 1}"


# ---------- Reception desk ----------
@router.post("/api/reception/register")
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


@router.get("/api/reception/patients")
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

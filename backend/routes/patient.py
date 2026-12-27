"""Patient page: check-in, AI chat, lab photo and messages. Every request needs the token and slip code."""
import json
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ai import AIError, CHAT_SCHEMA, SYSTEM_PROMPT, ask_ollama
from auth import check_patient_access, staff_from_header
from config import MAX_LAB_IMAGE_MB
from database import Message, PatientRecord, count_unread, format_message, format_patient, get_db, thread_for
from lab import read_lab_image
from routes import MessageRequest
from safety import has_red_flag, remove_denied_symptoms
from triage import combine_urgency, queue_position, refresh_wait_estimates, run_ml_triage, severity_level_from, wait_minutes

router = APIRouter()


class ChatRequest(BaseModel):
    token: str
    message: str
    history: list = []
    code: str = ""


class VerifyRequest(BaseModel):
    token: str
    code: str = ""


@router.post("/api/chat")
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


@router.post("/api/ocr-lab")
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


# ---------- Patient endpoints (identified by OPD token) ----------
@router.post("/api/patient/verify")
def verify_patient(req: VerifyRequest, request: Request, db: Session = Depends(get_db)):
    """Used by the check-in page: is this token + code valid?"""
    record = check_patient_access(db, req.token, req.code, request)
    return {"ok": True, "token": record.token, "name": record.name}


@router.get("/api/patient/{token}")
def get_patient_status(token: str, request: Request, code: str = "", db: Session = Depends(get_db)):
    record = check_patient_access(db, token, code, request)
    data = format_patient(record)
    data["unreadMessages"] = count_unread(db, record.token, "doctor")
    data["queuePosition"] = queue_position(db, record.token)
    data["waitMins"] = wait_minutes(record) if data["queuePosition"] else None
    return data


@router.get("/api/patient/{token}/messages")
def patient_get_messages(token: str, request: Request, code: str = "", mark_read: bool = False, db: Session = Depends(get_db)):
    record = check_patient_access(db, token, code, request)
    return {"messages": thread_for(db, record.token, "doctor" if mark_read else None)}


@router.post("/api/patient/{token}/messages")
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

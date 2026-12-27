"""MedTriage backend. Start it with: python -m uvicorn main:app --port 8000

config.py    settings from .env          safety.py  danger-word check
database.py  tables and sample patients  triage.py  ML models, priority, queue
auth.py      sign-in and access codes    lab.py     lab photo reading and range check
ai.py        requests to Ollama          routes/    the API: patient, doctor, reception
"""
import threading

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ai import warm_up_ai
from auth import ensure_access_codes, lock_default_password_accounts, sync_staff_account
from config import (
    BACKEND_VERSION, DOCTOR_NAME, DOCTOR_PASSWORD, DOCTOR_SPECIALTY, DOCTOR_USERNAME,
    RECEPTION_NAME, RECEPTION_PASSWORD, RECEPTION_USERNAME,
)
from database import Base, SessionLocal, engine, ensure_columns, seed_initial_patients
from routes import doctor, patient, reception
from triage import refresh_wait_estimates

# Get the database ready. The order matters: tables first, then the data in them.
Base.metadata.create_all(bind=engine)
ensure_columns()
seed_initial_patients()
ensure_access_codes()
sync_staff_account(DOCTOR_USERNAME, DOCTOR_PASSWORD, DOCTOR_NAME, DOCTOR_SPECIALTY, "doctor")
sync_staff_account(RECEPTION_USERNAME, RECEPTION_PASSWORD, RECEPTION_NAME, "OPD Reception", "reception")
lock_default_password_accounts()
with SessionLocal() as _db:
    refresh_wait_estimates(_db)

app = FastAPI(title="MedTriage AI Cloud Backend", version=BACKEND_VERSION)
print(f"MedTriage backend {BACKEND_VERSION} is starting: reception desk and access codes are enabled.")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(patient.router)
app.include_router(doctor.router)
app.include_router(reception.router)


@app.get("/")
def health_check():
    return {"status": "MedTriage AI Backend Running", "version": BACKEND_VERSION, "database": "Connected"}


threading.Thread(target=warm_up_ai, daemon=True).start()

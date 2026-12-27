"""The trained models, the final priority, and the queue with its waiting times."""
import re
from datetime import datetime
from typing import Optional

import joblib
import numpy as np
import pandas as pd
from scipy.sparse import hstack, csr_matrix
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
from sqlalchemy.orm import Session

from database import PatientRecord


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

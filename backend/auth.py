"""Who may see what: staff passwords and sign-in, patient slip codes, and the limit on wrong guesses."""
import hashlib
import secrets
import threading
import time
from datetime import datetime
from typing import Optional

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from config import OLD_DEFAULT_PASSWORDS
from database import Doctor, DoctorSession, PatientRecord, SessionLocal, get_db


# Letters and digits that are hard to confuse on a printed slip (no 0/O, 1/I/L)
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def new_access_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt = stored.split("$", 1)[0]
    return secrets.compare_digest(hash_password(password, salt), stored)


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

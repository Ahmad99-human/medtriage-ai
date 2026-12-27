"""Settings read from .env. The backend stops here if a staff password is missing."""
import os

from dotenv import load_dotenv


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
BACKEND_VERSION = "3.0 (local AI with Ollama)"

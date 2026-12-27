"""Talking to the local AI (Ollama): the instructions, the answer format, and the request itself."""
import json

import httpx

from config import OLLAMA_MODEL, OLLAMA_NUM_CTX, OLLAMA_NUM_GPU, OLLAMA_TIMEOUT, OLLAMA_URL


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

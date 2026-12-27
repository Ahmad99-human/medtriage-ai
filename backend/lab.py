"""Lab reports: the AI copies the table from the photo, our own code decides Normal, High or Low."""
import base64
import re
from io import BytesIO

from PIL import Image, ImageOps

from ai import AIError, ask_ollama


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


_TEXT = {"type": "string"}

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

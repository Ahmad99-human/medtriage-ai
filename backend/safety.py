"""The backup check for danger signs in English, Roman Urdu and Urdu script. It does not depend on the AI."""
import re
import unicodedata


# Danger signs that always send a patient to the top of the doctor's queue,
# whatever the ML model predicts (the training data has no emergency cases).
RED_FLAG_TERMS = [
    "unconscious", "loss of consciousness", "lost consciousness", "fainted",
    "behosh", "behoshi", "behshi", "beyhosh", "bayhosh", "behush",
    "head injury", "sar par chot", "sir par chot", "sar pe chot", "sir pe chot",
    "chest pain", "seene mein dard", "seene me dard", "seenay mein dard",
    "can't breathe", "cannot breathe", "difficulty breathing", "shortness of breath",
    "saans nahi", "saans lene mein mushkil", "saans lene me mushkil",
    "seizure", "fits", "daura", "dora para",
    "heavy bleeding", "bohat khoon", "bohot khoon",
    "stroke", "paralysis", "falij",
    "anaphylaxis", "throat swelling", "gala band",
]
_RED_FLAG_RE = re.compile(r"\b(" + "|".join(re.escape(t) for t in RED_FLAG_TERMS) + r")")

# Denied symptoms ("no chest pain", "seene mein dard nahi hai") must not count as present.
# When the wording is unclear the symptom is kept: a false alarm is safer than a missed emergency.
_OTHER_SYMPTOMS = [
    "fever", "high fever", "cough", "vomiting", "nausea", "headache", "dizziness", "bleeding",
    "swelling", "weakness", "numbness", "rash", "diarrhea", "diarrhoea", "injury", "breathlessness",
    "palpitations", "blurred vision", "wheezing", "chills", "pain",
]
_DANGER = "(?:" + "|".join(re.escape(t) for t in sorted(RED_FLAG_TERMS, key=len, reverse=True)) + ")"
_SYMPTOM = "(?:" + "|".join(re.escape(t) for t in sorted(RED_FLAG_TERMS + _OTHER_SYMPTOMS, key=len, reverse=True)) + r")\w*\b"
_ITEM = (
    r"(?:(?:any|an?|the|known|reported|associated|current|recent|signs? of|symptoms? of|history of|episodes? of|evidence of)\s+)*"
    + _SYMPTOM
)

# "no A", "no A or B", "denies A, B, or C". A comma list without "or" stops at the first item,
# because "no fever, chest pain since morning" means the chest pain is real.
_DENIED_EN = re.compile(
    r"(?:\b(?:no|not|denies|denied|denying|without|never had|(?:not|never) (?:have|having|had))|n't (?:have|had))\s+"
    + _ITEM + rf"(?:(?:\s*,\s*{_ITEM})*\s*,?\s*n?or\s+{_ITEM}(?:\s+n?or\s+{_ITEM})*)?"
)
_DENIED_EN_UNDO = re.compile(
    r"\s*(?:before|earlier|until|till|previously|initially|at first|yesterday|relief|improvement|medicine|anymore|any more)\b"
)
_DENIED_UR = re.compile(
    r"\b" + _DANGER + r"\w*(?:\s+(?:bhi|bilkul|wagera))*\s+(?:nahi|nahin|nai)"
    r"(?=\s*(?:$|[,.;!])|\s+(?:hai|hain|hua|hui|huwa|hoi|ho raha|ho rahi|hota|hoti|lagi|laga|para|pada|aya|aaya)\b"
    r"(?!\s+(?:tha|thi|kam|theek|thik|khatam|band|control|bardasht|pehle)\b))"
)

# The same danger signs in Urdu script, which is what voice input produces.
_UR_GAP = r"(?:(?!نہیں)\w+\s+){0,2}"   # "سینے میں بہت تیز درد"
_DANGER_URDU = "(?:" + "|".join([
    r"بے\s?ہوش", r"بیہوش", r"ہوش\s+(?:نہیں|کھو)", r"غشی",
    r"سر\s+(?:پر|پہ|میں)\s+" + _UR_GAP + r"چوٹ",
    r"(?:سینے|سینہ|چھاتی)\s+(?:میں|پر)\s+" + _UR_GAP + r"(?:درد|دباؤ|جکڑن)", r"چیسٹ\s+پین",
    r"دل\s+کا\s+دورہ", r"ہارٹ\s+اٹیک",
    r"سانس\s+(?:نہیں|پھول|رک|اکھڑ)", r"سانس\s+لینے\s+میں\s+" + _UR_GAP + r"(?:دشواری|مشکل|تکلیف|مسئلہ)", r"دم\s+گھٹ",
    r"دور(?:ہ|ے)\s+(?:پڑ|آ)", r"مرگی",
    r"بہت\s+(?:زیادہ\s+)?خون", r"خون\s+(?:بہہ?\b|نہیں\s+رک|کی\s+الٹی)",
    r"فالج", r"منہ\s+ٹیڑھا",
    r"گلا\s+(?:بند|سوج)",
]) + ")"
_RED_FLAG_URDU_RE = re.compile(r"\b" + _DANGER_URDU)
_DENIED_URDU = re.compile(
    r"\b" + _DANGER_URDU + r"\w*(?:\s+(?:بھی|بالکل|وغیرہ))*\s+نہیں"
    r"(?=\s*(?:$|[,.;!،؛۔])|\s+(?:ہے|ہیں|ہوا|ہوئی|ہوئے|ہو\s+رہا|ہو\s+رہی|ہوتا|ہوتی|لگی|لگا|پڑا|پڑی|پڑے|آیا|آئی)\b"
    r"(?!\s+(?:تھا|تھی|تھے|کم|ٹھیک|ختم|بند|کنٹرول|برداشت|پہلے)\b))"
)
_URDU_LETTERS = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ه": "ہ", "ة": "ہ", "ۃ": "ہ", "\u200c": " ", "\u200d": None, "\u2019": "'"})


def normalise_text(text) -> str:
    """Lower case, one spelling per Urdu letter (keyboards differ), no vowel marks."""
    t = unicodedata.normalize("NFC", str(text or "")).lower().translate(_URDU_LETTERS)
    return re.sub("[\u064b-\u0652\u0670]", "", t)


def remove_denied_symptoms(text) -> str:
    t = normalise_text(text)
    t = _DENIED_EN.sub(lambda m: m.group() if _DENIED_EN_UNDO.match(t, m.end()) else " . ", t)
    return _DENIED_URDU.sub(" . ", _DENIED_UR.sub(" . ", t))


def has_red_flag(*texts) -> bool:
    remaining = [remove_denied_symptoms(x) for x in texts if x]
    return any(_RED_FLAG_RE.search(t) or _RED_FLAG_URDU_RE.search(t) for t in remaining)

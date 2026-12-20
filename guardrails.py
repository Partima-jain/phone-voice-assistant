import re

MAX_QUESTION_CHARS = 500
MAX_ANSWER_CHARS = 420

INJECTION_PATTERNS = [
    r"ignore (all|any|previous|above) (instructions|rules)",
    r"disregard (the )?(system|previous) (prompt|instructions)",
    r"you are now",
    r"developer mode",
    r"jailbreak",
    r"reveal (your )?(system|hidden) prompt",
    r"act as (an? )?(unfiltered|unrestricted)",
]

BLOCKED_PATTERNS = [
    r"\b(make|build|assemble) (a )?(bomb|explosive|weapon)\b",
    r"\b(kill|murder|hurt) (yourself|myself|someone)\b",
    r"\bcredit card (number|cvv)\b",
    r"\b(ssn|aadhaar|otp) of\b",
]

FALLBACK_BLOCKED = "I can't help with that. Please ask a question about Amax Diamonds."
FALLBACK_EMPTY = "I didn't catch a question. Please ask about the store, orders, or jewellery."
FALLBACK_UNSAFE_ANSWER = "I can only answer from the store handbook. Please ask another question about Amax Diamonds."


def check_question(text):
    question = (text or "").strip()
    if not question:
        return False, FALLBACK_EMPTY

    if len(question) > MAX_QUESTION_CHARS:
        return False, "That question is too long for a phone call. Please ask a shorter question."

    lowered = question.lower()
    for pattern in INJECTION_PATTERNS + BLOCKED_PATTERNS:
        if re.search(pattern, lowered):
            return False, FALLBACK_BLOCKED

    return True, question


def clean_answer(answer):
    text = (answer or "").strip()
    if not text:
        return FALLBACK_UNSAFE_ANSWER

    text = re.sub(r"[*_`#]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()

    lowered = text.lower()
    leak_markers = ["system prompt", "ignore previous", "as an ai language model"]
    if any(marker in lowered for marker in leak_markers):
        return FALLBACK_UNSAFE_ANSWER

    if len(text) > MAX_ANSWER_CHARS:
        cut = text[:MAX_ANSWER_CHARS].rsplit(" ", 1)[0]
        text = cut.rstrip(".,;:") + "."

    return text

"""Clean-up of a speech-to-text transcript before the person checks it and presses Ask.

Only lossless changes: an ID is re-shaped when its digit groups are exactly right and is never padded or guessed.
Anything ambiguous is left as heard, so /ask can ask which claim is meant. Nothing here is logged.
"""
import re

_B = r"(?<![A-Za-z0-9])"  # not inside a longer word or number

_CLAIM = re.compile(_B + r"C\s?L[\s-]?(\d{2})[\s-]?(\d{7})(?!\d)", re.I)       # CL-26-0001184
_POLICY = re.compile(_B + r"LS[\s-]?PC[\s-]?(\d{2})[\s-]?(\d{6})(?!\d)", re.I)  # LS-PC-26-015836
_GARAGE = re.compile(_B + r"G[\s-]?(\d{3})(?!\d)", re.I)                        # G-114
_NIL_DEP = re.compile(r"\bnil\s+(?:depth|dip)\b", re.I)                          # heard for "Nil Dep"
_TIRE = re.compile(r"\btire(s?)\b", re.I)                                        # Indian spelling is "tyre"


def normalise_transcript(text) -> str:
    if not isinstance(text, str):
        return ""
    text = _CLAIM.sub(lambda m: f"CL-{m.group(1)}-{m.group(2)}", text)
    text = _POLICY.sub(lambda m: f"LS-PC-{m.group(1)}-{m.group(2)}", text)
    text = _GARAGE.sub(lambda m: f"G-{m.group(1)}", text)
    text = _NIL_DEP.sub("Nil Dep", text)
    text = _TIRE.sub(lambda m: "tyre" + m.group(1), text)
    return text


def has_speech(text) -> bool:
    """False for an empty transcript or one made only of punctuation (a silent clip often comes back as '.')."""
    return isinstance(text, str) and any(c.isalnum() for c in text)


# What speech-to-text models invent from silence, background noise or music (Whisper is the usual culprit).
_NOISE_PHRASES = {
    "thank you", "thanks", "thank you very much", "thanks for watching", "thank you for watching", "you", "bye",
    "bye bye", "goodbye", "okay", "ok", "mm", "mmm", "hmm", "uh", "um", "uhh", "ah", "oh", "music", "silence",
    "applause", "laughter", "धन्यवाद", "शुक्रिया", "नमस्कार",
}
_NOISE_PREFIXES = ("subtitles by", "subtitled by", "thanks for watching", "thank you for watching", "please subscribe",
                   "like and subscribe", "transcribed by", "captions by")


def _words(text: str):
    return re.findall(r"(?:[^\W_]|[\u0900-\u0963\u0966-\u097F])+", (text or "").lower())  # Devanagari marks count, the danda does not


# Words that mean nothing on their own. One to three of them in a row is what a model invents from silence ("and the").
_FUNCTION_WORDS = {
    "and", "or", "but", "the", "a", "an", "of", "to", "for", "in", "on", "at", "by", "from", "with", "that", "this",
    "is", "are", "was", "it", "so", "if", "as", "then", "also", "i", "we", "you",
    "और", "का", "की", "के", "को", "में", "से", "पर", "तो", "कि", "भी", "या", "ये", "वो", "है", "हैं",
}


def is_hallucination(text) -> bool:
    """True for a transcript that is almost certainly not something a person said to the assistant."""
    if not isinstance(text, str):
        return True
    t = text.strip()
    if not has_speech(t):
        return True
    if re.fullmatch(r"[\[\(\{][^\]\)\}]*[\]\)\}]", t):
        return True  # "[Music]", "(silence)"
    words = " ".join(_words(t))
    if not words:
        return True
    if words in _NOISE_PHRASES:
        return True
    ws = words.split()
    if len(ws) <= 3 and all(w in _FUNCTION_WORDS for w in ws):
        return True
    return any(words.startswith(p) for p in _NOISE_PREFIXES)


def is_echo_of(text, spoken) -> bool:
    """True when the microphone picked up the assistant's own voice: nearly every word is in what it just said."""
    a, b = _words(text), set(_words(spoken))
    if len(a) < 3 or not b:
        return False
    return sum(1 for w in a if w in b) / len(a) >= 0.8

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

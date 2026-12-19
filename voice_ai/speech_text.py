"""Make /ask answers speakable. Screen text is never changed; only what goes to the speaker is cleaned.

No arithmetic, rounding or source-adding happens here (EC-19, EC-49). Numbers are only re-spelled.
"""
import re

MAX_SPOKEN_CHARS = 1600  # a full, natural answer; Sarvam takes 2,500 per request
_FILE_EXT = r"(?:pdf|docx?|xlsx?|csv|md|txt|jpe?g|png|wav|mp3|db|sql)"
_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_MONTHS = ("January February March April May June July August September October November December").split()


def _below_100(n):
    if n < 20:
        return _ONES[n]
    t, o = divmod(n, 10)
    return _TENS[t] + ("-" + _ONES[o] if o else "")


def _below_1000(n):
    h, r = divmod(n, 100)
    parts = []
    if h:
        parts.append(_ONES[h] + " hundred")
    if r:
        parts.append(_below_100(r))
    return " ".join(parts)


def _indian_words(n):
    if n == 0:
        return "zero"
    out = []
    for size, name in ((10 ** 7, "crore"), (10 ** 5, "lakh"), (1000, "thousand")):
        q, n = divmod(n, size)
        if q:
            out.append(_below_100(q) if q < 100 else str(q))
            out[-1] += " " + name
    if n:
        out.append(_below_1000(n))
    return " ".join(out)


def _western_words(n):
    if n == 0:
        return "zero"
    out = []
    for size, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        q, n = divmod(n, size)
        if q:
            out.append(_below_1000(q) + " " + name)
    if n:
        out.append(_below_1000(n))
    return " ".join(out)


def _amount_words(num: str) -> str:
    western = bool(re.fullmatch(r"\d{1,3}(?:,\d{3}){2,}(?:\.\d+)?", num))
    whole, _, frac = num.replace(",", "").partition(".")
    n = int(whole)
    if n >= 10 ** 11:
        return num + " rupees"
    text = (_western_words(n) if western else _indian_words(n)) + " rupees"
    if frac and int(frac[:2].ljust(2, "0")) > 0:
        text += " and " + _below_100(int(frac[:2].ljust(2, "0"))) + " paise"
    return text


def _digits(s: str) -> str:
    return " ".join(re.sub(r"\D", "", s))


def _cap(text: str, limit: int = MAX_SPOKEN_CHARS) -> str:
    if len(text) <= limit:
        return text
    out = ""
    for s in re.split(r"(?<=[.!?\u0964])\s+", text):
        cand = (out + " " + s).strip()
        if len(cand) > limit:
            break
        out = cand
    if out:
        return out
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",;: ")
    return cut + "."


def to_speakable(text: str, lang: str = "en-IN") -> str:
    if not text or not str(text).strip():
        return ""
    t = str(text)
    t = re.sub(r"<[^>\n]{0,300}>", " ", t)  # html / SSML tags
    t = re.sub(r"(?<![A-Za-z0-9])(?:gsk|sk|pk|xai|rk)[_-][A-Za-z0-9_\-]{8,}", " ", t)  # key-shaped tokens
    # NAME_KEY=value / TOKEN: value / password: value -> never read the value aloud
    t = re.sub(r"\b[A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)\s*[=:]\s*\S+", "a redacted value", t)
    t = re.sub(r"(?i)\b(password|passcode|passwd|pwd|secret)\b(\s*(?:is|was)?\s*[:=]?\s*)\S+",
               r"\1 redacted", t)
    # mask runs (XXXX, ****, •••••) collapse to one "masked" BEFORE markdown stripping eats the asterisks;
    # pad with spaces so trailing digits are read one by one
    t = re.sub(r"(?<![A-Za-z])[X*\u2022\u25cf]{2,}(?![A-Za-z])(?:[\s-]+[X*\u2022\u25cf]{2,}(?![A-Za-z]))*",
               " masked ", t)
    # markdown
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"(\*\*|__|`)", "", t)
    t = re.sub(r"(?m)^\s*[-*+]\s+", "", t)
    t = re.sub(r"(?:^|\s)#{1,6}\s+", " ", t)
    t = t.replace("\r", " ").replace("\n", " ")
    # file names are never read aloud
    t = re.sub(r"[\w./\\-]+\." + _FILE_EXT + r"\b", "the source document", t, flags=re.I)
    t = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "an email address", t)
    # defence in depth for personal numbers: last four only
    t = re.sub(r"(?<!\d)\d{4}[\s-]{0,3}\d{4}[\s-]{0,3}\d{4}(?!\d)",
               lambda m: "masked, ending " + _digits(m.group(0))[-7:], t)
    t = re.sub(r"(?<!\d)(?:\+?91[\s-]?)?\d{5}[\s-]?\d{5}(?!\d)",
               lambda m: "masked, ending " + _digits(m.group(0))[-7:], t)
    # dates
    t = re.sub(r"\b(20\d\d)-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b",
               lambda m: f"{int(m.group(3))} {_MONTHS[int(m.group(2)) - 1]} {m.group(1)}", t)
    t = re.sub(r"\b(0?[1-9]|[12]\d|3[01])/(0?[1-9]|1[0-2])/(20\d\d)\b",
               lambda m: f"{int(m.group(1))} {_MONTHS[int(m.group(2)) - 1]} {m.group(3)}", t)
    # identifiers: digit by digit
    t = re.sub(r"\b([A-Z]{1,4}(?:-[A-Z]{1,4})?)-(\d{2})-(\d{4,7})\b",
               lambda m: f"{m.group(1).replace('-', ' ')} {m.group(2)[0]} {m.group(2)[1]} {_digits(m.group(3))}", t)
    # money: Indian grouping, no arithmetic
    t = re.sub(r"(?:₹|\bRs\.?|\bINR)\s*(\d+(?:,\d+)*(?:\.\d+)?)(?:\s*/-)?",
               lambda m: _amount_words(m.group(1)), t, flags=re.I)
    t = re.sub(r"\b(rupees)(\s+rupees)+", r"\1", t, flags=re.I)
    t = re.sub(r"(\d)\s*%", r"\1 percent", t)
    # masks and short digit runs next to privacy words
    t = re.sub(r"\bmasked(?:[\s,]+masked)+\b", "masked", t)
    t = re.sub(r"\bmasked\s+(\d{3,5})\b", lambda m: "masked " + _digits(m.group(1)), t)
    t = re.sub(r"(?i)\b(ending|last four|last 4|phone|mobile|aadhaar)\b([^.\d]{0,15}?)\b(\d{4})\b",
               lambda m: m.group(1) + m.group(2) + _digits(m.group(3)), t)
    t = re.sub(r"\s+", " ", t).strip()
    return _cap(t)


def sources_for_screen(sources: list) -> list:
    seen, out = set(), []
    for s in sources or []:
        if not isinstance(s, str):
            continue
        s = s.strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out

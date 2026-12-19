import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
ASK = "http://ask.test/ask"
SECRET_KEYS = {"SARVAM_API_KEY": "sk_sarvam_SECRET123", "GROQ_API_KEY": "gsk_groq_SECRET456"}


def voice_questions():
    out = []
    for line in (ROOT / "scenarios" / "questions.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out

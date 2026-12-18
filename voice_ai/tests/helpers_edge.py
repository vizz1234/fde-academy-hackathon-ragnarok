"""Small helpers for test_edge_cases.py (fake data only, no real keys, no real numbers)."""
import json
import re
import pathlib

import httpx

VOICE_DIR = pathlib.Path(__file__).resolve().parents[1]
INDEX = VOICE_DIR / "static" / "index.html"
FAKE_PHONE = "9000000001"
FAKE_AADHAAR = "1234 5678 9012"


def html():
    return INDEX.read_text(encoding="utf-8")


def digits(s):
    return re.sub(r"\D", "", s)


def max_timeout(t):
    """Largest component of an httpx timeout argument (number, Timeout, or None)."""
    if t is None:
        return None
    if isinstance(t, httpx.Timeout):
        vals = [v for v in (t.connect, t.read, t.write, t.pool) if v is not None]
        return max(vals) if vals else None
    if isinstance(t, (int, float)):
        return float(t)
    return None


def echo_reply(request: httpx.Request) -> httpx.Response:
    """Stub /ask that echoes who asked what, so mixing of requests is visible."""
    body = json.loads(request.content)
    return httpx.Response(200, json={
        "answer": f"echo:{body['conversation_id']}:{body['user']['role']}:{body['question']}",
        "value": body["user"]["role"], "sources": [], "refused": False})


def py_sources():
    """Voice-layer python source files, excluding tests."""
    return [p for p in VOICE_DIR.glob("*.py")]

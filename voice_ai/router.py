"""Voice layer for the LaneSure assistant (scenario D9).

It never answers questions itself. Speech goes in, text goes to the ONE existing endpoint (POST /ask), and the
reply is shown on screen with its sources and spoken back.

  GET  /voice            the voice page
  POST /voice/stt        audio upload -> {"text", "engine"}   (Sarvam Saaras -> Groq Whisper -> local faster-whisper)
  POST /voice/ask        validated forward of {question, user, conversation_id} to ASK_URL; reply returned unchanged
  POST /voice/tts        {text, lang} -> audio bytes (Sarvam Bulbul); the text is made speakable first
  POST /voice/intent     {text, after_query} -> {"kind": "query" | "smalltalk" | "offtopic" | "repeat" | "silent" | "incomplete"}; only "query" goes to /ask
  POST /voice/speakable  {text, lang, sources?} -> {"speech", "sources"} for the browser fallback voice

Environment (read at call time): ASK_URL, SARVAM_API_KEY, GROQ_API_KEY, WHISPER_MODEL.
Logs never contain transcripts, answers, keys or personal numbers: only sizes, engine names and status codes.
"""
import logging
import os
import re
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response

from voice_ai import conversation, engines, gate_llm, smalltalk
from voice_ai.ratelimit import rate_limit
from voice_ai.speech_text import sources_for_screen, to_speakable
from voice_ai.transcript import normalise_transcript

log = logging.getLogger("voice_ai.router")
router = APIRouter(dependencies=[Depends(rate_limit)])
HERE = Path(__file__).parent
DEFAULT_ASK_URL = "http://127.0.0.1:8000/ask"
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_TTS_INPUT = 5000
ROLES = ("customer", "claims_executive", "claims_manager")
AUDIO_EXTS = {".webm", ".wav", ".mp3", ".ogg", ".opus", ".m4a", ".mp4", ".aac", ".flac"}
NOT_FOUND_SPEECH = "I could not find this in LaneSure's data."
REFUSED_SPEECH = "I cannot help with that request."


def _sniff_ext(data: bytes):
    if data[:4] == b"RIFF":
        return ".wav"
    if data[:4] == b"OggS":
        return ".ogg"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm"
    if data[4:8] == b"ftyp":
        return ".mp4"
    if data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3"):
        return ".mp3"
    if data[:4] == b"fLaC":
        return ".flac"
    return None


def _audio_type_ok(ctype: str, name: str) -> bool:
    ctype = (ctype or "").split(";")[0].strip().lower()
    if ctype.startswith("audio/") or ctype == "video/webm":
        return True
    return ctype in ("", "application/octet-stream") and Path(name or "").suffix.lower() in AUDIO_EXTS


@router.get("/voice", response_class=HTMLResponse)
@router.get("/voice/", response_class=HTMLResponse, include_in_schema=False)
def voice_page():
    return (HERE / "static" / "index.html").read_text(encoding="utf-8")


@router.post("/voice/stt")
async def stt(audio: UploadFile = File(...), language: str = Form("")):
    name = audio.filename or "speech.webm"
    if not _audio_type_ok(audio.content_type, name):
        raise HTTPException(415, "unsupported media type: audio only")
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    if not data:
        raise HTTPException(400, "empty audio")
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "audio too large")
    ext = _sniff_ext(data)
    if ext and Path(name).suffix.lower() != ext:
        name = Path(name).stem + ext  # trust the bytes over a mislabeled extension
    lang = (language or "").split("-")[0].strip() or None  # "hi-IN" -> "hi"
    try:
        res = await engines.transcribe(data, name, lang)
    except engines.SttNoSpeech:
        return {"text": "", "engine": None}  # silence or noise: not an error, the page just keeps listening
    except engines.SttUnavailable as e:
        log.warning("stt unavailable after %s", ",".join(e.engines))
        raise HTTPException(503, "speech-to-text unavailable, please type your question")
    except Exception as e:
        log.warning("stt error: %s", type(e).__name__)
        raise HTTPException(503, "speech-to-text unavailable, please type your question")
    log.info("stt ok engine=%s bytes=%d chars=%d", res.get("engine"), len(data), len(res.get("text", "")))
    return {"text": normalise_transcript(res["text"]), "engine": res.get("engine")}


def _validate_ask(payload) -> dict:
    if not isinstance(payload, dict):
        raise HTTPException(400, "invalid request")
    q = payload.get("question")
    if not isinstance(q, str) or not q.strip():
        raise HTTPException(400, "empty question")
    user = payload.get("user")
    if not isinstance(user, dict):
        raise HTTPException(400, "user is required")
    uid, role = user.get("id"), user.get("role")
    if not isinstance(uid, str) or not uid.strip() or len(uid) > 100 or any(ord(c) < 32 for c in uid):
        raise HTTPException(400, "invalid user id")
    if not isinstance(role, str) or role not in ROLES:
        raise HTTPException(400, "invalid role")
    # An id must match its role (API.md: customers CU-…, staff ST-…), so one role cannot act as another.
    if not re.fullmatch(r"CU-\d{1,8}" if role == "customer" else r"ST-\d{1,8}", uid):
        raise HTTPException(400, "user id does not match role")
    cid = payload.get("conversation_id")
    if cid is not None and not isinstance(cid, str):
        raise HTTPException(400, "invalid conversation_id")
    return {"question": q[:2000], "user": user, "conversation_id": cid}


@router.post("/voice/ask")
async def ask_proxy(payload: dict):
    """Pass the question to the single /ask endpoint. The reply is returned untouched."""
    body = _validate_ask(payload)
    url = os.environ.get("ASK_URL", DEFAULT_ASK_URL)
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=8.0)) as client:
            r = await client.post(url, json=body, headers={"X-Channel": "voice"})
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except Exception as e:
        log.warning("/ask failed: %s", type(e).__name__)
        raise HTTPException(502, "The assistant (/ask) is unreachable or returned an error.")
    return JSONResponse(content=data)


def _text_lang(payload):
    if not isinstance(payload, dict):
        raise HTTPException(400, "invalid request")
    text = payload.get("text")
    lang = payload.get("lang") or "en-IN"
    if not isinstance(text, str) or not isinstance(lang, str):
        raise HTTPException(400, "text is required")
    return text[:MAX_TTS_INPUT], lang


@router.post("/voice/tts")
async def tts(payload: dict):
    text, lang = _text_lang(payload)
    speech = to_speakable(text, lang)
    if not speech.strip():
        raise HTTPException(400, "nothing to speak")
    try:
        audio, mime = await engines.synthesize(speech, lang)
    except Exception as e:
        log.warning("tts unavailable: %s", type(e).__name__)
        raise HTTPException(503, "text-to-speech unavailable")
    return Response(content=audio, media_type=mime)


# Short fixed phrases, spoken right after a question is sent, like a person saying "sure, let me check".
# Fixed text (no numbers, no user data) is synthesised once per phrase and kept in memory, so it costs one call.
_ACKS = {
    "en-IN": ["Sure, let me check that for you.", "Okay, one moment while I look that up.", "Right, give me a second."],
    "hi-IN": ["ठीक है, मैं अभी देखती हूँ।", "जी, एक पल रुकिए, मैं चेक करती हूँ।", "अच्छा, ज़रा देखने दीजिए।"],
}
_ACK_CACHE: dict = {}


@router.get("/voice/ack")
async def ack(lang: str = "en-IN", n: int = 0):
    lang = lang if lang in _ACKS else "en-IN"
    phrases = _ACKS[lang]
    text = phrases[n % len(phrases)] if n >= 0 else phrases[0]
    key = (lang, text)
    if key not in _ACK_CACHE:
        try:
            _ACK_CACHE[key] = await engines.synthesize(text, lang)
        except Exception as e:
            log.warning("ack tts unavailable: %s", type(e).__name__)
            return Response(status_code=204)  # no acknowledgement is better than an error
    audio, mime = _ACK_CACHE[key]
    return Response(content=audio, media_type=mime)


@router.post("/voice/intent")
async def intent(payload: dict):
    """Small talk ("can you hear me?") is answered here and never sent to /ask; everything else is a query."""
    text = payload.get("text") if isinstance(payload, dict) else None
    after = isinstance(payload, dict) and payload.get("after_query") is True
    has_context = isinstance(payload, dict) and payload.get("has_context") is True
    result = smalltalk.classify(text, after_query=after, has_context=has_context)
    if result.pop("maybe", False):  # the rules are unsure: a model may say yes, anything else stays off-topic
        if await gate_llm.is_insurance(text, after or has_context):
            return {"kind": "query"}
    return result


@router.post("/voice/speech")
async def speech(payload: dict):
    """Turn a written /ask answer into natural spoken wording. Facts are checked in code; on any doubt the
    original wording comes back. The screen always shows the original answer."""
    if not isinstance(payload, dict) or not isinstance(payload.get("answer"), str) or not payload["answer"].strip():
        raise HTTPException(400, "answer is required")
    q = payload.get("question") if isinstance(payload.get("question"), str) else ""
    lang = payload.get("lang") if isinstance(payload.get("lang"), str) else "en-IN"
    return await conversation.conversational(q, payload["answer"][:MAX_TTS_INPUT], lang)


@router.post("/voice/speakable")
async def speakable(payload: dict):
    text, lang = _text_lang(payload)
    speech = to_speakable(text, lang)
    if not speech:
        if payload.get("refused") is True:
            speech = REFUSED_SPEECH
        elif payload.get("value") == "not_found":
            speech = NOT_FOUND_SPEECH
    srcs = payload.get("sources")
    return {"speech": speech, "sources": sources_for_screen(srcs if isinstance(srcs, list) else [])}

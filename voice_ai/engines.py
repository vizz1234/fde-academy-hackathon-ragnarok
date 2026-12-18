"""Speech engines. STT order: Sarvam Saaras v4 (codemix) -> Groq Whisper -> local faster-whisper. TTS: Sarvam Bulbul.

Facts used here are listed in voice_ai/SARVAM_API.md. Keys are read from the environment at call time and are
never placed in URLs, log lines or exception messages (only engine names and exception type names are kept).
"""
import asyncio
import base64
import logging
import os
import tempfile
import threading
from pathlib import Path

import httpx

from voice_ai.transcript import has_speech, is_hallucination

log = logging.getLogger("voice_ai.engines")

SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
SARVAM_STT_MODEL = "saaras:v4"
GROQ_STT_MODEL = "whisper-large-v3-turbo"
TTS_MODEL = "bulbul:v3"
TTS_SPEAKER = "shubh"
TTS_CODEC = "mp3"
TTS_MAX_CHARS = 2500
STT_TIMEOUT = httpx.Timeout(30.0, connect=8.0)
TTS_TIMEOUT = httpx.Timeout(30.0, connect=8.0)
GROQ_PROMPT = "claim, tyre, Nil Dep, IDV, depreciation, LaneSure, deductible, policy"

_MIME = {".webm": "audio/webm", ".ogg": "audio/ogg", ".wav": "audio/wav", ".mp3": "audio/mpeg",
         ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".flac": "audio/flac", ".aac": "audio/aac"}
_local_lock = threading.Lock()
_local_model = None


class ChatUnavailable(Exception):
    """The re-phrasing model failed. The caller falls back to the original wording."""


class SttNoSpeech(Exception):
    """The engines answered, but only with silence or noise (or made-up words). Not an outage."""

    def __init__(self, engines=()):
        self.engines = list(engines)
        super().__init__("no speech heard")


class SttUnavailable(Exception):
    """All STT engines failed. .engines lists engine names only."""

    def __init__(self, engines=()):
        self.engines = list(engines)
        super().__init__("speech-to-text unavailable: " + ", ".join(self.engines))


class TtsUnavailable(Exception):
    pass


def load_dotenv_keys(path=None):
    """Same tiny loader as app/app.py: KEY=VALUE lines, existing environment wins. Never prints values."""
    p = Path(path) if path else Path(__file__).resolve().parent.parent / "app" / ".env"
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def _key(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def _bcp47(language):
    if not language:
        return None
    lang = str(language).strip()
    if "-" in lang:
        return lang
    return {"hi": "hi-IN", "en": "en-IN"}.get(lang.lower(), lang.lower() + "-IN")


def _primary(language):
    return str(language).split("-")[0].lower() if language else None


def _mime_for(filename: str) -> str:
    return _MIME.get(Path(filename or "").suffix.lower(), "application/octet-stream")


def _local_transcribe(audio: bytes, suffix: str, language):
    """Local faster-whisper (lazy import, guarded by a lock). Tests monkeypatch this."""
    global _local_model
    with _local_lock:
        from faster_whisper import WhisperModel  # heavy and optional

        if _local_model is None:
            _local_model = WhisperModel(os.environ.get("WHISPER_MODEL", "base"), device="cpu", compute_type="int8")
        with tempfile.NamedTemporaryFile(suffix=suffix or ".webm", delete=False) as f:
            f.write(audio)
            path = f.name
        try:
            segments, _ = _local_model.transcribe(path, language=_primary(language), vad_filter=True)
            return " ".join(s.text.strip() for s in segments).strip()
        finally:
            os.unlink(path)


async def _sarvam_stt(audio: bytes, filename: str, language) -> str:
    data = {"model": SARVAM_STT_MODEL, "mode": "codemix"}
    lc = _bcp47(language)
    if lc:
        data["language_code"] = lc
    async with httpx.AsyncClient(timeout=STT_TIMEOUT) as c:
        r = await c.post(SARVAM_STT_URL, headers={"api-subscription-key": _key("SARVAM_API_KEY")}, data=data,
                         files={"file": (filename, audio, _mime_for(filename))})
    r.raise_for_status()
    j = r.json()
    return str(j.get("transcript") or j.get("text") or "").strip()


async def _groq_stt(audio: bytes, filename: str, language) -> str:
    data = {"model": GROQ_STT_MODEL, "response_format": "json", "temperature": "0", "prompt": GROQ_PROMPT}
    p = _primary(language)
    if p == "en":  # "hi" on Hinglish makes Whisper emit Devanagari for English words, so leave it to auto-detect
        data["language"] = p
    async with httpx.AsyncClient(timeout=STT_TIMEOUT) as c:
        r = await c.post(GROQ_STT_URL, headers={"Authorization": "Bearer " + _key("GROQ_API_KEY")}, data=data,
                         files={"file": (filename, audio, _mime_for(filename))})
    r.raise_for_status()
    return str(r.json().get("text") or "").strip()


async def _local_stt(audio: bytes, filename: str, language) -> str:
    return await asyncio.to_thread(_local_transcribe, audio, Path(filename or "").suffix or ".webm", language)


async def transcribe(audio: bytes, filename: str, language):
    """Return {"text", "engine"}. Raises SttUnavailable (engine names only) when every engine fails."""
    chain, skipped = [], []
    if _key("SARVAM_API_KEY"):
        chain.append(("sarvam-saaras-v4", _sarvam_stt))
    else:
        skipped.append("sarvam-saaras-v4")
    if _key("GROQ_API_KEY"):
        chain.append(("groq-whisper", _groq_stt))
    else:
        skipped.append("groq-whisper")
    # Deployed app uses the hosted APIs only; the local model is opt-in for laptop testing (VOICE_LOCAL_STT=1).
    if os.environ.get("VOICE_LOCAL_STT", "").strip() == "1":
        chain.append(("faster-whisper", _local_stt))
    else:
        skipped.append("faster-whisper")
    tried, answered = [], False
    for name, fn in chain:
        tried.append(name)
        try:
            text = await fn(audio, filename, language)
        except Exception as e:  # any failure falls through; log the type only (messages may carry URLs)
            log.warning("stt engine %s failed: %s", name, type(e).__name__)
            continue
        answered = True
        if has_speech(text) and not is_hallucination(text):
            return {"text": text.strip(), "engine": name}
        log.warning("stt engine %s returned no usable speech", name)
    if answered:
        raise SttNoSpeech(tried)
    raise SttUnavailable(tried + [f"{n} (not configured)" for n in skipped])


def _tts_lang(lang) -> str:
    l = (lang or "").strip().lower()
    if l.startswith("hi") or l == "hinglish":
        return "hi-IN"
    return "en-IN"


def _cut_sentence(text: str, limit: int = TTS_MAX_CHARS) -> str:
    if len(text) <= limit:
        return text
    head = text[:limit]
    m = max(head.rfind(". "), head.rfind("? "), head.rfind("! "), head.rfind("\u0964"))
    if m > 0:
        return head[: m + 1].strip()
    return head.rsplit(" ", 1)[0].strip() or head


async def synthesize(text: str, lang: str):
    """Return (audio_bytes, mime). Raises TtsUnavailable (no secrets in the message)."""
    if not _key("SARVAM_API_KEY"):
        raise TtsUnavailable("no TTS engine configured")
    body = {"text": _cut_sentence((text or "").strip()), "language_code": _tts_lang(lang), "model": TTS_MODEL,
            "speaker": TTS_SPEAKER, "output_audio_codec": TTS_CODEC}
    if not body["text"]:
        raise TtsUnavailable("empty text")
    try:
        async with httpx.AsyncClient(timeout=TTS_TIMEOUT) as c:
            r = await c.post(SARVAM_TTS_URL, headers={"api-subscription-key": _key("SARVAM_API_KEY")}, json=body)
        r.raise_for_status()
        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
        if ctype.startswith("audio/"):  # tolerate a raw-audio reply
            audio, mime = r.content, ctype
        else:
            audio = base64.b64decode(r.json()["audios"][0])
            mime = "audio/mpeg" if TTS_CODEC == "mp3" else "audio/wav"
    except Exception as e:
        log.warning("tts failed: %s", type(e).__name__)
        raise TtsUnavailable("TTS failed: " + type(e).__name__) from None
    if not audio:
        raise TtsUnavailable("empty audio")
    return bytes(audio), mime


GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
CHAT_MODEL_DEFAULT = "openai/gpt-oss-20b"


async def chat(messages, max_tokens: int = 700, temperature: float = 0.4) -> str:
    """One short completion on Groq, used only to re-phrase an answer for speech. Raises ChatUnavailable."""
    if not _key("GROQ_API_KEY"):
        raise ChatUnavailable("no chat model configured")
    body = {"model": os.environ.get("VOICE_CHAT_MODEL", CHAT_MODEL_DEFAULT), "messages": messages,
            "temperature": temperature, "max_tokens": max_tokens}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=6.0)) as c:
            r = await c.post(GROQ_CHAT_URL, headers={"Authorization": "Bearer " + _key("GROQ_API_KEY")}, json=body)
        r.raise_for_status()
        return str(r.json()["choices"][0]["message"]["content"] or "")
    except Exception as e:
        log.warning("chat failed: %s", type(e).__name__)
        raise ChatUnavailable("chat failed: " + type(e).__name__) from None

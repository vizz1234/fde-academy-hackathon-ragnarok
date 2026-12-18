"""Live speech-to-text relay:  WebSocket /voice/ws  <->  Sarvam realtime STT.

The browser cannot send the Sarvam key (a WebSocket cannot set custom headers, and the key must never reach the
browser), so this relay opens the Sarvam socket on the server and passes audio one way and text the other.

Browser -> server:  binary frames of 16 kHz mono 16-bit PCM (about 100 ms each); text frame {"event": "end"} when done.
Server -> browser:  {"type": "ready"}                       Sarvam session is open, start sending audio
                    {"type": "partial", "text": ...}        words so far in the current phrase (replaces the last partial)
                    {"type": "final",   "text": ...}        the finished phrase (code-mixed: English words in Latin script)
                    {"type": "error",   "code": ..., "fatal": bool}
                    {"type": "end", "reason": ...}          session over; the browser may close

Languages: language_code=auto + mode=codemix handles Hindi, English and Hinglish in one session (verified live).
Credit is billed per second of audio sent, so a session ends on its own after SESSION_MAX_S, or IDLE_S without
speech. Logs hold sizes, durations and codes only, never audio, transcripts or keys.
"""
import asyncio
import json
import logging
import os
import time
from collections import defaultdict, deque

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from voice_ai import engines
from voice_ai.ratelimit import client_key
from voice_ai.transcript import normalise_transcript

log = logging.getLogger("voice_ai.realtime")
router = APIRouter()

SARVAM_RT_URL = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
SESSION_MAX_S = 300  # hard cap per dictation
IDLE_S = 30  # no speech at all for this long: stop sending audio and close
MAX_FRAME = 16000  # bytes; Sarvam's fast mode rejects frames over 500 ms (16,000 bytes)
MAX_AUDIO_BYTES = int(32000 * SESSION_MAX_S * 1.1)  # 16 kHz 16-bit mono = 32,000 bytes per second, plus 10 percent
MAX_CONCURRENT = 2  # open dictations per client
MAX_STARTS_PER_MIN = 20

_open: dict = defaultdict(int)
_starts: dict = defaultdict(deque)


def _allowed(ws: WebSocket) -> bool:
    """Same-origin only: a page on another site must not be able to spend our credit."""
    origin = ws.headers.get("origin")
    if not origin:
        return True  # non-browser client (tests, curl)
    host = ws.headers.get("x-forwarded-host") or ws.headers.get("host") or ""
    return origin.split("://", 1)[-1].split("/")[0].lower() == host.split(",")[0].strip().lower()


async def _send(ws: WebSocket, obj: dict) -> bool:
    try:
        await ws.send_text(json.dumps(obj, ensure_ascii=False))
        return True
    except Exception:  # noqa: BLE001  (browser already gone)
        return False


@router.websocket("/voice/ws")
async def live_stt(ws: WebSocket):
    if not _allowed(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    key = engines._key("SARVAM_API_KEY")
    try:
        import websockets  # imported late: the REST dictation still works if the package is missing
    except Exception:  # noqa: BLE001
        key = ""
    if not key:
        await _send(ws, {"type": "error", "code": "unavailable", "fatal": True})
        await ws.close()
        return

    client = client_key(ws)
    now = time.monotonic()
    q = _starts[client]
    while q and now - q[0] > 60:
        q.popleft()
    if _open[client] >= MAX_CONCURRENT or len(q) >= MAX_STARTS_PER_MIN:
        await _send(ws, {"type": "error", "code": "rate_limited", "fatal": True})
        await ws.close()
        return
    q.append(now)
    _open[client] += 1
    started = time.monotonic()
    audio_bytes = 0
    try:
        try:
            up = await websockets.connect(
                f"{SARVAM_RT_URL}?language_code=auto&stream_type=fast&mode=codemix",
                additional_headers={"api-subscription-key": key},
                open_timeout=10, max_size=2 ** 20)
        except Exception as e:  # noqa: BLE001
            log.warning("realtime open failed: %s", type(e).__name__)
            await _send(ws, {"type": "error", "code": "unavailable", "fatal": True})
            await ws.close()
            return
        last_speech = time.monotonic()
        ended = asyncio.Event()

        async def to_sarvam():
            nonlocal audio_bytes
            sent_end = False
            try:
                while True:
                    msg = await ws.receive()
                    if msg.get("type") == "websocket.disconnect":
                        break
                    data = msg.get("bytes")
                    if data:
                        if audio_bytes > MAX_AUDIO_BYTES:
                            break  # more audio than the time cap allows: a client sending faster than real time
                        if len(data) <= MAX_FRAME:
                            audio_bytes += len(data)
                            await up.send(data)
                        continue
                    text = msg.get("text")
                    if text:
                        try:
                            ev = json.loads(text).get("event")
                        except Exception:  # noqa: BLE001
                            continue
                        if ev == "end":
                            sent_end = True
                            await up.send(json.dumps({"event": "end"}))
                            return  # keep reading from Sarvam until session.end
            except Exception:  # noqa: BLE001
                pass
            finally:
                if not ended.is_set() and not sent_end:
                    try:
                        await up.send(json.dumps({"event": "end"}))
                    except Exception:  # noqa: BLE001
                        pass

        async def to_browser():
            nonlocal last_speech
            try:
                async for raw in up:
                    if isinstance(raw, bytes):
                        continue
                    d = json.loads(raw)
                    ev = d.get("event")
                    if ev == "session.begin":
                        await _send(ws, {"type": "ready"})
                    elif ev in ("vad.speech_start", "transcript.partial", "transcript.final"):
                        last_speech = time.monotonic()
                        if ev == "transcript.partial":
                            await _send(ws, {"type": "partial", "text": d.get("text") or ""})
                        elif ev == "transcript.final":
                            await _send(ws, {"type": "final", "text": normalise_transcript(d.get("text") or "")})
                    elif ev == "error":
                        fatal = bool(d.get("is_fatal"))
                        log.warning("realtime error code=%s fatal=%s", d.get("code"), fatal)
                        await _send(ws, {"type": "error", "code": str(d.get("code") or "error"), "fatal": fatal})
                    elif ev == "session.end":
                        ended.set()
                        await _send(ws, {"type": "end", "reason": "done"})
                        return
            except Exception as e:  # noqa: BLE001
                log.info("realtime upstream closed: %s", type(e).__name__)
            finally:
                if not ended.is_set():
                    ended.set()
                    await _send(ws, {"type": "end", "reason": "closed"})

        async def watchdog():
            while not ended.is_set():
                await asyncio.sleep(1)
                t = time.monotonic()
                if t - started > SESSION_MAX_S or t - last_speech > IDLE_S:
                    ended.set()
                    await _send(ws, {"type": "end", "reason": "idle" if t - started <= SESSION_MAX_S else "limit"})
                    return

        tasks = [asyncio.create_task(to_sarvam()), asyncio.create_task(to_browser()), asyncio.create_task(watchdog())]
        await asyncio.wait({tasks[1], tasks[2]}, return_when=asyncio.FIRST_COMPLETED)
        for t in tasks:
            t.cancel()
        try:
            await up.close()
        except Exception:  # noqa: BLE001
            pass
    except WebSocketDisconnect:
        pass
    finally:
        _open[client] = max(0, _open[client] - 1)
        log.info("realtime done secs=%.1f audio_kb=%d", time.monotonic() - started, audio_bytes // 1024)
        try:
            await ws.close()
        except Exception:  # noqa: BLE001
            pass

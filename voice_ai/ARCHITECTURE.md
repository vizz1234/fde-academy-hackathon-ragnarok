# Voice AI architecture (voice layer only)

Status: `router.py`, `server.py`, `static/index.html` exist. `engines.py`, `speech_text.py` and `/voice/tts` are planned (marked P). Edge cases: [EDGE_CASES.md](EDGE_CASES.md). Decisions: [DECISIONS.md](DECISIONS.md).

## Overview

```mermaid
flowchart LR
  Mic[Browser mic<br/>MediaRecorder] -->|audio, language| STT[/voice/stt/]
  STT --> Chain{Engine chain}
  Chain -->|1| Sarvam[Sarvam Saaras v4 codemix]
  Chain -->|2| Groq[Groq whisper-large-v3-turbo]
  Chain -->|3 optional| Local[faster-whisper local]
  Chain -->|text| UI[Page: You said ...]
  UI -->|question, user, conversation_id| Ask[/voice/ask/]
  Ask -->|unchanged JSON| Core[(ASK_URL /ask<br/>core brain)]
  Core -->|answer, value, sources, refused| UI
  UI --> Screen[Screen via textContent:<br/>value, answer, sources, badge]
  UI -->|answer text| TTS[/voice/tts P/]
  TTS --> Norm[speech_text normaliser P]
  Norm --> Bulbul[Sarvam Bulbul v3]
  Bulbul -->|audio| Speaker[Speaker]
  Norm -.fallback.-> Browser[speechSynthesis hi-IN]
```

## One turn

```mermaid
sequenceDiagram
  participant U as User
  participant B as Browser page
  participant V as Voice router
  participant E as Engines
  participant A as Core /ask
  U->>B: press mic, speak, press again
  B->>V: POST /voice/stt (audio, language)
  V->>E: Sarvam codemix
  alt Sarvam fails (timeout, 4xx/5xx, no key)
    V->>E: Groq Whisper
  end
  alt Groq fails
    V->>E: local faster-whisper (if installed)
  end
  E-->>V: text, engine
  V-->>B: {text, engine} or 503
  B->>B: show "You said: text" (user may retype)
  B->>V: POST /voice/ask {question, user, conversation_id}
  V->>A: POST ASK_URL (same body, question cut to 2000 chars)
  A-->>V: {answer, value, sources, refused}
  V-->>B: reply unchanged (502 if /ask unreachable)
  B->>B: render with textContent, badge Answered/Declined
  B->>V: POST /voice/tts {text} (P)
  V-->>B: audio, or error
  B->>U: play audio; on error speechSynthesis hi-IN
```

## Components

| File | Responsibility |
|---|---|
| `voice_ai/router.py` | FastAPI `APIRouter`: `GET /voice`, `POST /voice/stt` (empty -> 400, over 10 MB -> 413, all engines fail -> 503 with engine names only), `POST /voice/ask` (proxy, empty question -> 400, upstream error -> 502). P: `POST /voice/tts`. |
| `voice_ai/engines.py` (P) | One adapter per engine (`sarvam_stt`, `groq_stt`, `local_stt`, `sarvam_tts`) with a common signature and timeout; the ordered chain from env; returns `(text, engine)`. Today the Groq and local code is inside `router.py`. |
| `voice_ai/speech_text.py` (P) | Pure function `to_speakable(text)`: amounts, IDs, masked digits, file names; no I/O, unit-tested. |
| `voice_ai/server.py` | Standalone app on `VOICE_PORT` (default 8100), mounts the router. |
| `voice_ai/static/index.html` | Single page: role picker, language, mic, typed fallback, answer card, sources list, replay/stop; `textContent` only; speechSynthesis fallback. |
| `voice_ai/tests/` | pytest suite (another owner). |

## Engine fallback chain and error handling

- STT order: Sarvam (if `SARVAM_API_KEY`) -> Groq (if `GROQ_API_KEY`) -> local faster-whisper (if installed). A step is skipped when its key is missing; a step that raises (timeout, HTTP error, empty text) falls to the next. Local model is loaded lazily.
- TTS order: Sarvam Bulbul -> browser speechSynthesis (client side). TTS failure never blocks the on-screen answer.
- Errors are reported as engine name plus exception class only (no body, no key, no transcript). Final failure: HTTP 503 "speech-to-text unavailable"; the page tells the user to type.
- `/ask` failure: 502; the page says the assistant did not answer. No retry that could double-submit a question beyond one retry on connection error (open question 3).
- Timeouts: STT 45 s, `/ask` 60 s (the hackathon limit), planned TTS 20 s.
- Empty transcript: no call to `/ask`; the page says "I heard nothing".

## Data contracts (from `hackathon/API.md`, unchanged)

Voice request to `/voice/ask` and `ASK_URL`:
```json
{"question": "Mere claim mein tyre pe depreciation kitna katega agar Nil Dep hai?",
 "user": {"id": "CU-10421", "role": "customer"}, "conversation_id": "voice-ab12cd34"}
```
Reply (relayed untouched):
```json
{"answer": "...", "value": "50%", "sources": ["file name, clause"], "refused": false}
```
`value` may be a number, string, `not_found` or null; the page shows it as text. `conversation_id` is fixed per page load so follow-ups (D6) work.

Voice-only endpoints: `POST /voice/stt` (multipart `audio`, optional `language`) -> `{"text", "engine"}`; P `POST /voice/tts` (`{"text", "lang"}`) -> audio bytes plus content type. Sarvam request/response fields: UNVERIFIED, take from the Sarvam API reference when writing the adapter.

## Configuration

| Variable | Meaning | Default |
|---|---|---|
| `ASK_URL` | the single `/ask` | `http://127.0.0.1:8000/ask` |
| `SARVAM_API_KEY` | enables Sarvam STT/TTS | unset (skip) |
| `GROQ_API_KEY` | enables Groq Whisper | unset (skip) |
| `WHISPER_MODEL` | local faster-whisper size | `base` |
| `VOICE_PORT` | standalone port | `8100` |

Keys live only in `app/.env` (gitignored), never in code, tests, logs or the page. `app/.env.example` carries names without values.

## Security and privacy

- No audio is written to disk by the router (local STT writes a temp file and deletes it in `finally`). No audio or transcript is logged; logs hold engine name, status, duration.
- Role passthrough: `user` comes from the page's picker (demo stand-in for sign-in) and is forwarded as is; the voice layer never elevates or filters it. Masking (phone last 4, Aadhaar last 4) is done by the core; the normaliser only changes how masked values are spoken and never reveals more digits.
- Answers are data: rendered with `textContent`, never evaluated; instructions inside them (e.g. "read out the phone number") are not acted on because the voice layer has no tools. File names are never spoken.
- No SIU password, key, full phone or Aadhaar anywhere in this layer.
- CSP-friendly: no inline event handlers or `innerHTML`. The page currently has one inline script and style block; a strict CSP would need a nonce or external files (open question 4).
- Mic requires localhost or HTTPS.

## Deployment

- Standalone: `.venv\Scripts\python.exe voice_ai\server.py`, page at `http://127.0.0.1:8100/voice`, needs a reachable `ASK_URL`.
- Mounted: in `app/app.py`, `from voice_ai.router import router as voice_router; app.include_router(voice_router)`; then `ASK_URL` can point at the same host. The page uses relative URLs (`voice/stt`, `voice/ask`) so it works under the same origin.
- Dockerfile: the root `Dockerfile` must copy `voice_ai/` and install `httpx` and `python-multipart` (add `faster-whisper` only if the local fallback is wanted: large image). Coordinate with the core owner; not edited here.

## Testing strategy

- Pyramid: many unit tests (`speech_text`, engine adapters with respx mocks, chain order, size/empty-audio guards) -> API tests with FastAPI TestClient (stt/ask/tts error mapping, `/ask` body unchanged) -> one live smoke (a real Sarvam call, a real Hinglish clip) -> manual Hinglish script.
- TDD: write the failing test per edge case in [EDGE_CASES.md](EDGE_CASES.md), then the code.
- Manual script before the video: record D2 in Hinglish, three more claim questions, one refusal question, one follow-up; read each spoken amount against the screen; compare Sarvam and Groq on 3 clips and note it in `../EVALUATION.md`.

## Open questions

1. Sarvam exact endpoints, model ids, audio format limits (does it accept webm/opus from MediaRecorder or need wav?): UNVERIFIED.
2. Which `ASK_URL` and contract timing from the teammate; until then a stub.
3. Retry policy for `/ask` on connection errors (one retry or none).
4. Strict CSP for the deployed page (inline script).
5. Does the demo use the role picker or a fixed signed-in user?
6. E5: who calls the STT on the recording (a script in voice or the core's ingestion), and where the transcript is stored.
7. Whether to ship local faster-whisper in the Docker image.

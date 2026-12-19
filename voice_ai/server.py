"""Run the voice page on its own:   python voice_ai/server.py     ->  http://127.0.0.1:8100/voice
It talks to the assistant's /ask at ASK_URL (default http://127.0.0.1:8000/ask). Binds to 127.0.0.1 only.

To serve it from the main assistant instead, add to app/app.py:
    from voice_ai.router import router as voice_router
    app.include_router(voice_router)
"""
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # lets `voice_ai` import when run as a script

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from voice_ai import engines  # noqa: E402
from voice_ai.realtime import router as realtime_router  # noqa: E402
from voice_ai.router import router  # noqa: E402

log = logging.getLogger("voice_ai.server")


@asynccontextmanager
async def lifespan(_app):
    engines.load_dotenv_keys()  # app/.env, setdefault, values never printed
    yield


app = FastAPI(title="LaneSure voice", lifespan=lifespan)
app.include_router(router)
app.include_router(realtime_router)


@app.exception_handler(Exception)
async def _unhandled(_request: Request, exc: Exception):
    log.error("unhandled error: %s", type(exc).__name__)  # type only: no traceback, no values
    return JSONResponse({"detail": "internal error"}, status_code=500)


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("VOICE_PORT", 8100)))

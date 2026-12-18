"""Run from the repository root: python app/webapp.py."""

import os
from pathlib import Path

from dotenv import load_dotenv

APP_FILE = Path(__file__).resolve()
load_dotenv(APP_FILE.with_name(".env"))
load_dotenv(APP_FILE.parents[1] / ".env.local")
from backend.main import app

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))

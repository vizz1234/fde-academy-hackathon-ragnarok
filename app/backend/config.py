import os
import shutil
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("DATA_DIR", str(APP_DIR.parent / "data"))).resolve()
STATE_DIR = Path(os.getenv("APP_STATE_DIR", str(APP_DIR / ".state"))).resolve()
RAG_URL = os.getenv("RAG_API_URL", "")
RAG_KEY = os.getenv("RAG_API_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
GCS_BUCKET = os.getenv("GCS_BUCKET", "").strip()
GCS_PREFIX = os.getenv("GCS_PREFIX", "lanesure-uploads").strip("/")
SIU_PDF_PASSWORD = os.getenv("SIU_PDF_PASSWORD", "Satara#SIU-1126")
MAX_BYTES = 10 * 1024 * 1024
TYPES = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".txt",
    ".md",
    ".csv",
    ".docx",
    ".xlsx",
    ".wav",
}


def tesseract_path():
    configured = os.getenv("TESSERACT_CMD") or shutil.which("tesseract")
    if configured:
        return configured
    windows_path = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")
    return str(windows_path) if windows_path.exists() else None

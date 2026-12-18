import logging
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import claims, data, rag, store
from .config import APP_DIR, MAX_BYTES, RAG_URL, STATE_DIR, TYPES, tesseract_path
from .extraction import extract
from .schemas import Ask, Reply

app = FastAPI(title="LaneSure Workspace", version="1.0.0")
log = logging.getLogger(__name__)


def identity(x_user_id: str = Header(default="CU-11738")):
    if not re.fullmatch(r"(CU|ST)-[0-9]{3,10}", x_user_id):
        raise HTTPException(400, "Select a valid demo identity.")
    return x_user_id


@app.get("/health")
def health():
    return {
        "status": "ok",
        "rag": "configured" if RAG_URL else "excerpt mode",
        "ocr": bool(tesseract_path()),
        "identity_mode": "hackathon_demo",
        "storage": "local volume",
    }


@app.get("/api/documents")
def list_documents(owner: Annotated[str, Depends(identity)]):
    return store.documents(owner)


@app.get("/api/data/tables")
def list_data_tables(owner: Annotated[str, Depends(identity)]):
    try:
        return {"tables": data.tables(owner)}
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/api/data/{table}")
def data_page(
    table: str,
    offset: int = 0,
    limit: int = 100,
    owner: Annotated[str, Depends(identity)] = "",
):
    if offset < 0 or limit != 100:
        raise HTTPException(
            400, "Use non-negative offsets and pages of exactly 100 rows."
        )
    try:
        return data.page(table, offset, limit, owner)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.post("/api/documents", status_code=201)
async def upload(
    file: Annotated[UploadFile, File()], owner: Annotated[str, Depends(identity)]
):
    name = Path((file.filename or "document").replace("\\", "/")).name[:180]
    ext = Path(name).suffix.lower()
    if ext not in TYPES:
        raise HTTPException(
            415, "Supported: PDF, PNG, JPG, WEBP, TXT, MD, CSV, DOCX and XLSX."
        )
    if len(store.documents(owner)) >= 50:
        raise HTTPException(
            409, "This workspace allows 50 documents. Remove unused files first."
        )
    data = await file.read(MAX_BYTES + 1)
    await file.close()
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(413, "Upload a non-empty file up to 10 MB.")
    doc_id = uuid.uuid4().hex
    folder = STATE_DIR / "files"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (doc_id + ext)
    path.write_bytes(data)
    store.put(doc_id, owner, name, len(data))
    try:
        blocks = await run_in_threadpool(extract, path)
        store.finish(doc_id, "ready", f"{len(blocks)} searchable passages", blocks)
    except ValueError as exc:
        store.finish(doc_id, "failed", str(exc), [])
    except Exception:
        log.exception("Extraction failed: %s", doc_id)
        store.finish(
            doc_id,
            "failed",
            "Could not read this file. Check the format or upload a readable copy.",
            [],
        )
    return store.get(doc_id, owner)


@app.get("/api/documents/{doc_id}")
def preview(doc_id: str, owner: Annotated[str, Depends(identity)]):
    doc = store.get(doc_id, owner)
    if not doc:
        raise HTTPException(404, "Document not found in this workspace.")
    return doc


@app.delete("/api/documents/{doc_id}", status_code=204)
def delete(doc_id: str, owner: Annotated[str, Depends(identity)]):
    doc = store.get(doc_id, owner)
    if not doc:
        raise HTTPException(404, "Document not found in this workspace.")
    (STATE_DIR / "files" / (doc["id"] + Path(doc["name"]).suffix.lower())).unlink(
        missing_ok=True
    )
    store.remove(doc_id, owner)


@app.post("/ask", response_model=Reply)
async def ask(req: Ask):
    question = req.question.strip()
    if not question:
        raise HTTPException(422, "Enter a question.")
    if (req.user.role == "customer") != req.user.id.startswith("CU-"):
        raise HTTPException(400, "The demo user ID and role do not match.")
    if re.search(
        r"\b(approve|delete|update|modify|insert|execute|consumer court|legal advice)\b",
        question,
        re.IGNORECASE,
    ):
        return Reply(
            answer="I can explain information, but cannot approve claims, change records or provide legal advice.",
            refused=True,
            mode="policy",
        )
    claim_ids = re.findall(r"CL-\d{2}-\d{7}", question.upper())
    if claim_ids:
        for claim_id in set(claim_ids):
            try:
                row = await run_in_threadpool(claims.status, claim_id, req.user)
            except (sqlite3.Error, ValueError, OSError):
                raise HTTPException(
                    503,
                    "The claims database is unavailable. Try a document question instead.",
                )
            if not row:
                return Reply(
                    answer="I cannot access that claim for this identity. Check the claim number and customer.",
                    refused=True,
                    mode="database",
                )
        if "status" in question.lower() and len(set(claim_ids)) == 1:
            return Reply(
                answer=f"Claim {row[0]} is {row[1]}.",
                value=row[1],
                sources=["database: claims, policies"],
                mode="database",
            )
        return Reply(
            answer="This claim is accessible, but policy calculations and detailed claim reasoning are not connected yet.",
            value="not_found",
            mode="integration_pending",
        )
    evidence = await run_in_threadpool(store.search, question, req.user.id)
    if req.user.role == "claims_executive":
        for e in evidence:
            e["text"] = re.sub(
                r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}",
                lambda m: "••••" + m[0][-4:],
                e["text"],
            )
            e["text"] = re.sub(
                r"(?<!\w)\+?\d[\d -]{8,}\d(?!\w)",
                lambda m: "••••" + re.sub(r"\D", "", m[0])[-4:],
                e["text"],
            )
    if not evidence:
        return Reply(
            answer="No matching passages were found in your uploads. Upload a relevant document, or ask for a claim status using its full claim number.",
            value="not_found",
            mode="excerpts",
        )
    if RAG_URL:
        try:
            return await rag.answer(req, evidence)
        except Exception:
            log.exception("RAG service failed; returning available evidence.")
            message = "The AI service is unavailable or returned an invalid answer. These matching excerpts are still available."
    else:
        message = "These passages match your question. AI synthesis is not connected yet; review the source text below."
    return Reply(
        answer=message,
        sources=[f"{e['source']}, {e['locator']}" for e in evidence],
        evidence=evidence,
        mode="excerpts",
    )


DIST = APP_DIR / "frontend" / "dist"
if (DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/", include_in_schema=False)
def chat_page():
    return page("index.html")


@app.get("/documents", include_in_schema=False)
def documents_page():
    return page("documents.html")


@app.get("/data", include_in_schema=False)
def data_explorer_page():
    return page("data.html")


def page(name):
    path = DIST / name
    if not path.exists():
        raise HTTPException(
            503, "Build the frontend: cd app/frontend && npm install && npm run build"
        )
    return FileResponse(path)

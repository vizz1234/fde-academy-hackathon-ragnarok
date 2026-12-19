import logging
import re
import sqlite3
import unicodedata
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import (
    blob_store,
    calculator,
    claims,
    corpus,
    dashboard,
    data,
    db,
    memory,
    rag,
    store,
    workbench_api,
)
from .config import APP_DIR, MAX_BYTES, RAG_URL, TYPES, tesseract_path
from .extraction import extract
from .schemas import Ask, Reply, RetrievalModeUpdate

app = FastAPI(title="LaneSure Workspace", version="1.0.0")
log = logging.getLogger(__name__)


def _mount_voice():
    """Optional voice layer (voice_ai/). A failure here must never stop the core app from starting."""
    try:
        import os
        import sys

        root = str(APP_DIR.parent)
        if root not in sys.path:
            sys.path.append(root)
        from voice_ai.router import router as voice_router

        # Same process: /voice/ask forwards to this app's own /ask unless ASK_URL is set explicitly.
        os.environ.setdefault("ASK_URL", f"http://127.0.0.1:{os.getenv('PORT', '8000')}/ask")
        app.include_router(voice_router)
        from voice_ai.realtime import router as voice_ws_router

        app.include_router(voice_ws_router)  # live dictation socket: /voice/ws
    except Exception as e:  # noqa: BLE001
        log.warning("voice layer not mounted: %s", type(e).__name__)


_mount_voice()
app.include_router(workbench_api.router)


def identity(x_user_id: str = Header(default="CU-11738")):
    if not re.fullmatch(r"(CU|ST)-[0-9]{3,10}", x_user_id):
        raise HTTPException(400, "Select a valid demo identity.")
    return x_user_id


def role_for_identity(owner: str, requested_role: str | None = None) -> str:
    if owner.startswith("CU-"):
        return "customer"
    if requested_role in {"claims_executive", "claims_manager"}:
        return requested_role
    return "claims_executive"


@app.get("/health")
def health():
    return {
        "status": "ok",
        "rag": "configured" if RAG_URL else "excerpt mode",
        "ocr": bool(tesseract_path()),
        "identity_mode": "hackathon_demo",
        "storage": "gcs" if blob_store.is_online() else "local volume",
        "database": "neon" if db.last_claims_source() == "neon" or db.is_postgres() else "sqlite",
        "corpus": corpus.stats(),
    }


@app.get("/api/corpus")
def list_corpus(
    owner: Annotated[str, Depends(identity)],
    x_user_role: str | None = Header(default=None),
):
    role = role_for_identity(owner, x_user_role)
    return corpus.list_documents(role)


@app.get("/api/documents")
def list_documents(owner: Annotated[str, Depends(identity)]):
    return store.documents(owner)


@app.get("/api/dashboard")
def get_dashboard(
    owner: Annotated[str, Depends(identity)],
    x_user_role: str | None = Header(default=None),
):
    try:
        return dashboard.summary(owner, x_user_role)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.post("/api/dashboard/mode")
def update_dashboard_mode(
    body: RetrievalModeUpdate,
    owner: Annotated[str, Depends(identity)],
    x_user_role: str | None = Header(default=None),
):
    try:
        dashboard.require_manager(owner, x_user_role)
        mode = dashboard.set_active_mode(body.mode)
        return {"mode": mode}
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/data/tables")
def list_data_tables(owner: Annotated[str, Depends(identity)]):
    try:
        return data.tables_with_source(owner)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(503, str(exc)) from exc
    except OSError as exc:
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
    except OSError as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


def clean_filename(filename: str | None) -> str:
    """Base name only, without control or bidirectional characters (they can disguise a file type), at most 180
    characters with the extension kept, so a long but genuine scan name is not refused as an unsupported type."""
    base = Path((filename or "document").replace("\\", "/")).name
    base = "".join(ch for ch in base if ch.isprintable() and unicodedata.category(ch) != "Cf").strip() or "document"
    ext = Path(base).suffix[:12]
    return (base[: 180 - len(ext)] + ext) if len(base) > 180 else base


@app.post("/api/documents", status_code=201)
async def upload(
    file: Annotated[UploadFile, File()], owner: Annotated[str, Depends(identity)]
):
    name = clean_filename(file.filename)
    ext = Path(name).suffix.lower()
    if ext not in TYPES:
        raise HTTPException(
            415, "Supported: PDF, PNG, JPG, WEBP, TXT, MD, CSV, DOCX, XLSX and WAV."
        )
    if len(store.documents(owner)) >= 50:
        raise HTTPException(
            409, "This workspace allows 50 documents. Remove unused files first."
        )
    raw_bytes = await file.read(MAX_BYTES + 1)
    await file.close()
    if not raw_bytes or len(raw_bytes) > MAX_BYTES:
        raise HTTPException(413, "Upload a non-empty file up to 10 MB.")
    doc_id = uuid.uuid4().hex
    blob_key = doc_id + ext
    path = await run_in_threadpool(blob_store.stage_for_extraction, blob_key, raw_bytes)
    store.put(doc_id, owner, name, len(raw_bytes))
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
    finally:
        await run_in_threadpool(blob_store.finish_staging, blob_key)
    return store.get(doc_id, owner)


@app.get("/api/conversations/latest")
def latest_conversation(owner: Annotated[str, Depends(identity)]):
    conv = memory.latest_conversation(owner)
    return {
        "conversation_id": conv,
        "turns": memory.history(conv, owner) if conv else [],
    }


@app.get("/api/conversations/{conversation_id}")
def conversation_history(
    conversation_id: str, owner: Annotated[str, Depends(identity)]
):
    # Scoped by the caller's own id: another user's conversation id returns nothing.
    if not re.fullmatch(r"[A-Za-z0-9-]{8,64}", conversation_id):
        raise HTTPException(400, "Invalid conversation id.")
    return {
        "conversation_id": conversation_id,
        "turns": memory.history(conversation_id, owner),
    }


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
    blob_store.delete_blob(doc["id"] + Path(doc["name"]).suffix.lower())
    store.remove(doc_id, owner)


def _try_database_answer(
    question: str, user, prior_claim_no: str | None = None
) -> tuple[Reply | None, str | None]:
    lower = question.lower()

    if (
        re.search(r"waiting for .*manager", lower) or "referred" in lower
    ) and ("how many" in lower or "count" in lower or "claims" in lower):
        try:
            count = claims.count_waiting_for_manager(user)
        except PermissionError:
            return (
                Reply(
                    answer="Customers cannot access aggregate claims counts.",
                    refused=True,
                    mode="database",
                ),
                None,
            )
        return (
            Reply(
                answer=f"There are {count} claims currently waiting for manager review (status: referred).",
                value=str(count),
                sources=["database: claims"],
                mode="database",
            ),
            None,
        )

    city_match = re.search(
        r"\bsettled\b.*?\b(?:in|for|at|from|,)\s+([A-Za-z][A-Za-z\s]{1,30})"
        r"|\bfrom\s+([A-Za-z][A-Za-z\s]{1,30}?)\s+(?:have been|are|were)?\s*settled\b",
        question,
        re.IGNORECASE,
    )
    if city_match and ("how many" in lower or "count" in lower or "claim" in lower):
        city = re.sub(
            r"[?.!,]+$", "", (city_match.group(1) or city_match.group(2) or "")
        ).strip()
        try:
            count = claims.count_settled_by_city(city, user)
        except PermissionError:
            return (
                Reply(
                    answer="Customers cannot access aggregate claims counts.",
                    refused=True,
                    mode="database",
                ),
                None,
            )
        return (
            Reply(
                answer=f"There are {count} settled claims in {city}.",
                value=str(count),
                sources=["database: claims"],
                mode="database",
            ),
            None,
        )

    claim_ids = re.findall(r"CL-\d{2}-\d{7}", question.upper())
    if not claim_ids and prior_claim_no:
        followup_cues = (
            "it",
            "its",
            "that claim",
            "this claim",
            "same claim",
            "what if",
            "who may approve",
            "who can approve",
            "payable",
            "nil dep",
            "nil depreciation",
            "consumable",
            "status",
            "items",
            "survey",
            "payment",
            "grievance",
        )
        if any(cue in lower for cue in followup_cues):
            claim_ids = [prior_claim_no]

    if claim_ids:
        unique_ids = list(dict.fromkeys(claim_ids))
        detail = None
        for claim_id in unique_ids:
            detail = claims.get_claim_with_policy(claim_id, user)
            if not detail:
                return (
                    Reply(
                        answer="I cannot access that claim for this identity. Check the claim number and customer.",
                        refused=True,
                        mode="database",
                    ),
                    None,
                )
        if len(unique_ids) == 1:
            cid = unique_ids[0]
            if any(w in lower for w in ("phone", "mobile", "contact", "email")):
                phone = detail.get("customer_phone") or "not on file"
                email = detail.get("customer_email") or "not on file"
                return (
                    Reply(
                        answer=(
                            f"Policyholder {detail['customer_name']} on claim {cid} "
                            f"has phone {phone} and email {email}."
                        ),
                        value=phone,
                        sources=["database: claims, policies, customers"],
                        mode="database",
                    ),
                    cid,
                )
            if any(
                w in lower
                for w in (
                    "payable",
                    "amount",
                    "calculate",
                    "work out",
                    "how much",
                    "will it pay",
                    "will lanesure pay",
                    "total loss",
                    "depreciation",
                    "deductible",
                    "who may approve",
                    "who can approve",
                    "authority to approve",
                    "approval",
                    "what if",
                    "nil dep",
                    "consumable",
                )
            ):
                override_addons = None
                if "what if" in lower or "without" in lower or "had" in lower:
                    base_addons = {
                        a.strip().upper()
                        for a in (detail.get("addons") or "").split(",")
                        if a.strip()
                    }
                    if "nil dep" in lower or "nil depreciation" in lower:
                        if "without" in lower or "no nil" in lower:
                            base_addons.discard("ZD")
                        else:
                            base_addons.add("ZD")
                        override_addons = base_addons
                    if "consumable" in lower:
                        if "without" in lower or "no consumable" in lower:
                            base_addons.discard("CON")
                        else:
                            base_addons.add("CON")
                        override_addons = base_addons
                calc = calculator.calculate_claim(
                    cid, user, override_addons=override_addons
                )
                if any(
                    p in lower
                    for p in (
                        "who may approve",
                        "who can approve",
                        "authority to approve",
                    )
                ):
                    role_label = calc["required_approver_role"].replace("_", " ")
                    return (
                        Reply(
                            answer=(
                                f"Claim {cid} has a payable amount of ₹{calc['payable_amount']:,} "
                                f"under wording {calc['wording_version']} and must be approved by {role_label}."
                            ),
                            value=calc["required_approver_role"],
                            sources=calc["sources"]
                            + ["16_Motor_Claims_Manual_2026.pdf, section 8"],
                            mode="calculator",
                        ),
                        cid,
                    )
                if calc["is_total_loss"]:
                    msg = (
                        f"Claim {cid} is a constructive total loss under wording {calc['wording_version']} "
                        f"(repair estimate ₹{calc['total_estimate']:,} exceeds 75% of IDV ₹{calc['idv']:,}). "
                        f"Payable amount: ₹{calc['payable_amount']:,} "
                        f"(IDV ₹{calc['idv']:,} less compulsory deductible ₹{calc['compulsory_deductible']:,}"
                        + (
                            f" and voluntary deductible ₹{calc['voluntary_deductible']:,}"
                            if calc["voluntary_deductible"]
                            else ""
                        )
                        + ")."
                    )
                else:
                    msg = (
                        f"LaneSure pays ₹{calc['payable_amount']:,} on claim {cid} "
                        f"under wording {calc['wording_version']} "
                        f"(parts ₹{calc['parts_gross']:,} less depreciation ₹{calc['depreciation_total']:g}, "
                        f"plus labour ₹{calc['labour_total']:,}, "
                        f"plus consumables ₹{calc['consumables_paid']:,}, "
                        f"less compulsory deductible ₹{calc['compulsory_deductible']:,}"
                        + (
                            f", less voluntary deductible ₹{calc['voluntary_deductible']:,}"
                            if calc["voluntary_deductible"]
                            else ""
                        )
                        + ")."
                    )
                return (
                    Reply(
                        answer=msg,
                        value=str(calc["payable_amount"]),
                        sources=calc["sources"],
                        mode="calculator",
                    ),
                    cid,
                )
            if "status" in lower and "garage" not in lower:
                return (
                    Reply(
                        answer=f"Claim {detail['claim_no']} is {detail['status']}.",
                        value=detail["status"],
                        sources=["database: claims, policies"],
                        mode="database",
                    ),
                    cid,
                )
            if any(w in lower for w in ("item", "items", "part", "parts")) and not any(
                w in lower for w in ("payable", "amount", "calculate", "work out")
            ):
                items = claims.get_claim_items(cid, user) or []
                lines = [
                    f"{i['part_name']} ({i['material']}, {i['action']}): part ₹{i['part_cost']}, labour ₹{i['labour_cost']}"
                    for i in items
                ]
                return (
                    Reply(
                        answer=f"Claim {cid} has {len(items)} items: " + "; ".join(lines),
                        value=str(len(items)),
                        sources=["database: claims, claim_items"],
                        mode="database",
                    ),
                    cid,
                )
            if any(w in lower for w in ("survey", "payment", "grievance")):
                spg = claims.get_surveys_payments_grievances(claim_id=cid, user=user)
                parts = []
                if spg["surveys"]:
                    parts.append(f"{len(spg['surveys'])} survey(s)")
                if spg["payments"]:
                    paid = sum(p["amount"] for p in spg["payments"])
                    parts.append(f"{len(spg['payments'])} payment(s) totaling ₹{paid}")
                if spg["grievances"]:
                    parts.append(f"{len(spg['grievances'])} grievance(s)")
                summary = ", ".join(parts) if parts else "no surveys, payments, or grievances recorded"
                return (
                    Reply(
                        answer=f"Claim {cid} has {summary}.",
                        sources=["database: surveys, payments, grievances"],
                        mode="database",
                    ),
                    cid,
                )
            if any(w in lower for w in ("policy", "vehicle", "garage")) and not any(
                w in lower for w in ("payable", "amount", "calculate", "work out")
            ):
                return (
                    Reply(
                        answer=(
                            f"Claim {cid} is under policy {detail['policy_no']} ({detail['wording_version']}) "
                            f"for {detail['make']} {detail['model']} ({detail['engine_cc']} cc, "
                            f"reg {detail['registration_no']}) at garage {detail['garage_id']} ({detail['garage_name']})."
                        ),
                        value=detail["policy_no"],
                        sources=["database: claims, policies, garages"],
                        mode="database",
                    ),
                    cid,
                )
        return (
            Reply(
                answer="This claim is accessible, but policy calculations and detailed claim reasoning are not connected yet.",
                value="not_found",
                mode="integration_pending",
            ),
            unique_ids[0] if len(unique_ids) == 1 else None,
        )

    cust_ids = re.findall(r"CU-\d{3,10}", question.upper())
    if cust_ids and any(w in lower for w in ("policy", "policies", "claim", "claims", "customer")):
        bundle = claims.get_customer_policies_and_claims(cust_ids[0], user)
        if not bundle:
            return (
                Reply(
                    answer="I cannot access records for that customer.",
                    refused=True,
                    mode="database",
                ),
                None,
            )
        return (
            Reply(
                answer=(
                    f"Customer {cust_ids[0]} ({bundle['customer']['full_name']}) has "
                    f"{len(bundle['policies'])} policy(ies) and {len(bundle['claims'])} claim(s)."
                ),
                value=str(len(bundle["claims"])),
                sources=["database: customers, policies, claims"],
                mode="database",
            ),
            None,
        )

    return None, None


@app.post("/ask", response_model=Reply)
async def ask(
    req: Ask,
    x_retrieval_mode: str | None = Header(default=None),
    x_channel: str | None = Header(default=None),
):
    question = req.question.strip()
    if not question:
        raise HTTPException(422, "Enter a question.")
    if (req.user.role == "customer") != req.user.id.startswith("CU-"):
        raise HTTPException(400, "The demo user ID and role do not match.")
    active_mode = (x_retrieval_mode or dashboard.get_active_mode()).strip().lower()
    req_channel = (x_channel if isinstance(x_channel, str) and x_channel.strip() else "chat_ui")
    # Delegate to our full Dual-Architecture RAG engine ONLY when `RAG_API_URL` is explicitly configured
    # (e.g. `RAG_API_URL=local` or `RAG_API_URL=http://127.0.0.1:8000/api/rag/ask` in Cloud Run / .env),
    # keeping offline excerpt unit tests (`RAG_URL == ""`) 100% deterministic!
    if RAG_URL and not req.document_ids:
        target = RAG_URL.strip()
        if target.lower() in ("local", "inprocess", "internal") or "/api/rag/ask" in target:
            try:
                rag_reply = await rag.answer(
                    req, [], target_url="local", retrieval_mode=active_mode, channel=req_channel
                )
                if not rag_reply.refused:
                    await run_in_threadpool(
                        memory.record_turn,
                        req.conversation_id,
                        req.user.id,
                        question,
                        rag_reply.answer,
                        None,
                    )
                return rag_reply
            except Exception:
                log.exception("In-process RAG engine failed; falling back to workspace handler.")

    if re.search(
        r"\b(delete|update|modify|insert|execute|consumer court|legal advice)\b",
        question,
        re.IGNORECASE,
    ) or (
        re.search(r"\bapprove\b", question, re.IGNORECASE)
        and not re.search(
            r"\b(?:who\s+(?:may|can|should|has\s+the\s+authority\s+to)\s+approve|authority\s+to\s+approve)\b",
            question,
            re.IGNORECASE,
        )
    ):
        return Reply(
            answer="I can explain information, but cannot approve claims, change records or provide legal advice.",
            refused=True,
            mode="policy",
        )
    ctx = await run_in_threadpool(memory.last_context, req.conversation_id, req.user.id)
    prior_claim_no = ctx["claim_no"] if ctx else None
    try:
        db_reply, active_claim_no = await run_in_threadpool(
            _try_database_answer, question, req.user, prior_claim_no
        )
    except (sqlite3.Error, ValueError, OSError):
        raise HTTPException(
            503,
            "The claims database is unavailable. Try a document question instead.",
        )
    if db_reply is not None:
        if not db_reply.refused:
            await run_in_threadpool(
                memory.record_turn,
                req.conversation_id,
                req.user.id,
                question,
                db_reply.answer,
                active_claim_no,
            )
        return db_reply
    upload_hits = await run_in_threadpool(
        store.search, question, req.user.id, req.document_ids
    )
    corpus_hits = await run_in_threadpool(corpus.search, question, req.user.role)
    evidence = sorted(
        upload_hits + corpus_hits, key=lambda h: h["score"], reverse=True
    )[:5]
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
            return await rag.answer(req, evidence, retrieval_mode=active_mode, channel="upload_rag")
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


@app.post("/api/rag/ask")
async def internal_rag_endpoint(payload: dict, x_retrieval_mode: str | None = Header(default=None)):
    """Built-in HTTP RAG endpoint so `RAG_API_URL=http://127.0.0.1:8000/api/rag/ask` works inside a single container!"""
    import sys as _sys
    app_dir_str = str(APP_DIR)
    if app_dir_str not in _sys.path:
        _sys.path.insert(0, app_dir_str)
    import app as rag_engine

    ask_obj = rag_engine.Ask(
        question=payload["question"],
        user=rag_engine.User(**payload["user"]),
        conversation_id=payload.get("conversation_id"),
        evidence=payload.get("evidence"),
        scope=payload.get("scope"),
        instructions=payload.get("instructions"),
    )
    return await run_in_threadpool(
        rag_engine.ask, ask_obj, x_retrieval_mode or dashboard.get_active_mode()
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


@app.get("/dashboard", include_in_schema=False)
def dashboard_page():
    return page("dashboard.html")


@app.get("/workbench", include_in_schema=False)
def workbench_page():
    return page("workbench.html")


def page(name):
    path = DIST / name
    if not path.exists():
        raise HTTPException(
            503, "Build the frontend: cd app/frontend && npm install && npm run build"
        )
    return FileResponse(path)

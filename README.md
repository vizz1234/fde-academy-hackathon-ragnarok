# LaneSure Claims Desk AI — Neuro-Symbolic & "Legal-Git" Graph-RAG Assistant

**Built at FDE Academy Hackathon RAGnarök** · FDE Academy Founding Summit, Goa · 18 to 19 December 2026 · Hiring partner: Algoleap

A dual-process (**System-1 Local ONNX + Neuro-Symbolic / System-2 Open-Source LLM**) claims-desk assistant for **LaneSure General Insurance** that unifies 107 multimodal documents and a 9-table SQLite claims database to deliver clause-cited answers, ₹0-drift actuarial settlements, strict role-based privacy masking, and verifiable refusals.

| | |
|---|---|
| **Live assistant** | `https://YOUR-CLOUD-RUN-URL/ask` (React Workspace at `/`, Hands-Free Voice UI at `/voice`, Data Explorer at `/data`, Manager Dashboard at `/dashboard`, **Outer-Loop Harness Workbench at `/workbench`**, OpenAPI at `/docs`) |
| **Video walkthrough** | `[PASTE-UNLISTED-VIDEO-LINK-HERE]` (8–10 minutes) |
| **Team** | See [TEAM.md](TEAM.md) |

---

## What it does

1. **"Legal-Git" Normative Hierarchy & Supersession Graph (`100% Deciding-Clause Recall@5`):** Parses wordings (`v3`, `v4`, `v5`), add-ons, manuals, 25 circulars, 50 weekly bulletins (including retroactive date corrections), `Annexure C` endorsements (`E-07` approved vs. `E-09` proposed), and Word XML tracked changes into **397 Canonical Clause Units**—automatically walking `†` footnotes, defined terms (`Metro City` in `1.14`), circular withdrawal chains (`LS-CL-2026-33 -> 36 -> 43`), and contract-over-manual supremacy (`Manual 2.1`).
   - *Example:* *"A car could not be driven after a collision near Pune and was hauled to the workshop on a flatbed. What is the most LaneSure will reimburse?"* -> **`₹2,500`**, citing `16_Motor_Claims_Manual_2026.pdf, section 1.14` and `endorsement E-07`.
2. **100% Offline Multimodal Ingestion + Defeating Poisoned PDFs & Strikethrough Handwriting:** Uses local `RapidOCR` + `Tesseract` + **OpenCV horizontal-morphology strikethrough segmentation** + `faster-whisper (int8)` + cross-sheet Excel formula evaluation + dynamic AES password discovery (`Satara#SIU-1126` from CP1252 IT tickets).
   - *Example:* Reads struck-through `~~98,400~~` vs. corrected **`1,62,400 km`** on `SV-26-0002811_field_note.jpg`, catches the poisoned text layer in `Circular_LS-CL-2026-44_scanned.pdf` (`Rs 1,60,000` text vs. **`₹1,00,000`** visual scan!), and computes grievance resolution deadlines from `helpline_recording_0412.wav`.
3. **Neuro-Symbolic Actuarial Settlement Engine & Dual-Gate RBAC/PII Firewall (`₹0 Math Error, 0 Leaks`):** Computes exact rupee payouts in pure Python (`v3`/`v4`/`v5`, completed-month vehicle age, 2-claim `Nil Dep` exhaustion, `v5` `₹5,000` consumables cap, `>75% IDV` Constructive Total Loss, and Region West-3 flood circulars), verifies scanned written authorisation letters (`Authorisation_CL-26-0002846_scan.pdf`), neutralizes planted prompt injections, and deterministically masks phones, emails, and 12-digit Aadhaar numbers.
   - *Example:* *"Calculate what we owe on claim CL-26-0004501 after depreciation and deductibles."* -> **`₹31,210`** (`Nil Depreciation` exhausted on 3rd policy-year claim per `03_Addon_Covers_Wording.pdf, clause N3`).
4. **4-Pillar Outer-Loop Workbench Harness (`/workbench` + `app/harness/`):** Wraps the fast inner loop with **3-Tier RBAC & Corpus-Hash-Protected Memory** (Episodic, Claim/Entity, and Versioned Procedural Playbook), **OpenTelemetry Multi-Span Observability & Drift Alerts**, **Online Reference-Free + Offline Root-Cause Evals**, and an **Eval-Gated Feedback -> Improvement Loop** (👎 Flag/Correction -> Auto-Regression Test + Synonym/Procedural Patch -> Eval Gate -> `v1 -> v2` Live Promotion & 1-Click Rollback).

---

## How it works

```mermaid
flowchart LR
    subgraph Callers["Callers (POST /ask & Voice)"]
        CU(["Customer"])
        EX(["Claims Executive"])
        MG(["Claims Manager"])
    end

    subgraph S1["System-1 Fast Plane (<40ms Local ONNX & Python, 0 API Calls)"]
        GATE["Scope & RBAC Gate<br/>+ Written Auth Verifier"]
        MEM["Session Resolver<br/>(conversation_id & F8 Ambiguity)"]
        ACT["Neuro-Symbolic Actuarial<br/>& Garage Timeline Engine"]
        RET["Hybrid RRF (bge-small ONNX + Atomic BM25)<br/>+ Cross-Encoder Gate + Legal-Git Graph"]
    end

    subgraph Data["Unified Data Plane (Read-Only)"]
        ING["Multimodal Ingestion (107 files -> 397 CCUs)<br/>RapidOCR + OpenCV Strikethrough + Whisper<br/>Excel Formula Eval + DOCX XML + AES Decrypt"]
        DB[("SQLite Claims DB<br/>9 Tables (mode=ro)")]
    end

    subgraph S2["System-2 Synthesis & Redaction"]
        LLM["OpenRouter Open-Source Chain<br/>(Gemma-4-26B / Qwen-3.7 / Nemotron)"]
        RED["Deterministic PII &<br/>Poison-Trap Redactor"]
    end

    CU & EX & MG --> GATE --> MEM
    MEM --> ACT & RET
    DB --> ACT
    ING --> RET & ACT
    ACT & RET --> LLM --> RED
```

---

## Run it on your laptop

```bash
pip install -r app/requirements.txt
npm --prefix app/frontend ci && npm --prefix app/frontend run build
cp app/.env.example app/.env        # paste your OPENROUTER_API_KEY (RAG_API_URL=local is pre-set!)
python app/webapp.py                # serves React UI (/), Voice (/voice), Data Explorer (/data), /ask and /docs on :8000
# (Or run the standalone headless RAG API directly via: python app/app.py)
```

Evaluate all 44 automated scenarios (53 questions), our 16 custom generalization & guardrail tests, and the Hybrid vs. Vectorless architecture shootout:

```bash
python tools/runner.py --url http://127.0.0.1:8000/ask --questions scenarios/questions.jsonl --out answers.jsonl
python tools/score.py --scorecard SCORECARD.md

# Custom out-of-distribution, guardrail & 3-Way Architecture + Scaling comparison (`hybrid_graph` vs `vectorless_ml` vs `vectorless_llm`):
python tools/runner.py --url http://127.0.0.1:8000/ask --questions eval/questions.jsonl --out eval/answers.jsonl
python tools/score.py --key eval/key.jsonl --answers eval/answers.jsonl
python eval/benchmark_retrieval.py
python eval/compare_architectures.py
```

---

## Results

| Test Suite | Result |
|---|---|
| **RAGnarök Official Scenarios — `hybrid_graph` (Default)** ([SCORECARD.md](SCORECARD.md)) | **110 of 110 checked points (44 / 44 scenarios)** — L1: `7/7`, L2: `28/28`, L3: `51/51`, L4: `24/24` (+ Voice `D9`); stays flat (~**290 ms** Stage-1) even at **$N=10,000$ docs** |
| **RAGnarök Official Scenarios — `vectorless_ml` (Open-Source ML / `Kev` Decision Router)** ([EVALUATION.md](EVALUATION.md)) | **110 of 110 checked points (44 / 44 scenarios)** — 0 vectors, 0 generated router tokens (1 LLM call total), Pydantic line-span & substring verified |
| **RAGnarök Official Scenarios — `vectorless_llm` (Generative LLM `Choice` Router)** ([EVALUATION.md](EVALUATION.md)) | **110 of 110 checked points (44 / 44 scenarios)** — 2 LLM calls/query baseline |
| **Custom Generalization, Adversarial & Guardrail Suite** ([eval/](eval/)) | **38 of 38 points (14 / 14 scenarios, 16 / 16 questions)** across all 3 retrieval modes |
| **Retrieval Quality** ([EVALUATION.md](EVALUATION.md)) | **100.0% Deciding-Clause Recall@5** (up from 0.0% baseline) · **97.4% File Recall@5 / 100.0% @8** (up from 47.4% baseline) |

---

## Open-Source Stack & Tools Used

- **Web & Validation:** `FastAPI`, `Uvicorn`, `Pydantic`
- **Local ONNX Retrieval & System-1 Reranking:** `fastembed` (`BAAI/bge-small-en-v1.5` dense embeddings + `Xenova/ms-marco-MiniLM-L-6-v2` cross-encoder), `rank-bm25`, `numpy`
- **Local Multimodal Ingestion:** `PyMuPDF`, `pdfplumber`, `pypdf` + `cryptography`, `RapidOCR (ONNX)`, `pytesseract` (`Tesseract OCR`), `opencv-python-headless`, `faster-whisper (int8)`, `openpyxl`, `python-docx` / `xml.etree.ElementTree`
- **Open-Source LLMs (via OpenRouter):** `google/gemma-4-26b-a4b-it(:free)`, `qwen/qwen3.7-flash`, `nvidia/nemotron-3.5-lightning:free`, `nvidia/nemotron-3-ultra-550b-a55b:free`

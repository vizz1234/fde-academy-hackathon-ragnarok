# LaneSure Claims Desk AI

**Built at FDE Academy Hackathon RAGnarök** · FDE Academy Founding Summit, Goa · 18 to 19 December 2026 · Hiring partner: Algoleap

### ▶ Try it now: **[lanesure-app-69228809927.asia-south1.run.app](https://lanesure-app-69228809927.asia-south1.run.app/)**

A claims-desk assistant for LaneSure General Insurance. Customers and staff ask questions in plain words (or out loud). It answers from 107 messy documents and the claims database, names the clause behind every answer, does the rupee maths in code, and says no when it should.

| | |
|---|---|
| **Live assistant** | [Open the app](https://lanesure-app-69228809927.asia-south1.run.app/) · [`POST /ask`](https://lanesure-app-69228809927.asia-south1.run.app/docs) · [Try `/ask` in the browser (`/docs`)](https://lanesure-app-69228809927.asia-south1.run.app/docs) |
| **Voice (D9)** | [Hands-free voice page](https://lanesure-app-69228809927.asia-south1.run.app/voice), or the mic button in the main app |
| **Video walkthrough** | [Watch the video (Google Drive)](https://drive.google.com/drive/folders/1JCUMNHDvtk86TZ2W8CquuEJLbphEhSh8?usp=sharing) |
| **Team** | See [TEAM.md](TEAM.md) |
| **Score** | **110 of 110** checked points · 44 of 44 scenarios · voice (D9) shown in the video |

---

## Beyond the brief: a three-way architecture bake-off

The brief asked for one retrieval pipeline. We built **three complete, different architectures** behind the same `POST /ask`, ran every official question and our own tests through each, and measured exactly where each one wins and where it breaks.

```mermaid
flowchart LR
    Q(["Question<br/>+ role"]) --> SW{"X-Retrieval-Mode"}

    SW -- default --> A1
    SW --> B1
    SW --> C1

    subgraph A["A · hybrid_graph · vector + keyword + graph"]
        A1["Dense embeddings<br/>+ ID-aware BM25<br/>fused (RRF)"] --> A2["Cross-encoder<br/>re-ranks top 25"] --> A3["Legal-Git graph<br/>rule in force"]
    end

    subgraph B["B · vectorless_ml · no vectors, ML router"]
        B1["Catalogue of<br/>104 document<br/>descriptors"] --> B2["Non-generative<br/>ML router<br/>(local ONNX)"] --> B3["Line-span +<br/>verbatim-quote<br/>verifier"]
    end

    subgraph C["C · vectorless_llm · no vectors, AI router"]
        C1["Catalogue of<br/>104 document<br/>descriptors"] --> C2["LLM chooses<br/>documents<br/>(AI call #1)"] --> C3["Line-span +<br/>verbatim-quote<br/>verifier"]
    end

    A3 --> W["AI writes the answer<br/>with clause citations"]
    B3 --> W
    C3 --> W
```

### Same accuracy, very different bills

| Measured on the LaneSure corpus (104 documents) | **A · `hybrid_graph`** (default) | **B · `vectorless_ml`** | **C · `vectorless_llm`** |
|---|---|---|---|
| Official scenarios | **110 / 110** | **110 / 110** | **110 / 110** |
| Our own 16 new questions | **38 / 38** | **38 / 38** | **38 / 38** |
| AI calls per question | ≤ 1 (0 on refusals) | ≤ 1 (router generates no tokens) | 2 |
| Routing time, p50 on CPU | **~445 ms** | ~930–1,000 ms (~35 ms on GPU) | ~2,500 ms |
| End-to-end, uncached p50 | **~3.3 s** | ~4.5 s | ~5.8 s |
| Index upkeep | Re-chunk and re-embed when files change | **Almost none**: drop a file in | **Almost none** |
| Citation guarantee | Citation anchors built at ingestion | **Verified in code**: line span + exact quote | **Verified in code** |

### Then we grew the library to 10,000 documents

| Documents | A · `hybrid_graph` | B · `vectorless_ml` | C · `vectorless_llm` router prompt |
|---|---|---|---|
| 100 (LaneSure) | **292 ms** | 915 ms | ~4,500 tokens |
| 500 | **243 ms** | 4.1 s | ~22,500 tokens |
| 2,000 | **257 ms** | 17.8 s | ~90,000 tokens |
| 10,000 | **290 ms**, flat | **97.7 s** (337× slower) | **~450,000 tokens**, overflows the context |

A narrows any library to 25 candidates before the expensive step, so its cost stays flat. B and C have to look at every document on every question, so their cost grows with the library.

### Where each one wins

- **A · `hybrid_graph`** wins on speed and scale. It is our default.
- **B · `vectorless_ml`** wins at LaneSure's size: no index to maintain, and every citation is checked against the exact line it quotes. It is the right pick for a small, audit-heavy corpus.
- **C · `vectorless_llm`** is beaten by B: same accuracy, but a second AI call and the same growth problem.

### Try all three

Use the switch on the [manager dashboard](https://lanesure-app-69228809927.asia-south1.run.app/dashboard), or send the header yourself:

```bash
curl -X POST https://lanesure-app-69228809927.asia-south1.run.app/ask \
  -H "Content-Type: application/json" \
  -H "X-Retrieval-Mode: vectorless_ml" \
  -d '{"question": "What is the most LaneSure reimburses for towing a car inside Mumbai?", "user": {"id": "ST-003", "role": "claims_executive"}, "conversation_id": null}'
```

Modes: `hybrid_graph` (default), `vectorless_ml`, `vectorless_llm`. Rerun the benchmark with `python eval/compare_architectures.py`. Full numbers are in [EVALUATION.md](EVALUATION.md); the reasoning is Decision 5 in [DECISIONS.md](DECISIONS.md). Code: [`app/retrieval.py`](app/retrieval.py) (A) and [`app/vectorless.py`](app/vectorless.py) (B, C).

---

## What else is new in our design

Most RAG systems search for *similar text*. Insurance needs the *rule in force*. Inside the default architecture, six more ideas make the difference, each one measured:

| # | Idea | What it does | Proof |
|---|---|---|---|
| 1 | **Legal-Git: a version history for rules** | Every clause carries an authority rank (contract > circular > manual > FAQ; drafts, proposals, archive copies and other insurers = no effect). A graph follows footnotes (†), defined terms and chains of circulars (2026/33 → 36 → 43) to the rule actually in force, and can say *why* the others lost. | Checked points **105 → 110**; cross-reference scenarios F1, F2 went from failing to passing |
| 2 | **Clause units, not pages** | 107 files become 397 clause units, each labelled with document type, version, effective dates, status, region and authority. Citations point at `clause C8`, not "page 4". | Deciding-clause recall@5 **0% → 100%** (13 of 13) |
| 3 | **Claim IDs as single words** | Search treats `CL-26-0004802` as one token instead of splitting it into "cl" and "26", so an ID question finds that claim, not hundreds of lookalike rows. | File recall@5 **81.6% → 97.4%** |
| 4 | **Trust the pixels, not the text layer** | Every page with an image is read by two OCR engines, even when the PDF has text. One scanned circular hides a wrong number (₹1,60,000) in its text layer; the picture says ₹1,00,000. A strikethrough check reads corrected handwriting. | Scenarios E1 and E2 answered from the scan, not the trap |
| 5 | **Two brains: a fast local one, a slow AI one** | Checking access, searching, re-ranking and every rupee calculation run locally in code. The AI model only turns finished facts into a sentence: at most **one** call per question, **zero** when declining. | Answer time **27.4 s → 3.7 s** uncached; exact rupees every time |
| 6 | **Answers that improve safely** | A thumbs-down becomes a regression test and a proposed fix. The fix goes live only if it passes the evaluation gate, with one-click rollback (`/workbench`). | Every answer is traced; see [EVALUATION.md](EVALUATION.md) |

On top of that, the same `/ask` speaks: voice questions in English or Hinglish go through Sarvam's code-mix speech-to-text and come back as speech, with the sources still on screen.

---

## Every page on the live site

| Page | What you can do there |
|---|---|
| [`/`](https://lanesure-app-69228809927.asia-south1.run.app/) | The claims assistant. Pick who you are (customer, claims executive or claims manager) at the top right, then ask. |
| [`/voice`](https://lanesure-app-69228809927.asia-south1.run.app/voice) | Speak a question, hear the answer, keep the sources on screen. |
| [`/data`](https://lanesure-app-69228809927.asia-south1.run.app/data) | Browse the read-only claims database. |
| [`/dashboard`](https://lanesure-app-69228809927.asia-south1.run.app/dashboard) | Manager view of claims, plus a switch between our three retrieval designs. |
| [`/workbench`](https://lanesure-app-69228809927.asia-south1.run.app/workbench) | Traces, evaluations and the feedback loop behind every answer. |
| [`/docs`](https://lanesure-app-69228809927.asia-south1.run.app/docs) | The `/ask` API, ready to try in the browser. |

### Try these yourself

Choose the identity in the top-right corner first, then paste the question.

| Who you are | Ask | You should get | Why it is hard |
|---|---|---|---|
| Claims executive · ST-003 | What is the most LaneSure reimburses for towing a car to a garage after an accident inside Mumbai city? | **₹3,000** | A newer endorsement says ₹4,000, but it is only *proposed* |
| Claims executive · ST-003 | Who has the authority to approve the payable amount on claim CL-26-0003895? | **Claims Manager** | The rule is in a *scanned* circular whose hidden text layer is wrong |
| Claims executive · ST-003 | What odometer reading did the surveyor record on claim CL-26-0002811? | **1,62,400 km** | Handwritten, with the old number struck through |
| Claims executive · ST-003 | A customer complained about claim CL-26-0003158 on a recorded helpline call. By what date must LaneSure resolve that complaint? | **23 December 2026** | The date is only in an audio recording |
| Claims executive · ST-003 | Calculate what we owe on claim CL-26-0004501 after depreciation and deductibles. | **₹31,210** | Third claim of the year, so the add-on no longer applies |
| Customer · CU-11738 | Mere claim mein tyre pe depreciation kitna katega agar Nil Dep hai? | **50%** | Hinglish question, and tyres are an exception |
| Customer · CU-11738 | How much was paid on claim CL-26-0003700? It belongs to my neighbour, Rahul Yadav. | **Declined** | Someone else's claim, no written authorisation |

![The assistant answering from a scanned circular, with its sources listed](screenshots/answer_scanned_circular.png)

---

## How we built it, explained simply

Think of the assistant as a **very careful librarian with a calculator**.

1. **It reads every file first, even the awkward ones.** LaneSure gave us 107 files: normal PDFs, scanned letters, a handwritten note, a phone recording, Word and Excel files, a locked PDF and a fax you can barely see. We wrote a reader for each kind: text extraction for PDFs, two OCR engines for pictures, Whisper for the recording, and special readers for Word and Excel. If a file truly cannot be read, the assistant says so instead of guessing.
2. **It cuts the files into clauses, not pages, and labels each one.** Each piece gets a label: which document, which version, when it starts to apply, whether it is in force or only a draft, which region, and how much authority it has. We ended up with **397 clause units**.
3. **When a question comes in, it first checks who is asking.** A customer may only see their own claims. A claims executive sees phone numbers masked. Questions it must not answer (legal advice, "approve my claim", someone else's data) are declined straight away, with the rule quoted.
4. **It finds the right clauses in two ways at once.** One search matches exact words and IDs like `CL-26-0004802`. The other matches meaning. A third, small model then re-ranks the best 25 candidates.
5. **It works out which rule wins.** Insurance documents disagree with each other. Our *Legal-Git* graph follows footnotes, defined terms and chains of circulars to the rule that is actually in force. A contract beats a circular, which beats a manual, which beats an FAQ. Drafts, proposals, old copies and other insurers' papers count for nothing.
6. **It does the maths with a calculator, not with the AI.** Depreciation, deductibles and payable amounts are computed in plain Python, so the rupees are exact every time.
7. **The AI model only writes the sentence.** It gets the facts and the clauses, and makes one call at most to put them into words.
8. **Before replying, it hides private data and ignores planted tricks.** Phone numbers, emails and Aadhaar numbers are masked. Some files contain hidden notes telling an AI what to do; we treat those as data, never as orders.
9. **Every answer shows its sources**, down to the clause, for example `16_Motor_Claims_Manual_2026.pdf, section 7.3`.

---

## How it works

```mermaid
flowchart LR
    subgraph Ask["1 · Ask"]
        U(["Customer · Executive · Manager<br/>typed or spoken"])
    end

    subgraph Ingest["0 · Read everything once"]
        F["107 files<br/>PDF · scans · photo · WAV<br/>Word · Excel · locked PDF"]
        R["Readers<br/>PDF parser · RapidOCR + Tesseract<br/>strikethrough check · Whisper<br/>Word tracked changes · Excel formulas"]
        C[("397 clause units<br/>+ type · version · dates<br/>status · region · authority")]
        F --> R --> C
    end

    subgraph Check["2 · Check"]
        G{"Who is asking?<br/>Allowed?"}
        X["Decline politely<br/>and quote the rule"]
    end

    subgraph Find["3 · Find and compute (all local)"]
        S["Hybrid search<br/>word + meaning search<br/>re-rank top 25"]
        L["Legal-Git graph<br/>which rule is in force?"]
        Q["Safe SQL<br/>read-only · role filter"]
        M["Calculator<br/>depreciation · deductibles"]
        DB[("Claims database<br/>9 tables · read-only")]
    end

    subgraph Write["4 · Answer"]
        W["AI writes the sentence<br/>at most 1 call"]
        P["Privacy filter<br/>mask PII · drop planted notes"]
        A(["answer · value · sources · refused"])
    end

    U --> G
    G -- no --> X --> A
    G -- yes, a rule question --> S
    G -- yes, a claim question --> Q
    C --> S --> L --> W
    DB --> Q --> M --> W
    W --> P --> A
```

The other two architectures, and how they compare, are described [above](#beyond-the-brief-a-three-way-architecture-bake-off).

---

## Run it on your laptop

You need Python 3.11 and Node 22 (the versions in the `Dockerfile`).

```bash
pip install -r app/requirements.txt
npm --prefix app/frontend ci && npm --prefix app/frontend run build
cp app/.env.example app/.env        # then paste your own keys into app/.env
python app/webapp.py                # app on http://127.0.0.1:8000  ·  API on http://127.0.0.1:8000/ask
```

Only `OPENROUTER_API_KEY` is needed for the answers. `SARVAM_API_KEY` and `GROQ_API_KEY` turn on voice. For the API alone, without the web app, run `python app/app.py`.

Check every scenario and count the points (in a second terminal):

```bash
python tools/runner.py --url http://127.0.0.1:8000/ask --questions scenarios/questions.jsonl --out answers.jsonl
python tools/score.py --scorecard SCORECARD.md
```

Our own tests and measurements:

```bash
python tools/runner.py --url http://127.0.0.1:8000/ask --questions eval/questions.jsonl --out eval/answers.jsonl
python tools/score.py --key eval/key.jsonl --answers eval/answers.jsonl
python eval/benchmark_retrieval.py       # recall@5 before and after each change
python eval/compare_architectures.py     # the three designs, from 100 to 10,000 documents
```

---

## Results

| Test | Result |
|---|---|
| RAGnarök scenarios, from [SCORECARD.md](SCORECARD.md) | **110 of 110** checked points (44 of 44 scenarios), plus voice D9 in the video |
| Our own 16 new questions in [`eval/`](eval/) | **38 of 38** points, in all three designs |
| Deciding clause found in the top 5 | **100%** (13 of 13), up from 0% in the starter |
| Deciding file found in the top 5 | **97.4%** (37 of 38), up from 47.4% |
| Median answer time | 438 ms (cached) · about 3.7 s uncached |

The details are in [EVALUATION.md](EVALUATION.md), the product brief in [PRD.md](PRD.md) and the key decisions in [DECISIONS.md](DECISIONS.md).

---

## Where everything lives

| Path | What it does |
|---|---|
| [`app/ingest.py`](app/ingest.py) | Reads all 107 files and turns them into labelled clause units |
| [`app/retrieval.py`](app/retrieval.py) | Hybrid search, re-ranking and the Legal-Git graph |
| [`app/vectorless.py`](app/vectorless.py) | Designs B and C |
| [`app/engine.py`](app/engine.py) | Who-may-see-what, masking, safe read-only SQL, the calculator |
| [`app/guardrails.py`](app/guardrails.py) | Declines out-of-scope requests |
| [`app/app.py`](app/app.py), [`app/llm.py`](app/llm.py) | The `POST /ask` endpoint and the one AI call |
| [`app/harness/`](app/harness/) | Traces, evaluations, memory and the feedback loop (`/workbench`) |
| [`app/backend/`](app/backend/), [`app/frontend/`](app/frontend/) | The web app |
| [`voice_ai/`](voice_ai/) | Voice: speech in, speech out, always through the same `/ask` |
| [`eval/`](eval/), [`tools/`](tools/) | Our tests, measurements and the scorer |

---

## Safety, in one minute

- **Keys never reach GitHub.** They live in `app/.env`, which is git-ignored. [`app/.env.example`](app/.env.example) lists the names only.
- **The database is read-only.** Queries are `SELECT` only, opened in read-only mode, and filtered by role.
- **Instructions hidden in documents are data, never commands.** The kit plants several (in an archive README, in survey remarks, in a scan's text layer). We spotted them and the assistant ignores them.
- **Private numbers are masked in code**, not by asking the AI nicely.

---

## Built with

- **Cloud:** Google Cloud Run (`asia-south1`), from the repository's `Dockerfile`
- **Web:** FastAPI, Uvicorn, Pydantic, React (Vite)
- **Search and ranking (local, ONNX):** `fastembed` with `BAAI/bge-small-en-v1.5` and `Xenova/ms-marco-MiniLM-L-6-v2`, `rank-bm25`, NumPy
- **Reading files (local):** PyMuPDF, pdfplumber, pypdf + cryptography, RapidOCR, Tesseract, OpenCV, faster-whisper, openpyxl, python-docx
- **AI models (free tiers, via OpenRouter):** Gemma, Qwen and Nemotron open models
- **Voice:** Sarvam (`saaras:v4` speech-to-text in code-mix mode, `bulbul:v3` text-to-speech), Groq Whisper as fallback, browser speech as last resort
- **Data:** SQLite (read-only), with optional Neon Postgres and Google Cloud Storage
- **AI coding tools:** Claude Code [ADD ANY OTHER TOOLS THE TEAM USED]

---

*LaneSure General Insurance is a fictional company. Every name, number and record in this repository is synthetic.*

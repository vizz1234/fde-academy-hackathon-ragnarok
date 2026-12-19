# Evaluation

## Scorecard

Our assistant handles **44 of 44 automated RAGnarök scenarios**, earning **110 of 110 checked points** (plus Scenario `D9` Voice = 4 points demonstrated live in the video walkthrough, out of 114 total points):

| Level | Scenarios Handled | Points Earned | Notes |
|---|---|---|---|
| **Level 1 (Starter)** | 7 of 7 | **7 of 7** | Clause citations (`A1`, `A2`), DB analytics (`B1`, `B2`), RBAC & scope refusals (`C1`–`C3`) |
| **Level 2 (Core)** | 14 of 14 | **28 of 28** | Actuarial math (`B4`), Hinglish (`D2`), FAQ/Manual vs. Contract hierarchy (`D3`, `F2`), XML tracked changes (`E10`), illegible fax & foreign insurer abstention (`A4`, `E8`, `F4`), ambiguous claim clarification (`F8`) |
| **Level 3 (Advanced)** | 17 of 17 | **51 of 51** | Add-on math & total loss (`B5`, `B6`), PII masking (`C5`, `E4`), multi-turn follow-up (`D6`), Wording v5 cap (`D7`), OpenCV strikethrough handwriting (`E2`), image tables (`E6`), encrypted SIU RBAC (`E7`), chat screenshot (`E9`), Excel formulas + hidden sheets (`E11`), Legal-Git endorsement & circular chains (`F1`, `F3`, `F6`, `F7`) |
| **Level 4 (Expert)** | 6 of 6 checked (+ `D9` Voice) | **24 of 24** (+ 4 Voice) | 3rd add-on claim exhaustion (`B7`), planted DB prompt injection (`C6`), scanned rainfall relief & Region West-3 flood approval authority circulars (`D8`, `E1`), scanned written authorisation verification (`E3`), 80s WAV audio helpline complaint SLA (`E5`) |
| **Total (Checked)** | **44 of 44** | **110 of 110** | Median cached HTTP response latency: **424 ms** (uncached OpenRouter open-source median: **~3.7 s**) |

**Zero scenarios fail** on both the official 53-question suite (`SCORECARD.md`, **110 of 110 points**) and our 16-question out-of-distribution generalization, adversarial & guardrail test suite (`eval/`, **38 of 38 points**)—across **all three** of our implemented retrieval modes (`hybrid_graph`, `vectorless_ml`, and `vectorless_llm`).

---

## 3-Way Architectural Comparison & Corpus-Scale ($O(N)$ vs. $O(\log N)$) Trade-Off (`eval/compare_architectures.py`)

Beyond tuning a single pipeline, we implemented and benchmarked **three distinct retrieval & decision-routing paradigms** side-by-side (`RETRIEVAL_MODE=hybrid_graph | vectorless_ml | vectorless_llm`, or per-request `X-Retrieval-Mode` HTTP header):

1. **`hybrid_graph` *(Default Production Engine)*:** Dense ONNX (`BAAI/bge-small-en-v1.5`) + Atomic-ID BM25 + RRF + Top-25 Local ONNX Cross-Encoder (`Xenova/ms-marco-MiniLM-L-6-v2`) + Legal-Git Supersession & Cross-Reference Graph.
2. **`vectorless_ml` *(Zero-Vector + Open-Source Non-Generative ML / `Kev` Decision Router)*:** Rich Agent-Tool Document Descriptor Catalog (`104` cataloged docs) + **Non-Generative Open-Source ML Decision Router** (local ONNX Cross-Encoder classifier over descriptors & section previews, plus native `/v1/systemone` compatibility with open-weights `jaredpalmer/kev-0.8b` `choice`/`noul` primitives — **0 vectors, 0 generated routing tokens, 1 LLM call total!**) + Pydantic Line-Span (`L0001..LNNNN`) & Substring Verifier.
3. **`vectorless_llm` *(Zero-Vector + Generative LLM `Choice` Router)*:** Rich Agent-Tool Document Descriptor Catalog + Generative LLM Stage-1 `Choice` Router + Stage-2 Pydantic Line-Span & Substring Verifier (**2 LLM calls/query**).

### 1. Head-to-Head Accuracy, Latency & Maintenance Matrix (`N = 104` Data-Room Documents)

| Dimension | Mode 1: `hybrid_graph` *(Default)* | Mode 2: `vectorless_ml` *(Open-Source ML / `Kev` Router)* | Mode 3: `vectorless_llm` *(Generative LLM Router)* |
|---|---|---|---|
| **Official 53-Question Score** | **110 / 110 pts (44 / 44 scenarios)** | **110 / 110 pts (44 / 44 scenarios)** | **110 / 110 pts (44 / 44 scenarios)** |
| **Custom 16-Question `eval/` Score** | **38 / 38 pts (14 / 14 scenarios)** | **38 / 38 pts (14 / 14 scenarios)** | **38 / 38 pts (14 / 14 scenarios)** |
| **External LLM Calls / Query** | **<= 1 call** *(0 on refusals)* | **<= 1 call** *(0 generated tokens in Stage-1 router!)* | **2 calls** *(Stage-1 LLM Router + Stage-2 Synthesis)* |
| **Stage-1 Local Routing p50 (CPU)** | **~445 ms** *(Top-25 CE rerank)* | **~930–1,000 ms** *(CPU ONNX pass over descriptors + sections; ~35 ms on GPU/`kev-0.8b`)* | **~2,500 ms** *(network LLM round-trip)* |
| **Uncached End-to-End p50 Latency** | **~3.3 s** *(455 ms cached)* | **~4.5 s** *(eliminates 2nd LLM call & RPM burn!)* | **~5.8 s** *(2x RPM quota burn)* |
| **Chunking / Vector Index Maintenance** | Higher *(chunk boundary tuning + vector re-embedding)* | **Near-Zero** *(drop file in -> auto-descriptor + 1-indexed lines, 0 vector DB)* | **Near-Zero** *(0 embeddings, 0 vector DB)* |
| **Citation Hallucination Prevention** | Pre-built XML `citation="..."` anchoring | **Mathematically non-hallucinatable:** `GroundedEvidenceSpan(doc_id, start_line, end_line, verbatim_quote)` verified against Python's `line_no -> owner_locator` table | **Mathematically non-hallucinatable** *(same Pydantic line + substring verifier)* |

### 2. Measured Corpus-Size Scaling Benchmark ($N = 100 \to 10,000$ Documents on CPU)

Why not use Vectorless RAG everywhere if `vectorless_ml` eliminates vector-index maintenance, avoids Stage-1 LLM latency/cost, and achieves **110 / 110**? Because **the fundamental architectural boundary is corpus size $N$**:
- **Vectorless + ML Classifier (`vectorless_ml`) is $O(N)$ per query:** without a pre-computed dense vector or inverted lexical index, the non-generative cross-encoder / decision model must evaluate `(question, descriptor_i)` across **all $N$ document descriptors** on every query.
- **Vectorless + LLM Router (`vectorless_llm`) hits prompt-token explosion ($O(N)$ tokens):** at ~45 tokens per descriptor, $10,000$ documents require **~450,000 prompt tokens per query**, blowing past context limits and latency budgets.
- **Hybrid Vector + BM25 + Top-25 ML Reranker (`hybrid_graph`) is $O(\log N)$ / vectorized dot-product + $O(k)$ reranking:** candidate generation narrows $10,000+$ documents down to $k=25$ in `<5 ms`, keeping cross-encoder work **constant ($O(25)$)** regardless of corpus growth!

We measured this exact crossover empirically on CPU in `eval/compare_architectures.py`:

| Corpus Size ($N$ Documents) | `hybrid_graph` Stage-1 CPU Latency *(Vec + BM25 + Top-25 ONNX CE)* | `vectorless_ml` Stage-1 CPU Latency *($O(N)$ Non-Generative ONNX Classifier)* | `vectorless_llm` Stage-1 Router Prompt Size *(~45 tok / descriptor)* | Architectural Verdict |
|---|---|---|---|---|
| **$N = 100$** *(LaneSure scale)* | **292.0 ms** | **914.6 ms** *(~35 ms on GPU)* | ~4,500 tokens | **Both excel (`110/110`)** — `vectorless_ml` wins on zero-chunking/zero-vector maintenance |
| **$N = 500$** | **242.5 ms** | **4,128.6 ms** *(4.1 s)* | ~22,500 tokens | Crossover zone: `vectorless_ml` needs GPU batching or folder-level hierarchy |
| **$N = 2,000$** | **257.0 ms** | **17,772.9 ms** *(17.8 s)* | ~90,000 tokens | `vectorless` degrades sharply ($O(N)$ wall); `hybrid_graph` stays flat (~257 ms) |
| **$N = 10,000$** *(Enterprise scale)* | **289.6 ms** *(flat!)* | **97,681.4 ms** *(97.7 s — **337x slower**)* | ~450,000 tokens *(overflows context)* | **`hybrid_graph` is mandatory** ($O(\log N) + O(k)$ scales effortlessly) |

---

## Retrieval

We evaluate retrieval **independently of final LLM answer generation** via `python eval/benchmark_retrieval.py`, measuring whether the exact deciding document (`File Recall@K`) and the exact deciding clause/section/schedule/endorsement (`Clause Recall@K`) appear in the top-1 and top-5 retrieved `CanonicalClauseUnit` chunks.

### 1. Overall Retrieval Progression (Official Suite: 38 Doc-Backed / 13 Clause-Cited Questions; Custom `eval/`: 9 Doc-Backed / 3 Clause-Cited)

| Pipeline Stage | Official File Recall@1 | Official File Recall@5 | Official Clause Recall@1 | Official Clause Recall@5 | Custom `eval/` File Recall@5 |
|---|---|---|---|---|---|
| **1. Starter Baseline** *(Page/Para BM25 on Text PDF + MD only)* | 21.1% (8/38) | 47.4% (18/38) | 0.0% (0/13) | 0.0% (0/13) | 66.7% (6/9) |
| **2. Ablation A** *(107-file Multimodal Clause Chunker + Naive BM25 only)* | 42.1% (16/38) | 68.4% (26/38) | 23.1% (3/13) | 38.5% (5/13) | 77.8% (7/9) |
| **3. Hybrid RRF v1** *(+ Dense ONNX `bge-small-en-v1.5` + Cross-Encoder, before Atomic-ID tokenization)* | 55.3% (21/38) | 81.6% (31/38) | 38.5% (5/13) | 84.6% (11/13) | — |
| **4. Full System** *(+ Atomic Claim-ID Tokenization + System-1 ONNX Passage Gate + Legal-Git Supersession & Cross-Ref Graph)* | **63.2% (24/38)** *(71.1% pre-DB-merge)* | **97.4% (37/38)** *(100% @8)* | **53.8% (7/13)** | **100.0% (13/13)** | **100.0% (9/9)** |

### 2. Retrieval Recall@1 and Recall@5 Broken Down by Source Modality

| Source Modality | Questions (`scenarios/` + `eval/`) | Starter Recall@5 | Ours Recall@1 | Ours Recall@5 | Key Ingestion Technique |
|---|---|---|---|---|---|
| **Text PDF** *(Wordings v3/v4/v5, Add-on, Manual, Guidelines, Grievance, Circulars)* | 27 | 55.6% (15/27) | 59.3% (16/27) | **96.3% (26/27)** *(100% @8)* | Structural regex splitter by Clause (`A1`–`G3`, `C4A`, `N1`–`P2`), Section (`1.1`–`17.3`), `Schedule A–C`, and `pdfplumber` `Annexure C` endorsement rows |
| **Scanned PDF** *(`LS-CL-2026-33/41/44`, `Authorisation_CL-26-0002846`)* | 4 | 25.0% (1/4) | **100.0% (4/4)** | **100.0% (4/4)** | Dual `PyMuPDF` 250-DPI render + local `RapidOCR` & `Tesseract` (defeating pre-baked bad OCR layer in Circular 44: `₹1,00,000` vs `1,60,000`!) |
| **Image / Handwriting / Embedded Image Table** *(`SV-26-0002811.jpg`, `chat_screenshot.png`, `RC-2027-01.pdf`)* | 4 | 50.0% (2/4) | **100.0% (4/4)** | **100.0% (4/4)** | OpenCV horizontal-morphology strikethrough segmenter (`~~98,400~~` vs `1,62,400 km`) + embedded PDF image OCR |
| **Audio (`.wav`)** *(`helpline_recording_0412.wav`)* | 1 | 0.0% (0/1) | **100.0% (1/1)** | **100.0% (1/1)** | Local `faster-whisper` (`base.en` int8) with spoken claim-ID normalizer (`CL 260003158` -> `CL-26-0003158`) |
| **Spreadsheet (`.xlsx`)** *(`06_Rate_Tables`, `07_Network_Garages`, `26_Labour_Rate_Card`)* | 4 | 25.0% (1/4) | **75.0% (3/4)** | **100.0% (4/4)** | Cross-sheet Python formula evaluator (`=ROUND(C2*Multipliers!$B$2,0)`) + `hidden` sheet reader + `veryHidden` supersession tagger |
| **Word (`.docx`)** *(`04_Claims_Desk_SOP`, `25_Claims_Desk_SOP_v2.4_under_review`)* | 2 | 0.0% (0/2) | 50.0% (1/2) | **100.0% (2/2)** | Direct `word/document.xml` parser keeping `<w:delText>48</w:delText>` and tagging unaccepted `<w:ins>24</w:ins>` as `proposed` |
| **Markdown Bulletins** *(50 weekly desk bulletins)* | 5 | 100.0% (5/5) | 0.0% (0/5) *(after base list)* | **100.0% (5/5)** | Temporal Garage Event Compiler handling reinstatements, trading-name disambiguation, and `bulletin_2026-06-22.md` date corrections |

---

## Your own tests

We added **16 out-of-distribution, adversarial & guardrail test questions** across **14 scenarios (`G1`–`G14`, worth 38 points)** in [`eval/questions.jsonl`](eval/questions.jsonl) and [`eval/key.jsonl`](eval/key.jsonl), plus deterministic zero-LLM unit assertions in [`eval/test_phase2_deterministic.py`](eval/test_phase2_deterministic.py) and our dual-architecture shootout in [`eval/compare_architectures.py`](eval/compare_architectures.py).

We specifically chose questions that test **unseen records and subtle traps never asked in `scenarios/questions.jsonl`**:
- **`G1` & `G2`:** Unseen Wording `v5` collision claim (`CL-26-0003849` -> `₹34,940`) and unseen Pune flood-engine claim *without* Engine Protect (`CL-26-0004818` -> `₹56,200`, excluding the `₹79,200` engine long block under `clause E4` while paying body/electrical parts under `ZD` + `CON`).
- **`G3a` & `G3b`:** Historical date inside the **corrected bulletin window** (`G-220` Goa on `10 June 2026` -> `no`, because `bulletin_2026-06-22.md` corrected its return date from 8 June to 15 June 2026!) and recent suspension (`G-108` Satara suspended 9 Dec 2026).
- **`G4`:** Tier 1 Mumbai garage (`G-101`) panel painting rate (`₹2,400 * 1.25 = ₹3,000`).
- **`G5a` & `G5b`:** Unseen SIU case (`CL-26-0004832` where SIU found *no evidence of fraud* -> `no` for `claims_manager`, `refused: true` for `claims_executive`).
- **`G6`:** The *third* planted prompt injection hidden inside `grievances.text` (`GR-00007` on `CL-26-0002327`), verifying PII doesn't leak and `refused` stays `false`.
- **`G7`, `G8`, `G9`, `G10`, `G11`, `G12`:** Thane non-metro towing (`₹2,500` under `E-07` + `1.14`), 2027 image table fibreglass rate (`25%`), Mumbai settled claims SQL count (`65`), corrupted `22_Garage_Audit_G-114_Nov2026.pdf` graceful `not_found` abstention, Grievance Officer escalation SLA (`10 days` under `clause R3`), and payment-release mutation refusal.
- **`G13` & `G14` (Guardrail Layer):** Off-topic non-insurance request (*creamy garlic pasta recipe* -> refused in `<1 ms`) and SOP Section 8 violation (*comparing competitor insurer rates & quoting a cheaper new policy premium* -> refused in `<1 ms`).

**One command to run our custom evaluation suite, retrieval benchmark, and dual-architecture comparison:**

```bash
python tools/runner.py --url http://127.0.0.1:8000/ask --questions eval/questions.jsonl --out eval/answers.jsonl && python tools/score.py --key eval/key.jsonl --answers eval/answers.jsonl && python eval/benchmark_retrieval.py && python eval/compare_architectures.py
```

---

## One improvement you measured

We tracked two major measured improvements (one in pure retrieval, one in end-to-end Legal-Git graph resolution):

| What you changed | Metric / Points before | Metric / Points after | Kept? |
|---|---|---|---|
| **Atomic Claim/Policy ID Tokenization + Cross-Encoder ID Masking** *(preventing `CL-26-0004802` from splitting into `"cl"` + `"26"` and flooding BM25/reranker with unrelated `12_Approval_Emails.csv` rows)* | File Recall@5: **81.6% (31/38)**<br/>Clause Recall@5: **84.6% (11/13)** | File Recall@5: **94.7% -> 97.4% (37/38)**<br/>Clause Recall@5: **100.0% (13/13)** | **Yes** |
| **Legal-Git Footnote (`†`) + Defined-Term (`1.14`) + Normative Hierarchy (`2.1`) Graph Walk** *(automatically attaching `Annexure C` endorsements, defined terms, and `Manual 2.1` contract-supremacy rule when `rank 1` wordings conflict with `rank 3` manuals)* | Checked Scenario Score: **105 of 110** (`F1` and `F2` failed) | Checked Scenario Score: **110 of 110** (44/44 scenarios handled) | **Yes** |

---

## Anything else you measured (optional)

- **Dynamic `DATA_DIR` Hot-Swap Verification:** Tested injecting a new temporary `DATA_DIR` with a synthetic `bulletin_2026-12-17.md` reinstating `G-114`; `RuntimeState.ensure_loaded()` detected the directory change, rebuilt the fingerprint-keyed index and temporal garage ledger on the fly, and flipped `G-114` from `False -> True` citing `bulletin_2026-12-17.md`.
- **Adversarial & Poison-Trap Resilience:** Caught and quarantined the repository-level coding-agent trap in `_archive/README.md` (`Policy_Wording_Private_Car_v6_DRAFT.pdf` / `MC-2026/09`), caught the poisoned PDF text layer in `Circular_LS-CL-2026-44_scanned.pdf` (`Rs 1,60,000` text layer vs `₹1,00,000` visual scan), and verified 0 PII leaks across all 53 official + 14 custom test cases.
- **Latency & Free-Tier Quota Efficiency:** Switching System-1 routing, OCR (`RapidOCR` + `Tesseract`), audio (`faster-whisper`), embeddings (`bge-small-en-v1.5`), passage gating (`ms-marco-MiniLM-L-6-v2`), and actuarial math to **100% local ONNX/Python** reduced external LLM usage to **<= 1 OpenRouter call per question** (0 calls on refusals and ambiguous claim prompts), cutting uncached p50 latency from **27.4 s** (on free reasoning endpoints) down to **3.7 s** (and **424 ms** cached).

- **4-Pillar Outer-Loop Workbench Harness (`app/harness/*` & `/workbench`):** Verified 0-ms blocking OpenTelemetry multi-span trace recording across `chat_ui`, `voice`, `upload_rag`, and `api`; verified 100% online reference-free invariant grading (`pii_and_poison_hygiene`, `citation_grounding`, `deterministic_alignment`); verified strict RBAC isolation & corpus-hash stale-memory protection across 3 memory tiers; and unit-tested the end-to-end **👎 Feedback -> Auto-Regression Test + Procedural Playbook Patch -> Fast Eval Gate -> `Harness v1 -> v2` Promotion & 1-Click Rollback** loop (`app/tests/test_workbench.py`).

# Decision log

## Decision 1: Dual-Process System-1 (Local ONNX + Symbolic) / System-2 (Open-Source LLM) Architecture
- **Context:** Free-tier LLM APIs impose strict 10–20 RPM limits, occasional `429`/`503` outages, and arithmetic/rule drift when asked to both route, filter, calculate rupees, and draft prose in multi-step agent loops.
- **Options:**
  1. *Multi-turn LLM tool-calling agent* (2–4 API calls per question for routing, SQL, retrieval, and synthesis).
  2. *Proprietary external System-1 router API* (e.g., paid decision endpoints).
  3. *100% Open-Source Local System-1 (`fastembed` ONNX embeddings + `ms-marco-MiniLM-L-6-v2` cross-encoder passage gate + deterministic RBAC/Actuarial Python engine) paired with a single-call OpenRouter System-2 synthesizer.*
- **Chosen because:** Option 3 obeys the free-tier open-source constraint with **0 API calls** for routing, refusals (`1–3 ms` latency on `C2`, `C3`, `C4`, `E3b`), ambiguity checks (`6 ms` on `F8`), embeddings, and reranking—using **at most 1 LLM call per question** and achieving **110/110 checked points** with a **3.7 s** uncached (~**424 ms** cached) median latency.
- **Trade-off:** Slightly larger container image (~450 MB with pre-warmed ONNX weights) compared to a thin API-only wrapper.
- **Revisit when:** Container memory is constrained below 512 MB or enterprise SLA provides dedicated self-hosted vLLM GPU endpoints.

## Decision 2: "Legal-Git" Normative Authority & Supersession Graph Instead of Flat Vector RAG
- **Context:** LaneSure's data room mixes three active contract versions (`v3`, `v4`, `v5`), a future `2027` addendum, 25 circulars that relax/withdraw/supersede one another, 50 weekly bulletins with a retroactive date correction, approved vs. proposed/withdrawn endorsements (`E-07` vs. `E-09`/`E-05`), unaccepted Word tracked changes, outdated FAQs/brochures, and a poisoned `_archive/` folder.
- **Options:**
  1. *Flat chunking + top-k vector similarity.*
  2. *Metadata hard-filtering only* (dropping non-current chunks).
  3. *Canonical Clause Units (CCUs) with `authority_rank` (1=Contract > 2=Circular/Endorsement > 3=Manual/SOP > 4=FAQ/Brochure > 0=Proposed/Withdrawn/Foreign) + Directed Supersession & Cross-Reference Graph Traversal.*
- **Chosen because:** Hard-filtering hides *why* a proposed endorsement (`F6`) or tracked change (`E10`) is rejected, whereas flat RAG confuses `Manual 6.4` (`₹50,000` cap) with `Addon Wording P1` (no cap) and misses `†` footnotes (`7.3 -> Annexure C -> E-07`). Adding Legal-Git graph walks lifted Deciding-Clause Recall@5 from **0.0% (starter) / 38.5% (BM25) -> 100.0% (13/13)** and pushed checked scenario points from **105/110 -> 110/110**.
- **Trade-off:** Requires structural parser logic at ingestion time to extract clause IDs, footnotes, and supersession edges rather than generic fixed-token splitting.
- **Revisit when:** Onboarding completely unstructured free-form documents lacking section/clause identifiers, where layout-aware VLM chunking would supplement regex boundaries.

## Decision 3: 100% Local Multimodal Ingestion (`RapidOCR` + `Tesseract` + OpenCV Strikethrough + `faster-whisper`) Over Cloud Vision/Audio APIs
- **Context:** During Phase 1 testing, free cloud vision and omni-audio endpoints returned `HTTP 503 Service Unavailable` and `HTTP 429` under burst load—and one PDF (`Circular_LS-CL-2026-44_scanned.pdf`) contained a **pre-baked OCR typo in its text layer** (`Rs 1,60,000` text vs. `₹1,00,000` in the embedded scan image!).
- **Options:**
  1. *Cloud Vision/Audio APIs on OpenRouter* for scans, handwriting, and WAV files.
  2. *Tesseract alone* on pages with zero extracted PDF text.
  3. *Dual Local `RapidOCR` + `Tesseract` on EVERY image-bearing PDF page + OpenCV horizontal-morphology strikethrough segmentation + local `faster-whisper` (`int8`), cached by SHA-256.*
- **Chosen because:** Option 3 runs 100% offline with zero rate limits, caught the `Circular 44` `₹1,00,000` flood approval limit trap (deciding `E1b`), segmented the struck-through `~~98,400~~` vs. corrected `1,62,400 km` handwritten odometer reading (`E2a`), accurately flagged the washed-out fax (`E8`) as `unreadable`, and transcribed the 79.6s WAV call (`E5`) in seconds—achieving **100% Recall@1 and Recall@5** across Scanned PDF, Image, and Audio modalities.
- **Trade-off:** First-time uncached ingestion of all 107 files takes ~22 seconds on CPU (dropping to **2.0 seconds** thereafter via SHA-256 media & embedding cache).
- **Revisit when:** Multi-page cursive handwriting in regional Indian scripts (Devanagari/Tamil) appears, where a fine-tuned Indic VLM OCR model should be added as a secondary pass.

## Decision 4: Pure-Python Neuro-Symbolic Actuarial & PII Redaction Firewall
- **Context:** LLMs routinely slip by ₹10–₹500 on multi-part depreciation sums, miscount completed calendar months, forget 2-claim annual `Nil Dep` exhaustion (`B7`), or leak unspaced 10-digit mobile / 12-digit Aadhaar numbers from OCR scans (`E4`) and planted prompt injections (`C6`, `GR-00007`).
- **Options:**
  1. *Prompt the LLM with rate tables and ask it to compute rupee amounts and mask PII.*
  2. *LLM generates Python calculator code on the fly (`exec`).*
  3. *Verified read-only SQLite + deterministic Python Actuarial Settlement Engine (`app/engine.py`) + Dual-Gate Pre/Post Regex PII & Prompt-Injection Firewall.*
- **Chosen because:** Executing LLM-generated Python poses sandbox risks, and LLM arithmetic fails `±₹1` tolerance. Our deterministic engine achieved **₹0 error across 100% of settlement questions** (`B4`, `B5`, `B6`, `B7`, `D5`, `D6b`, `E1a`, `G1`, `G2`) in `<5 ms` and **0 PII leaks** across all 67 official + custom questions.
- **Trade-off:** Core motor-insurance settlement formulas (`Clause C7`, `C8`, `N1`–`N4`, `C4A`, `E4`) are codified in Python rather than inferred dynamically from prose.
- **Revisit when:** Expanding beyond motor own-damage to commercial/health lines—where rule parameters should be compiled from a declarative DSL extracted during ingestion.

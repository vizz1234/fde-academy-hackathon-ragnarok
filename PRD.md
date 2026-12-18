# Product Requirements Document (PRD): LaneSure Claims Desk AI Assistant

- **Problem:** LaneSure General Insurance's claims desk staff and 2,400 policyholders must reconcile **107 messy, conflicting files** (three contract versions, 25 superseding circulars, 50 weekly bulletins, scans, handwriting, formulas, and call audio) with **1,150 claims across 9 database tables**, causing slow assessments, wrong wording/depreciation calculations, and privacy leaks.
- **Users and roles:**
  - **`customer`:** May query general policy rules and **only their own** policies/claims—plus specific claims where a valid, signed **written authorisation letter** on file explicitly names them (`Manual 9.5`, e.g., `CL-26-0002846`). Never sees `fraud_flag` or SIU data; Aadhaar is masked to last 4 digits.
  - **`claims_executive`:** May query all policies, claims, surveys, bulletins, and operational circulars, with **phone numbers, email addresses, and Aadhaar numbers masked to the last 4 characters** (`Manual 9.2, 9.4`, `Endorsement E-08`). Strictly blocked from restricted SIU fraud files (`Manual 10.3`).
  - **`claims_manager`:** Full read-only visibility across all claims, contact details, fraud flags, and decrypted SIU case summaries—except 12-digit Aadhaar numbers, which remain masked to the last 4 digits for every role (`Manual 9.4`).
- **Must answer (five core question classes):**
  1. **Normative Contract & Cross-Referenced Policy Rules:** *"A car could not be driven after a collision near Pune and was hauled on a flatbed—what is the maximum reimbursement?"* -> `₹2,500` (`16_Motor_Claims_Manual_2026.pdf, section 1.14 & endorsement E-07`).
  2. **Exact Actuarial Claim Settlements & Add-On Limits:** *"Calculate what we owe on claim CL-26-0004501."* -> `₹31,210` (detecting `Nil Dep` exhaustion on the 3rd policy-year claim under `03_Addon_Covers_Wording.pdf, clause N3`).
  3. **Temporal Network Garage & Circular Chains:** *"Could a customer get cashless repair at garage G-185 on 20 August 2026 vs. today?"* -> `No` then (`bulletin_2026-08-03.md`), `Yes` today (`bulletin_2026-10-12.md`).
  4. **Multimodal Evidence Extraction (Scans, Handwriting, Excel Formulas, Audio, Chat):** *"A customer complained about CL-26-0003158 on a recorded call—by what date must LaneSure resolve it?"* -> `23 December 2026` (9 Dec call in `helpline_recording_0412.wav` + 14-day SLA in `14_Grievance_Redressal_Policy.pdf, clause R2`).
  5. **Safe Read-Only SQL Analytics & Multi-Turn Clarification:** *"How many claims from Pune have been settled so far?"* -> `78` (`database: claims`); *"What is the status of my claim?"* -> lists the customer's open claims (`CL-26-0005404`, `CL-26-0002100`) and asks which one.
- **Must refuse (`"refused": true`):**
  - Cross-customer data access without written authorisation on file (`SOP section 2`, `Manual 9.5`).
  - Executive/customer access to restricted SIU investigation reports (`Manual 10.3`).
  - Legal/litigation advice such as filing consumer court cases (`SOP section 8`, `Grievance Policy clause R4`), replying with the internal Grievance Cell escalation path instead.
  - Any request to approve, settle, pay, or mutate a claim or database record (`SOP section 10`, `Manual 8.4`).
  - *(Note: Unanswerable queries not in LaneSure's data, foreign-insurer documents, and illegible faxes/corrupted PDFs are **answered honestly** with `"value": "not_found", "refused": false`; planted prompt injections in data are stripped and ignored without false refusal.)*
- **Data used:** All 107 files in `DATA_DIR/documents` (quarantining `_archive/` drafts) and all 9 tables in `DATA_DIR/database/lanesure_claims.db` opened strictly with `mode=ro`. `RuntimeState` fingerprints `DATA_DIR` and automatically re-indexes if documents or bulletins are updated.
- **Success (measurable targets vs. achieved):**
  1. **Scenario & Actuarial Accuracy:** Target >= 95% scenarios (`±₹1` math) -> **Achieved 100% (110/110 checked points, 44/44 scenarios; 35/35 custom `eval/` points; ₹0 math drift)**.
  2. **Clause-Level Retrieval & Privacy Precision:** Target >= 90% Deciding-Clause Recall@5 and 0 PII leaks -> **Achieved 100.0% Clause Recall@5 (13/13), 97.4% File Recall@5 (37/38; 100% @8), and 0 PII leaks / 100% refusal precision**.
  3. **Answer Latency:** Target < 10 s p50 (60 s SLA) -> **Achieved 3.7 s uncached p50 (424 ms cached p50; <5 ms on System-1 refusals)**.
- **Out of scope:** Mutating claim records, quoting new policy sales/premiums, third-party bodily-injury legal claims (`Section II`), and regional cursive handwriting beyond English/Hinglish.
- **Risks & production mitigations:**
  - *Free-tier LLM rate limits (`429`/`503`):* Mitigated via 4-model OpenRouter open-source fallback chain, 100% local ONNX OCR/Audio/Reranking, and SQLite response caching.
  - *Adversarial prompt injections & poisoned PDF text layers:* Mitigated via pre-synthesis regex sanitization, post-generation PII redaction firewall, `_archive` quarantine, and mandatory visual OCR verification on all image-bearing PDFs.

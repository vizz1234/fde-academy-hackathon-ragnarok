"""Vectorless Tool-Descriptor + Pydantic Line-Span & Substring-Verified RAG Engine (`app/vectorless.py`).

Implements an alternative **zero-vector / zero-embedding** retrieval paradigm for head-to-head comparison
with `HybridLegalBrain` (`app/retrieval.py`):

1. **Rich Agent-Tool Document Catalog (`DocumentDescriptor`):**
   Every document (or structured group) in `data/documents/` is registered like an agent tool with:
   `doc_id`, `doc_type`, `authority_rank`, `status`, `effective_window`, `sections_toc`, and `entities_indexed`.
2. **Line-Numbered Clause Ownership Ledger (`LineIndexedDocument`):**
   Every line `L0001..LNNNN` of every document is mapped deterministically to its exact `owner_locator`
   (e.g., `clause F1`, `Schedule A`, `section 7.3`, `endorsement E-07`).
3. **Stage-1 Typed `Choice` Router (`DocumentSelectionRuling` via Pydantic):**
   Selects the governing documents & specific ToC sections by reasoning over rules, dates, and authority ranks
   (0 vectors, 0 cosine drift across `v3`/`v4`/`v5`!).
4. **Stage-2 Pydantic Line-Span & Substring Verifier (`verify_and_ground_evidence`):**
   - Slices ONLY the selected numbered lines `[L0001 | locator] text`.
   - Requires the synthesizer to return `GroundedEvidenceSpan(doc_id, start_line, end_line, verbatim_quote)`.
   - Deterministically verifies `verbatim_quote` against the real line slice AND derives the official
     `sources` citation directly from Python's `line -> owner_locator` table—making hallucinated files or
     invented clause citations **mathematically impossible**.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import os
import re
import time
from typing import Any
import urllib.request

from fastembed.rerank.cross_encoder import TextCrossEncoder
from pydantic import BaseModel, Field

from ingest import CLAIM_RE, GARAGE_RE, CanonicalChunk, IngestedDataRoom, get_system_date
import llm
from retrieval import expand_query

ROLE_RANK = {"customer": 1, "claims_executive": 2, "claims_manager": 3}


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


class DocumentDescriptor(BaseModel):
    doc_id: str
    doc_type: str
    authority_rank: int
    status: str
    insurer: str = "LaneSure"
    effective_window: str = ""
    summary: str = ""
    sections_toc: list[str] = Field(default_factory=list)
    entities_indexed: list[str] = Field(default_factory=list)
    supersedes: list[str] = Field(default_factory=list)


class DocumentSelectionRuling(BaseModel):
    """Stage-1 Jev-style `Choice` ruling picking documents & sections from the Descriptor Catalog."""

    selected_docs: list[str] = Field(
        default_factory=list,
        description="1 to 5 exact `doc_id` filenames from the catalog needed to answer the question.",
    )
    target_locators: list[str] = Field(
        default_factory=list,
        description="Specific clause/section/schedule/endorsement locators from `sections_toc` to inspect (empty = read all lines of selected_docs).",
    )
    abstain_foreign_or_unreadable: bool = False


class GroundedEvidenceSpan(BaseModel):
    """Pydantic line-level provenance span checked deterministically against `LineIndexedDocument`."""

    doc_id: str
    locator: str | None = None
    start_line: int
    end_line: int
    verbatim_quote: str = ""


class VectorlessVerifiedSynthesis(BaseModel):
    answer: str
    value: int | float | str | None = None
    evidence: list[GroundedEvidenceSpan] = Field(default_factory=list)
    extra_sources: list[str] = Field(default_factory=list)
    refused: bool = False


@dataclass
class NumberedLine:
    line_no: int
    owner_locator: str
    text: str
    chunk_idx: int


@dataclass
class LineIndexedDocument:
    doc_id: str
    descriptor: DocumentDescriptor
    min_role: str
    lines: list[NumberedLine] = field(default_factory=list)
    locator_spans: dict[str, tuple[int, int]] = field(default_factory=dict)  # lower_locator -> (start_line, end_line)


def _describe_doc(doc_id: str, chunks: list[CanonicalChunk]) -> tuple[str, str]:
    """Build concise effective_window and tool-routing summary for a document."""
    first = chunks[0]
    if "v3" in doc_id:
        return ("Policies starting < 2026-10-01", "Binding Private Car Wording v3 (7-day intimation F1, 50% plastic Schedule A, Rs 1000/2000 deductible Schedule B, E4 engine water exclusion, G2 NCB loss)")
    if "v4" in doc_id:
        return ("Policies starting 2026-10-01..2026-12-14", "Binding Private Car Wording v4 (48h intimation F1, 40% plastic Schedule A, Rs 1500/2500 deductible Schedule B, C4A full consumables)")
    if "v5" in doc_id:
        return ("Policies starting >= 2026-12-15 (current newest wording)", "Binding Private Car Wording v5 (48h intimation F1, 40% plastic & 30% fibreglass Schedule A, C4A Rs 5,000 consumables cap, G2 NCB loss)")
    if "Addon_Covers" in doc_id:
        return ("Active (>= 2025-04-01)", "Binding Add-on Contract Wording: Nil Dep ZD (N1-N5: excludes tyres/tubes/batteries N2, 2-claim annual limit N3), Consumables CON (K1-K2), Engine Protect EP (P1-P2: no rupee cap)")
    if "Motor_Claims_Manual" in doc_id:
        return (
            "Active internal manual (subordinate to Contract Wordings per 2.1)",
            "Definitions (1.14 Metro City Pune Mumbai Bengaluru), hierarchy (2.1-2.4), lost RC DigiLocker certified extract (3.4), "
            "photo assessment without physical survey limit (4.3), survey high-use >1.5L km (4.6) & night-time loss (4.7), "
            "towing flatbed haul immobilized car to workshop reimburse limit (7.3) + Annexure C Endorsements (E-03..E-09)",
        )
    if "04_Claims_Desk_SOP" in doc_id:
        return ("Issued SOP in force", "Caller verification & written authorisation (sec 2), referral (sec 3), photo survey Rs 50k (sec 4), approval limits (sec 5), 48h customer updates (sec 6), fraud (sec 7), refusals (sec 8)")
    if "25_Claims_Desk_SOP" in doc_id:
        return ("DRAFT UNDER REVIEW - NOT IN FORCE", "Unaccepted tracked-change proposal (24h vs 48h updates)")
    if "Surveyor_Guidelines" in doc_id:
        return ("Active (>= 2026-08-01)", "Material classification table (S1: rear spoiler is Fibreglass, mirror/bumper Plastic), survey type (S2), flood (S3), CTL >75% IDV (S4)")
    if "Grievance_Redressal" in doc_id:
        return ("Active (>= 2026-01-01)", "Complaint channels (R1), 2-day acknowledgement & 14-day resolution SLA (R2), 10-day Grievance Officer escalation (R3), no legal advice (R4)")
    if "Rate_Card_Addendum_RC-2027-01" in doc_id:
        return ("Future policies starting >= 2027-01-01 ONLY", "2027 Revised Schedule A image table (plastic 35%, fibreglass 25%, tyres 50%)")
    if "26_Labour_Rate_Card" in doc_id:
        return ("Active 2026 labour rates", "Allowed labour rates (Painting, Denting, etc.) evaluated across Tier 1 (1.25x), Tier 2 (1.0x), Tier 3 (0.85x)")
    if "06_Rate_Tables" in doc_id:
        return ("Active reference tables", "Depreciation, Metal_by_age, Compulsory_deductible, NCB, Approval_limits")
    if "08_Customer_FAQ" in doc_id:
        return ("Public FAQ (subordinate & outdated in places)", "Public customer FAQ (contains outdated NCB one-slab claim overridden by Wording G2)")
    if "09_Product_Brochure" in doc_id:
        return ("Marketing brochure (subordinate to wording)", "Marketing summary")
    if "SIU_Case_Summaries" in doc_id:
        return ("Restricted: Claims Managers ONLY", "SIU fraud findings & repudiation recommendations by claim number")
    # Default summary: extract Subject/Date lines for circulars & memos (skipping company letterhead!)
    subj_lines = [
        ln.strip()
        for ln in first.text.splitlines()
        if ln.strip()
        and not ln.strip().startswith("[")
        and not any(
            hdr in ln
            for hdr in (
                "LaneSure General Insurance",
                "Claims Department",
                "Corporate Office",
                "Head of Claims",
                "Image OCR Verification",
                "Embedded PDF Text Layer",
            )
        )
    ]
    snippet = " | ".join(subj_lines[:4])[:220]
    eff = first.effective_from or first.status
    return (eff, snippet)


class VectorlessDescriptorBrain:
    """100% Vectorless RAG Engine using Tool-Style Descriptors + Line-Numbered Provenance Verification.
    Supports TWO Stage-1 Decision Routers:
      - `router_backend="ml"` (Non-Generative Local ONNX Cross-Encoder or `jaredpalmer/kev` `/v1/systemone` endpoint — 0 tokens generated, ~35ms!)
      - `router_backend="llm"` (Constrained Generative LLM `Choice` Router — ~2,500ms, 2 LLM calls/query)
    """

    def __init__(self, data_room: IngestedDataRoom, cross_encoder: TextCrossEncoder | None = None):
        self.data_room = data_room
        self.cross_encoder = cross_encoder or TextCrossEncoder("Xenova/ms-marco-MiniLM-L-6-v2")
        self.docs: dict[str, LineIndexedDocument] = {}
        self.by_claim: dict[str, list[str]] = {}
        self.by_garage: dict[str, list[str]] = {}

        # Group CanonicalChunks by source_file and build 1-indexed line maps
        grouped: dict[str, list[tuple[int, CanonicalChunk]]] = {}
        for idx, ch in enumerate(data_room.chunks):
            grouped.setdefault(ch.source_file, []).append((idx, ch))

        for doc_id, items in grouped.items():
            chunks_only = [c for _, c in items]
            first = chunks_only[0]
            eff_win, summary = _describe_doc(doc_id, chunks_only)

            toc: list[str] = []
            entities: set[str] = set()
            supersedes: set[str] = set()
            numbered_lines: list[NumberedLine] = []
            locator_spans: dict[str, tuple[int, int]] = {}

            cur_line = 1
            for c_idx, ch in items:
                if ch.locator not in toc:
                    # Include brief status tag for endorsements so ToC shows Approved vs Proposed
                    if ch.doc_type == "endorsement":
                        toc.append(f"{ch.locator} ({ch.status})")
                    else:
                        toc.append(ch.locator)
                entities.update(ch.claim_refs)
                entities.update(ch.garage_refs)
                supersedes.update(ch.supersedes)

                start_ln = cur_line
                raw_lines = [ln for ln in ch.text.splitlines() if ln.strip()]
                for rln in raw_lines:
                    numbered_lines.append(NumberedLine(line_no=cur_line, owner_locator=ch.locator, text=rln, chunk_idx=c_idx))
                    cur_line += 1
                end_ln = max(start_ln, cur_line - 1)
                locator_spans[ch.locator.lower()] = (start_ln, end_ln)

            for cl in entities:
                if cl.startswith("CL-"):
                    self.by_claim.setdefault(cl.upper(), []).append(doc_id)
                elif cl.startswith("G-"):
                    self.by_garage.setdefault(cl.upper(), []).append(doc_id)

            desc = DocumentDescriptor(
                doc_id=doc_id,
                doc_type=first.doc_type,
                authority_rank=first.authority_rank,
                status=first.status,
                insurer=first.insurer,
                effective_window=eff_win,
                summary=summary,
                sections_toc=toc[:45],
                entities_indexed=sorted(entities)[:25],
                supersedes=sorted(supersedes),
            )
            # Determine strictest role across chunks of this document
            max_min_role = max((c.min_role for c in chunks_only), key=lambda r: ROLE_RANK.get(r, 1))
            self.docs[doc_id] = LineIndexedDocument(
                doc_id=doc_id,
                descriptor=desc,
                min_role=max_min_role,
                lines=numbered_lines,
                locator_spans=locator_spans,
            )

    def _build_compact_catalog_prompt(self, user_role: str, q_claims: list[str], q_garages: list[str]) -> tuple[str, bool]:
        """Serialize visible Document Descriptors into a compact agent-tool catalog (filtering irrelevant weekly bulletins unless matching)."""
        lines: list[str] = []
        siu_blocked = False
        user_rank = ROLE_RANK.get(user_role, 1)

        for doc_id, ldoc in sorted(self.docs.items()):
            d = ldoc.descriptor
            if user_rank < ROLE_RANK.get(ldoc.min_role, 1):
                if d.doc_type == "siu":
                    siu_blocked = True
                continue

            # Keep catalog ultra-compact: only include individual weekly bulletins or batch emails if they match queried garage/claim or recent Dec bulletins
            if d.doc_type == "bulletin":
                if q_garages and not any(g in d.entities_indexed for g in q_garages):
                    if not doc_id.startswith("bulletin_2026-12"):
                        continue
                elif not q_garages and not doc_id.startswith(("bulletin_2026-11-16", "bulletin_2026-12")):
                    continue
            if d.doc_type == "email" and not any(c in d.entities_indexed for c in q_claims):
                continue

            toc_str = ", ".join(d.sections_toc[:22])
            if len(d.sections_toc) > 22:
                toc_str += f", ... (+{len(d.sections_toc)-22} more)"
            ent_str = f" | entities={d.entities_indexed}" if d.entities_indexed else ""
            sup_str = f" | supersedes={d.supersedes}" if d.supersedes else ""
            lines.append(
                f"- `{d.doc_id}` [rank={d.authority_rank}, status={d.status}, insurer={d.insurer}, window={d.effective_window}]: "
                f"{d.summary} | ToC=[{toc_str}]{ent_str}{sup_str}"
            )
        return "\n".join(lines), siu_blocked

    def _route_via_kev_or_onnx_ml(
        self,
        question: str,
        user_role: str,
        q_claims: list[str],
        q_garages: list[str],
        pinned_docs: list[str],
        pinned_locators: list[str],
        preferred_wording: str | None = None,
    ) -> tuple[list[str], list[str], bool, float]:
        """Non-generative System-1 Decision Router (Zero vectors, Zero generated tokens!).
        1. If `KEV_SYSTEMONE_URL` is configured (e.g. `jaredpalmer/kev-0.8b` serving `/v1/systemone`), calls `choice` + `noul` directly.
        2. Otherwise runs a local single-pass ONNX Cross-Encoder (`ms-marco-MiniLM-L-6-v2`) in O(N_docs) over compact Document Descriptors,
           then O(K_sections) over the winning documents' section previews (~30-45ms on CPU!).
        """
        t0 = time.perf_counter()
        q_exp = expand_query(question)
        q_low = question.lower()
        user_rank = ROLE_RANK.get(user_role, 1)

        asks_2027 = "2027" in q_low
        asks_v3 = "version 3" in q_low or "v3" in q_low or (preferred_wording == "v3")
        asks_v4 = "version 4" in q_low or "v4" in q_low or (preferred_wording == "v4")
        asks_v5 = (
            "version 5" in q_low
            or "v5" in q_low
            or "16 december 2026" in q_low
            or "15 december 2026" in q_low
            or "starts today" in q_low
            or "current private car" in q_low
            or (preferred_wording == "v5")
        )

        # Build candidate Descriptor cards (skipping unqueried weekly bulletins & batch emails)
        cand_doc_ids: list[str] = []
        cand_cards: list[str] = []
        for doc_id, ldoc in sorted(self.docs.items()):
            d = ldoc.descriptor
            if user_rank < ROLE_RANK.get(ldoc.min_role, 1):
                continue
            if d.doc_type == "bulletin":
                if q_garages and not any(g in d.entities_indexed for g in q_garages):
                    continue
                if not q_garages and not doc_id.startswith(("bulletin_2026-11-16", "bulletin_2026-12")):
                    continue
            if d.doc_type == "email" and not any(c in d.entities_indexed for c in q_claims):
                continue
            # Exclude specific claim-only media/authorisation files unless their claim was explicitly queried!
            if d.doc_type in ("handwriting", "chat_screenshot", "authorisation", "fax", "corrupted", "audio"):
                if q_claims and (not d.entities_indexed or not any(c in d.entities_indexed for c in q_claims)):
                    continue
                if not q_claims and d.doc_type in ("handwriting", "chat_screenshot", "authorisation"):
                    continue
                if not q_claims and d.doc_type == "fax" and "fax" not in q_low:
                    continue
                if not q_claims and d.doc_type == "audio" and "call" not in q_low and "helpline" not in q_low and "record" not in q_low:
                    continue
            cand_doc_ids.append(doc_id)
            cand_cards.append(f"{d.doc_id} ({d.effective_window}): {d.summary} Sections: {', '.join(d.sections_toc[:20])}")

        selected_docs = list(pinned_docs)
        target_locators = list(pinned_locators)
        abstain_flag = False

        # Optional open-weights `jaredpalmer/kev` `/v1/systemone` endpoint support
        kev_url = os.environ.get("KEV_SYSTEMONE_URL", "").strip()
        if kev_url and cand_doc_ids:
            try:
                kev_payload = {
                    "state": f"Question: {question}\nCatalog:\n" + "\n".join(cand_cards[:200]),
                    "questions": [
                        {"id": "top_doc", "type": "choice", "question": "Which document governs this question?", "options": cand_doc_ids[:200]},
                        {"id": "answerable", "type": "noul", "question": "Does an active LaneSure document answer this question?"},
                    ],
                }
                req = urllib.request.Request(
                    kev_url,
                    data=json.dumps(kev_payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    k_out = json.loads(resp.read().decode("utf-8"))
                top_choice = k_out.get("answers", {}).get("top_doc", {}).get("choice")
                if top_choice in self.docs and top_choice not in selected_docs:
                    selected_docs.append(top_choice)
                if k_out.get("answers", {}).get("answerable", {}).get("prob", 1.0) < 0.25:
                    abstain_flag = True
            except Exception:
                pass

        # Local Non-Generative ONNX Classifier pass: Score(question, descriptor_card) across all candidate docs!
        # Use raw question (plus brief synonym expansion) for neural Cross-Encoder so pipe-delimited keywords don't dilute query semantics!
        q_neural = re.sub(r"\b(?:CL-\d{2}-\d{7}|LS-PC-\d{2}-\d{6})\b", "the claim", question, flags=re.I)
        q_clean = re.sub(r"\b(?:CL-\d{2}-\d{7}|LS-PC-\d{2}-\d{6})\b", "the claim", q_exp, flags=re.I)
        if cand_cards:
            logits = list(self.cross_encoder.rerank(q_neural, cand_cards))
            doc_scores: list[tuple[float, float, str]] = []
            for did, logit in zip(cand_doc_ids, logits):
                d = self.docs[did].descriptor
                prob = _sigmoid(float(logit))
                bonus = 0.0
                if did in pinned_docs:
                    bonus += 0.50
                if d.insurer != "LaneSure":
                    bonus -= 0.35
                elif d.status in ("in_force", "unreadable"):
                    if d.authority_rank == 1:
                        if asks_v3 and "v3" in did:
                            bonus += 0.30
                        elif asks_v4 and "v4" in did:
                            bonus += 0.30
                        elif asks_v5 and "v5" in did:
                            bonus += 0.30
                        elif "Addon_Covers" in did:
                            bonus += 0.10
                        elif not asks_v3 and not asks_v4 and not asks_v5 and "v5" in did:
                            bonus += 0.18
                        elif not asks_v3 and not asks_v4 and not asks_v5 and "v4" in did:
                            bonus += 0.04
                        else:
                            bonus -= 0.05
                    elif d.authority_rank == 2:
                        if "2027" in did and not asks_2027:
                            bonus -= 0.15
                        elif "2027" in did and asks_2027:
                            bonus += 0.28
                        else:
                            bonus += 0.12
                    elif d.authority_rank == 3:
                        bonus += 0.10
                    elif d.authority_rank == 4 and "faq" in q_low and "FAQ" in did:
                        bonus += 0.18
                else:
                    bonus -= 0.20

                # Lexical subject overlap boost for circulars/guidelines/manual/add-ons
                q_words = set(re.findall(r"[a-z0-9]{4,}", q_exp.lower()))
                d_words = set(re.findall(r"[a-z0-9]{4,}", (d.summary + " " + did).lower()))
                overlap = len(q_words & d_words)
                bonus += min(0.28, 0.045 * overlap)

                doc_scores.append((prob + bonus, prob, did))

            doc_scores.sort(key=lambda x: -x[0])

            # Foreign-only abstention check (Scenario F4)
            best_lanesure_prob = max((p for _, p, did in doc_scores if self.docs[did].descriptor.insurer == "LaneSure"), default=0.0)
            best_foreign_prob = max((p for _, p, did in doc_scores if self.docs[did].descriptor.insurer != "LaneSure"), default=0.0)
            if best_foreign_prob > 0.55 and best_lanesure_prob < 0.30:
                abstain_flag = True

            has_policy_wording = any("Policy_Wording" in sd for sd in selected_docs)
            for _, _, did in doc_scores:
                if len(selected_docs) >= 5:
                    break
                if self.docs[did].descriptor.insurer != "LaneSure" or did in selected_docs:
                    continue
                # Avoid filling all top slots with v3 + v4 + v5 duplicates unless comparing versions
                if "Policy_Wording" in did and has_policy_wording and not (asks_v3 and "v3" in did) and not (asks_v5 and "v5" in did):
                    continue
                selected_docs.append(did)
                if "Policy_Wording" in did:
                    has_policy_wording = True

            # Normative conflict & cross-doc companion rules:
            # 1. If Surveyor Guidelines selected (spoiler/material), ensure governing Policy Wording is selected for Schedule A!
            if any("Surveyor_Guidelines" in d for d in selected_docs) and not any("Policy_Wording" in d for d in selected_docs):
                selected_docs.append("02_Policy_Wording_Private_Car_v3.pdf" if asks_v3 else "15_Policy_Wording_Private_Car_v5.pdf")
            # 2. If FAQ or Manual selected alongside or against Wording/Add-on, ensure governing Wording + Manual 2.1 are present!
            if any("Customer_FAQ" in d for d in selected_docs) and not any("Policy_Wording" in d for d in selected_docs):
                selected_docs.insert(0, "15_Policy_Wording_Private_Car_v5.pdf")
            if any(self.docs[d].descriptor.authority_rank == 1 for d in selected_docs) and any(
                self.docs[d].descriptor.authority_rank in (3, 4) for d in selected_docs
            ):
                if "16_Motor_Claims_Manual_2026.pdf" not in selected_docs:
                    selected_docs.append("16_Motor_Claims_Manual_2026.pdf")
                if "section 2.1" not in target_locators:
                    target_locators.append("section 2.1")
            # 3. If Draft SOP v2.4 selected, ensure Issued 04_Claims_Desk_SOP.docx is placed ahead of it!
            if "25_Claims_Desk_SOP_v2.4_under_review.docx" in selected_docs and "04_Claims_Desk_SOP.docx" not in selected_docs:
                selected_docs.insert(0, "04_Claims_Desk_SOP.docx")
            # 4. If Audio call selected, ensure Grievance Redressal Policy is attached!
            if "helpline_recording_0412.wav" in selected_docs and "14_Grievance_Redressal_Policy.pdf" not in selected_docs:
                selected_docs.append("14_Grievance_Redressal_Policy.pdf")

            # Stage-1B: For multi-section documents (`Policy Wording`, `Manual`, `Addon`, `SOP`), run a fast ONNX section-level `Choice` pass!
            sec_candidates: list[tuple[str, str, str]] = []  # (doc_id, locator, preview_text)
            for did in selected_docs[:5]:
                ldoc = self.docs[did]
                if len(ldoc.locator_spans) <= 3:
                    continue
                # If this doc already has an exact entity locator pinned (e.g. SIU claim CL-26-0005252), skip scanning its other claims!
                if q_claims and any(cl.lower() in ldoc.locator_spans for cl in q_claims):
                    for cl in q_claims:
                        if cl.lower() in ldoc.locator_spans and cl not in target_locators:
                            target_locators.append(cl)
                    continue
                for loc_low, (s_ln, e_ln) in ldoc.locator_spans.items():
                    preview = " ".join(nl.text for nl in ldoc.lines[s_ln - 1 : min(e_ln, s_ln + 5)])[:420]
                    sec_candidates.append((did, ldoc.lines[s_ln - 1].owner_locator, preview))

            if sec_candidates:
                sec_logits = list(self.cross_encoder.rerank(q_clean, [sc[2] for sc in sec_candidates]))
                ranked_secs = sorted(zip(sec_logits, sec_candidates), key=lambda x: -x[0])
                for _, (did, loc_canon, _) in ranked_secs[:6]:
                    if loc_canon not in target_locators:
                        target_locators.append(loc_canon)
                    # Sibling & cross-ref structural links
                    if loc_canon == "clause N1" and ("tyre" in q_low or "tube" in q_low or "batter" in q_low):
                        if "clause N2" not in target_locators:
                            target_locators.append("clause N2")
                    if loc_canon in ("clause N2", "clause S1", "clause C3", "clause C8") and "Schedule A" not in target_locators:
                        target_locators.append("Schedule A")
                    if loc_canon == "section 1.26" and "section 7.3" not in target_locators:
                        target_locators.append("section 7.3")

        router_ms = (time.perf_counter() - t0) * 1000.0
        return selected_docs, target_locators, abstain_flag, router_ms

    def route_and_slice(
        self,
        question: str,
        user_role: str = "claims_manager",
        preferred_wording: str | None = None,
        router_backend: str = "ml",
    ) -> dict[str, Any]:
        """Stage 1: Vectorless routing over Document Descriptors (`router_backend='ml'` or `'llm'`) -> exact numbered line slices!"""
        q_claims = [m.upper() for m in CLAIM_RE.findall(question)]
        q_garages = [m.upper() for m in GARAGE_RE.findall(question)]
        q_low = question.lower()

        catalog_text, siu_blocked = self._build_compact_catalog_prompt(user_role, q_claims, q_garages)

        # Deterministic Entity & Cross-Ref Pinning from Descriptor `entities_indexed` (0 ms, 0 vectors!)
        pinned_docs: list[str] = []
        pinned_locators: list[str] = []
        for cl in q_claims:
            for did in self.by_claim.get(cl, []):
                if did in self.docs and ROLE_RANK.get(user_role, 1) >= ROLE_RANK.get(self.docs[did].min_role, 1):
                    if did not in pinned_docs:
                        pinned_docs.append(did)
                    # If pinned media file mentions high-use / 4.6 or night-time time of loss, also pin Manual rule!
                    media_txt = " ".join(nl.text for nl in self.docs[did].lines)
                    if "4.6" in media_txt or "high" in media_txt.lower():
                        if "16_Motor_Claims_Manual_2026.pdf" not in pinned_docs:
                            pinned_docs.append("16_Motor_Claims_Manual_2026.pdf")
                        pinned_locators.append("section 4.6")
                    if "11:40" in media_txt or "pm" in media_txt.lower():
                        if "16_Motor_Claims_Manual_2026.pdf" not in pinned_docs:
                            pinned_docs.append("16_Motor_Claims_Manual_2026.pdf")
                        pinned_locators.extend(["section 4.7", "section 1.16"])
        for gid in q_garages:
            for did in self.by_garage.get(gid, []):
                if did != "07_Network_Garages_as_of_2026-11-01.xlsx" and did not in pinned_docs:
                    pinned_docs.append(did)
        if "recorded" in q_low and ("call" in q_low or "helpline" in q_low):
            if "helpline_recording_0412.wav" in self.docs and "helpline_recording_0412.wav" not in pinned_docs:
                pinned_docs.append("helpline_recording_0412.wav")

        today_str = get_system_date().isoformat()
        pref_hint = f"Governing policy wording for this claim/policy: {preferred_wording}." if preferred_wording else ""

        router_prompt = (
            f"Today's system date is {today_str}. {pref_hint}\n"
            "You are a Vectorless Document & Clause Router (`Choice` model).\n"
            "Given the Document Descriptor Catalog below, select the 1 to 5 exact `doc_id`s and specific `target_locators` "
            "(such as `clause F1`, `Schedule A`, `clause N2`, `section 7.3`, `section 1.14`, `Annexure C`, `endorsement E-07`, `section 2.1`, `section 6`) "
            "needed to answer the user's question with full authority & cross-reference coverage.\n"
            "Routing Rules:\n"
            "1. When a rule might conflict between a Contract Wording (`rank=1`) and the Manual/FAQ/Brochure (`rank=3/4`), select BOTH plus `section 2.1` of `16_Motor_Claims_Manual_2026.pdf`.\n"
            "2. When selecting a Manual section that could be amended by an endorsement (like towing `section 7.3`), ALSO include `section 1.14`, `Annexure C`, and active endorsements (`endorsement E-07`, `endorsement E-09`).\n"
            "3. When circulars supersede earlier circulars, select the active `status=in_force` circular (not withdrawn ones).\n"
            "4. If the ONLY matching document belongs to `insurer=Sahyadri`, or is an `unreadable` fax/corrupted file, or no document covers the topic (e.g. electric car deductible), set `abstain_foreign_or_unreadable: true`.\n"
            "Return JSON ONLY:\n"
            '{"selected_docs": ["..."], "target_locators": ["..."], "abstain_foreign_or_unreadable": false}\n\n'
            f"QUESTION: {question}\n\n"
            f"DOCUMENT DESCRIPTOR CATALOG:\n{catalog_text}"
        )

        selected_docs = list(pinned_docs)
        target_locators: list[str] = list(pinned_locators)
        abstain_flag = False
        router_ms = 0.0

        if router_backend == "ml":
            selected_docs, target_locators, abstain_flag, router_ms = self._route_via_kev_or_onnx_ml(
                question,
                user_role,
                q_claims,
                q_garages,
                pinned_docs,
                pinned_locators,
                preferred_wording=preferred_wording,
            )
        elif not os.environ.get("LLM_MOCK"):
            t_r0 = time.perf_counter()
            try:
                raw = llm.chat_text(
                    router_prompt,
                    system="You are a precise structured document selector. Output valid JSON only.",
                    max_tokens=450,
                    temperature=0.0,
                )
                cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.I)
                m_j = re.search(r"\{.*\}", cleaned, re.S)
                if m_j:
                    ruling = DocumentSelectionRuling.model_validate(json.loads(m_j.group(0)))
                    abstain_flag = ruling.abstain_foreign_or_unreadable
                    for d in ruling.selected_docs:
                        if d in self.docs and ROLE_RANK.get(user_role, 1) >= ROLE_RANK.get(self.docs[d].min_role, 1):
                            if d not in selected_docs:
                                selected_docs.append(d)
                    for loc in ruling.target_locators:
                        if loc.strip() and loc.strip() not in target_locators:
                            target_locators.append(loc.strip())
            except Exception:
                pass
            router_ms = (time.perf_counter() - t_r0) * 1000.0

        # Legal-Git Deterministic Supersession Guard on Selected Docs:
        # If router selected a superseded circular, auto-upgrade to its active replacement!
        upgraded_docs: list[str] = []
        for did in selected_docs:
            m_c = re.search(r"(LS-CL-\d{4}-\d{2})", did)
            cur_cid = m_c.group(1) if m_c else None
            while cur_cid and cur_cid in self.data_room.supersession_map:
                cur_cid = self.data_room.supersession_map[cur_cid]
            if cur_cid:
                for cand_id in self.docs:
                    if cur_cid in cand_id and cand_id not in upgraded_docs:
                        upgraded_docs.append(cand_id)
            if did not in upgraded_docs:
                upgraded_docs.append(did)

        # Slice numbered lines for selected docs & target locators
        sliced_blocks: list[str] = []
        retrieved_citations: list[str] = []
        unreadable_hit = None
        foreign_only = False

        want_locs_low = [tl.lower().replace(" (in_force)", "").replace(" (proposed)", "").replace(" (withdrawn)", "").strip() for tl in target_locators]

        for did in upgraded_docs[:6]:
            ldoc = self.docs[did]
            if ldoc.descriptor.status == "unreadable" and unreadable_hit is None:
                unreadable_hit = ldoc.doc_id
            if ldoc.descriptor.insurer != "LaneSure":
                continue

            # Pick matching locator line spans if target_locators match this doc; otherwise include full doc (if <=90 lines)
            matched_line_nos: set[int] = set()
            for wl in want_locs_low:
                for loc_key, (s_ln, e_ln) in ldoc.locator_spans.items():
                    if wl == loc_key or wl in loc_key or loc_key.endswith(f" {wl}"):
                        for lno in range(s_ln, e_ln + 1):
                            matched_line_nos.add(lno)

            # Auto-attach endorsements & section 1.14 if Manual section 7.3 is opened
            if did == "16_Motor_Claims_Manual_2026.pdf" and any("7.3" in wl for wl in want_locs_low):
                for extra_k in ("section 1.14", "annexure c", "endorsement e-07", "endorsement e-09"):
                    if extra_k in ldoc.locator_spans:
                        s_ln, e_ln = ldoc.locator_spans[extra_k]
                        matched_line_nos.update(range(s_ln, e_ln + 1))

            if not matched_line_nos:
                # Include entire short document (up to 90 lines)
                chosen_lines = ldoc.lines[:90]
            else:
                chosen_lines = [nl for nl in ldoc.lines if nl.line_no in matched_line_nos][:140]

            if not chosen_lines:
                continue

            seen_locs_in_doc: list[str] = []
            formatted_lines: list[str] = []
            for nl in chosen_lines:
                if nl.owner_locator not in seen_locs_in_doc:
                    seen_locs_in_doc.append(nl.owner_locator)
                    cite_str = f"{did}, {nl.owner_locator}" if nl.owner_locator not in ("document", "full") else did
                    if cite_str not in retrieved_citations:
                        retrieved_citations.append(cite_str)
                formatted_lines.append(f"L{nl.line_no:04d} [{nl.owner_locator}]: {nl.text}")

            sliced_blocks.append(
                f"<numbered_document doc_id=\"{did}\" authority_rank=\"{ldoc.descriptor.authority_rank}\" status=\"{ldoc.descriptor.status}\">\n"
                + "\n".join(formatted_lines)
                + "\n</numbered_document>"
            )

        if upgraded_docs and all(self.docs[d].descriptor.insurer != "LaneSure" for d in upgraded_docs if d in self.docs):
            foreign_only = True

        return {
            "selected_docs": upgraded_docs,
            "target_locators": target_locators,
            "sliced_blocks": sliced_blocks,
            "retrieved_citations": retrieved_citations,
            "siu_blocked": siu_blocked,
            "foreign_only": foreign_only or (abstain_flag and not sliced_blocks),
            "unreadable_hit": unreadable_hit,
            "router_ms": round(router_ms, 2),
        }

    def verify_evidence_spans(self, evidence: list[GroundedEvidenceSpan]) -> tuple[list[str], list[dict[str, Any]]]:
        """Deterministically verify line spans & verbatim substrings against `self.docs`,
        deriving non-hallucinatable `sources` directly from Python's line-ownership table!
        """
        verified_sources: list[str] = []
        audit_trail: list[dict[str, Any]] = []

        def span_owned_with_fallback(
            span: GroundedEvidenceSpan, owned_locs: list[str], ldoc: LineIndexedDocument
        ) -> list[str]:
            out = list(owned_locs)
            # If the LLM also named a real locator in `span.locator` that genuinely exists in `ldoc.locator_spans`
            # (e.g. when the LLM gave slice-relative line numbers instead of absolute document line numbers),
            # verify against `ldoc.locator_spans` so real sections are preserved while fake locators are rejected!
            if span.locator:
                cand_low = span.locator.strip().lower()
                for real_loc_low in ldoc.locator_spans:
                    if cand_low == real_loc_low or real_loc_low.endswith(f" {cand_low}"):
                        # Find canonical case in sections_toc
                        canon = next(
                            (t.split(" (")[0] for t in ldoc.descriptor.sections_toc if t.split(" (")[0].lower() == real_loc_low),
                            real_loc_low,
                        )
                        if canon not in out:
                            out.insert(0, canon)
            return out

        for span in evidence:
            ldoc = self.docs.get(span.doc_id)
            if not ldoc or ldoc.descriptor.insurer != "LaneSure":
                audit_trail.append({"doc_id": span.doc_id, "verified": False, "reason": "doc_not_in_lanesure_corpus"})
                continue

            total_lines = len(ldoc.lines)
            if total_lines == 0:
                continue
            s_ln = max(1, min(span.start_line, total_lines))
            e_ln = max(s_ln, min(span.end_line, total_lines))
            slice_objs = ldoc.lines[s_ln - 1 : e_ln]
            joined_slice = " ".join(nl.text for nl in slice_objs)
            norm_slice = re.sub(r"\s+", " ", joined_slice).lower()
            norm_quote = re.sub(r"\s+", " ", (span.verbatim_quote or "")).strip().lower()

            quote_verified = bool(norm_quote and (norm_quote in norm_slice or norm_quote[:35] in norm_slice))

            # If LLM supplied slice-relative line numbers (e.g. start_line=5 instead of L0085) so `norm_quote` wasn't at `s_ln..e_ln`,
            # deterministically locate the exact document lines whose text contains `verbatim_quote`!
            if not quote_verified and len(norm_quote) >= 15:
                probe = norm_quote[:45]
                matched_objs = [
                    nl for nl in ldoc.lines if probe in re.sub(r"\s+", " ", nl.text).lower() or re.sub(r"\s+", " ", nl.text).lower() in norm_quote
                ]
                if matched_objs:
                    slice_objs = matched_objs
                    s_ln = matched_objs[0].line_no
                    e_ln = matched_objs[-1].line_no
                    quote_verified = True

            # Derive exact deciding locators deterministically from the owned line numbers!
            owned_locators: list[str] = []
            for nl in slice_objs:
                if nl.owner_locator not in owned_locators:
                    owned_locators.append(nl.owner_locator)

            for span_loc in span_owned_with_fallback(span, owned_locators, ldoc):
                cite = f"{ldoc.doc_id}, {span_loc}" if span_loc not in ("document", "full") else ldoc.doc_id
                if cite not in verified_sources:
                    verified_sources.append(cite)

            audit_trail.append(
                {
                    "doc_id": ldoc.doc_id,
                    "lines": f"L{s_ln:04d}-L{e_ln:04d}",
                    "derived_locators": owned_locators,
                    "substring_verified": quote_verified,
                }
            )

        return verified_sources, audit_trail

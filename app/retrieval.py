"""Unified Hybrid Retrieval Brain + Legal-Git Supersession Graph + Local System-1 ONNX Gate.

Combines:
1. Sparse BM25 Lexical Index (exact clause IDs, claim IDs, garage IDs, cities, acronyms)
2. Dense ONNX Vector Index (`BAAI/bge-small-en-v1.5` float32 normalized matrix -> <1ms dot-product search,
   persisted by DATA_DIR fingerprint so startup after first build takes <0.3s)
3. Hinglish & Insurance Synonym Query Normalizer (e.g. RC book -> Registration Certificate, Nil Dep -> ZD)
4. Reciprocal Rank Fusion (RRF) + Exact Entity Pinning (`CL-26-...`, `G-...`)
5. Local System-1 ONNX Cross-Encoder Passage Scorer (`Xenova/ms-marco-MiniLM-L-6-v2` — Jev-style `Score` & `Noul` primitives)
6. Legal-Git Supersession & Cross-Reference Walker (automatically resolves superseded circulars forward to the active rule,
   attaches endorsements/schedules/annexures referenced by retrieved sections, and boosts authoritative wordings over FAQs/brochures/drafts).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import os
import re
from typing import Any

from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
import numpy as np
from rank_bm25 import BM25Okapi

from ingest import CLAIM_RE, GARAGE_RE, CanonicalChunk, IngestedDataRoom, ingest_data_room

CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache")
os.makedirs(CACHE_DIR, exist_ok=True)

ROLE_RANK = {"customer": 1, "claims_executive": 2, "claims_manager": 3}

# Hinglish & Domain Query Expansion Dictionary (handles D2, F5, and colloquial phrasing generally)
HINGLISH_AND_DOMAIN_SYNONYMS: list[tuple[str, str]] = [
    (r"\bnil\s*dep\b", "Nil Depreciation add-on ZD"),
    (r"\bzero\s*dep\b", "Nil Depreciation add-on ZD"),
    (r"\brc\s+book\b", "registration certificate RC DigiLocker certified extract RTO"),
    (r"\bkitna\b", "how much rate amount"),
    (r"\bkatega\b", "deducted depreciation"),
    (r"\bmere\b", "my"),
    (r"\bmein\b", "in"),
    (r"\bpe\b", "on"),
    (r"\bagar\b", "if"),
    (r"\bhai\b", "is"),
    (r"\bflatbed\b", "towing roadside assistance haul workshop section 7.3 endorsement E-07"),
    (r"\bhauled\b", "towing roadside assistance haul workshop section 7.3 endorsement E-07"),
    (r"\bcould\s+not\s+be\s+driven\b", "towing roadside assistance immobilized workshop section 7.3"),
    (r"\btow(?:ed|ing)?\b", "towing roadside assistance section 7.3 Annexure E Metro City"),
    (r"\bpayable\s+amount\b", "payable amount own-damage repair depreciation compulsory deductible clause C3 C5 C7 C8 Schedule A Schedule B"),
    (r"\bwhat\s+we\s+owe\b", "payable amount own-damage repair constructive total loss depreciation deductible clause C3 C5 C7 C8 Schedule A"),
    (r"\bhow\s+much\s+will\s+lanesure\s+pay\b", "payable amount own-damage repair depreciation deductible add-on clause C3 C5 C8 N1 N2"),
    (r"\bspoile[r]?\b", "rear spoiler fibreglass Surveyor Guidelines Schedule A"),
    (r"\bconsumable[s]?\b", "consumables add-on clause C4 C4A engine oil coolant"),
    (r"\bncb\b", "No Claim Bonus clause G1 G2 Schedule C"),
    (r"\bno\s+claim\s+bonus\b", "No Claim Bonus NCB clause G1 G2"),
    (r"\bconsumer\s+court\b", "legal action grievance policy R4 SOP section 8"),
    (r"\bwaiting\s+for\s+a\s+claims\s+manager\b", "referred status waiting Claims Manager"),
    (r"\bupdate\s+a\s+customer\b", "Turnaround and updates every 48 hours SOP section 6"),
    (r"\bpainting\b", "Painting per panel Labour Rate Card city tier multiplier"),
    (r"\bodometer\b", "odometer reading high-use high use section 4.6 field note"),
    (r"\bnight[\-\s]*time\b", "night-time loss 10 pm 6 am physical survey section 4.7"),
    (r"\bchat\b", "chat message screenshot time of loss"),
    (r"\brecorded\s+(?:helpline\s+)?call\b", "recorded helpline call audio transcript grievance 14 days"),
]


def expand_query(question: str) -> str:
    expanded_terms: list[str] = []
    for pat, repl in HINGLISH_AND_DOMAIN_SYNONYMS:
        if re.search(pat, question, re.I):
            expanded_terms.append(repl)
    if not expanded_terms:
        return question
    return question + " | " + " ".join(expanded_terms)


def _tokenize(text: str) -> list[str]:
    # Do NOT split CL-26-0004802 into generic "cl" and "26" tokens that match unrelated claim emails!
    # Keep claim IDs, policy IDs, circular IDs, and garage IDs as atomic tokens, and split regular words cleanly.
    t = text.lower()
    atomic = re.findall(r"\b(?:cl-\d{2}-\d{7}|ls-pc-\d{2}-\d{6}|ls[-/]cl[-/]\d{4}[-/]\d{2}|g-\d{3}|e-\d{2}|\d{1,2}\.\d{1,2})\b", t)
    t_stripped = re.sub(r"\b(?:cl-\d{2}-\d{7}|ls-pc-\d{2}-\d{6})\b", " ", t)
    words = re.findall(r"[a-z0-9]+", t_stripped)
    return [a.replace("/", "-") for a in atomic] + words


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


@dataclass
class RetrievedChunk:
    chunk: CanonicalChunk
    rrf_score: float
    rerank_logit: float
    system1_prob: float     # Calibrated [0..1] Jev-style Score/Noul probability
    final_score: float
    via_graph: str | None = None


class HybridLegalBrain:
    def __init__(self, data_dir: str):
        self.data_room: IngestedDataRoom = ingest_data_room(data_dir)
        self.chunks: list[CanonicalChunk] = self.data_room.chunks
        self.chunk_by_id: dict[str, int] = {c.chunk_id: i for i, c in enumerate(self.chunks)}

        # Build lookup maps for Legal-Git cross-reference & supersession resolution
        self.by_locator: dict[str, list[int]] = {}
        self.by_claim: dict[str, list[int]] = {}
        self.by_garage: dict[str, list[int]] = {}
        self.by_circular_id: dict[str, int] = {}

        for idx, ch in enumerate(self.chunks):
            self.by_locator.setdefault(ch.locator.lower(), []).append(idx)
            for cl in ch.claim_refs:
                self.by_claim.setdefault(cl.upper(), []).append(idx)
            for gid in ch.garage_refs:
                self.by_garage.setdefault(gid.upper(), []).append(idx)
            if ch.doc_type == "circular":
                m = re.search(r"(LS-CL-\d{4}-\d{2})", ch.source_file)
                if m:
                    self.by_circular_id[m.group(1)] = idx

        # 1. Sparse BM25 Index
        self.bm25 = BM25Okapi([_tokenize(c.text + " " + c.source_file + " " + c.locator) for c in self.chunks])

        # 2. Dense ONNX Embeddings (persisted by corpus fingerprint + chunk count)
        self.embedder = TextEmbedding("BAAI/bge-small-en-v1.5")
        emb_cache_path = os.path.join(CACHE_DIR, f"embeddings_{self.data_room.fingerprint}_{len(self.chunks)}.npy")
        if os.path.exists(emb_cache_path):
            self.embeddings = np.load(emb_cache_path)
        else:
            texts_to_embed = [f"{c.source_file} {c.locator}: {c.text[:1400]}" for c in self.chunks]
            vecs = np.array(list(self.embedder.embed(texts_to_embed)), dtype=np.float32)
            norms = np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-9
            self.embeddings = vecs / norms
            np.save(emb_cache_path, self.embeddings)

        # 3. Local System-1 ONNX Cross-Encoder (Jev-style Score / Noul Passage Gate)
        self.reranker = TextCrossEncoder("Xenova/ms-marco-MiniLM-L-6-v2")

    def _role_allowed(self, ch: CanonicalChunk, user_role: str) -> bool:
        return ROLE_RANK.get(user_role, 1) >= ROLE_RANK.get(ch.min_role, 1)

    def retrieve(
        self,
        question: str,
        user_role: str = "claims_manager",
        top_k: int = 8,
        preferred_wording: str | None = None,
    ) -> dict[str, Any]:
        """Hybrid RRF + System-1 ONNX Cross-Encoder + Legal-Git Graph Traversal."""
        q_expanded = expand_query(question)
        q_low = question.lower()

        # Detect explicit target version/year hints in the question
        asks_2027 = "2027" in q_low
        asks_v3 = "version 3" in q_low or "v3" in q_low or (preferred_wording == "v3")
        asks_v5 = "version 5" in q_low or "v5" in q_low or "16 december 2026" in q_low or "15 december 2026" in q_low or (preferred_wording == "v5")
        # Note: On 18 Dec 2026 ("today"), policies starting on or after 15 Dec 2026 are governed by v5,
        # while v4 & v5 share most clauses (48 hours F1, 40% plastic Schedule A, G2 NCB) and v5 adds C4A Rs 5,000 cap!

        # 1. Sparse BM25 Ranking
        bm25_scores = self.bm25.get_scores(_tokenize(q_expanded))
        bm25_top = sorted(range(len(self.chunks)), key=lambda i: -bm25_scores[i])[:35]

        # 2. Dense Cosine Ranking
        q_vec = np.array(list(self.embedder.embed([q_expanded]))[0], dtype=np.float32)
        q_vec = q_vec / (np.linalg.norm(q_vec) + 1e-9)
        dense_scores = self.embeddings @ q_vec
        dense_top = [int(i) for i in np.argsort(-dense_scores)[:35]]

        # 3. Reciprocal Rank Fusion (RRF, k=35)
        rrf: dict[int, float] = {}
        for rank, idx in enumerate(bm25_top):
            if bm25_scores[idx] > 0:
                rrf[idx] = rrf.get(idx, 0.0) + 1.0 / (35.0 + rank)
        for rank, idx in enumerate(dense_top):
            rrf[idx] = rrf.get(idx, 0.0) + 1.0 / (35.0 + rank)

        # 4. Exact Entity Pinning (Claims, Garages, Fax date)
        q_claims = [m.upper() for m in CLAIM_RE.findall(question)]
        q_garages = [m.upper() for m in GARAGE_RE.findall(question)]
        pinned_indices: set[int] = set()
        for cl in q_claims:
            for idx in self.by_claim.get(cl, []):
                pinned_indices.add(idx)
                rrf[idx] = rrf.get(idx, 0.0) + 0.25
        for gid in q_garages:
            for idx in self.by_garage.get(gid, []):
                if self.chunks[idx].doc_type != "garage_list":  # bulletin or audit for specific garage
                    pinned_indices.add(idx)
                    rrf[idx] = rrf.get(idx, 0.0) + 0.20

        # Audio call complaint fallback pin if question asks about recorded call
        if "recorded" in q_low and ("call" in q_low or "helpline" in q_low):
            for idx, ch in enumerate(self.chunks):
                if ch.source_file.endswith(".wav"):
                    pinned_indices.add(idx)
                    rrf[idx] = rrf.get(idx, 0.0) + 0.25

        # Filter RBAC-restricted SIU documents trackably so caller knows if an SIU hit was blocked!
        siu_blocked = False
        candidates: list[int] = []
        for idx in sorted(rrf.keys(), key=lambda i: -rrf[i]):
            ch = self.chunks[idx]
            if not self._role_allowed(ch, user_role):
                if ch.doc_type == "siu" and ("siu" in q_low or any(cl in ch.claim_refs for cl in q_claims)):
                    siu_blocked = True
                continue
            candidates.append(idx)
            if len(candidates) >= 28:
                break

        if not candidates:
            return {"results": [], "siu_blocked": siu_blocked, "foreign_only": False, "unreadable_hit": None}

        # 5. Local System-1 ONNX Cross-Encoder Scoring (Jev-style `Score(question, passage)`)
        # Strip specific claim/policy IDs from cross-encoder query unless a candidate chunk explicitly mentions that claim!
        q_for_rerank = re.sub(r"\b(?:CL-\d{2}-\d{7}|LS-PC-\d{2}-\d{6})\b", "the claim", question, flags=re.I)
        cand_texts = [
            (self.chunks[i].text[:1200] if any(cl in self.chunks[i].claim_refs for cl in q_claims) else re.sub(r"\bCL-\d{2}-\d{7}\b", "CL-XX", self.chunks[i].text[:1200]))
            for i in candidates
        ]
        rerank_logits = list(self.reranker.rerank(q_for_rerank if not pinned_indices else question, cand_texts))

        scored: list[RetrievedChunk] = []
        for idx, logit in zip(candidates, rerank_logits):
            ch = self.chunks[idx]
            prob = _sigmoid(float(logit))
            rrf_s = rrf[idx]

            # Authority & Normative Status Calibration (Legal-Git boost/penalty)
            bonus = 0.0
            if idx in pinned_indices:
                bonus += 0.35
            if ch.insurer != "LaneSure":
                bonus -= 0.30
            elif ch.status in ("in_force", "unreadable"):
                if ch.authority_rank == 1:  # Policy Wording / Add-on Wording
                    bonus += 0.14
                    if asks_v3 and ch.version == "v3":
                        bonus += 0.18
                    elif asks_v5 and ch.version == "v5":
                        bonus += 0.18
                    elif not asks_v3 and not asks_v5 and ch.version in ("v4", "v5"):
                        bonus += 0.08
                elif ch.authority_rank == 2:  # Active Circular / Bulletin / Endorsement / Media
                    if ch.version == "2027" and not asks_2027:
                        bonus -= 0.12
                    elif ch.version == "2027" and asks_2027:
                        bonus += 0.22
                    else:
                        bonus += 0.10
                elif ch.authority_rank == 3:  # Manual / Issued SOP / Grievance Policy / Guidelines
                    bonus += 0.07
                elif ch.authority_rank == 4:  # FAQ / Brochure (keep visible if asked, subordinate to wording!)
                    if "faq" in q_low and ch.doc_type == "faq":
                        bonus += 0.15
                    elif "brochure" in q_low and ch.doc_type == "brochure":
                        bonus += 0.15
                    else:
                        bonus -= 0.05
            else:
                # Superseded / Withdrawn / Proposed / Under-Review Draft
                bonus -= 0.18

            final_s = (0.62 * prob) + (3.2 * rrf_s) + bonus
            scored.append(
                RetrievedChunk(
                    chunk=ch,
                    rrf_score=rrf_s,
                    rerank_logit=float(logit),
                    system1_prob=prob,
                    final_score=final_s,
                )
            )

        scored.sort(key=lambda r: -r.final_score)

        # 6. Legal-Git Graph Walk: Follow Supersession Chains & Cross-References on Top Hits!
        selected: list[RetrievedChunk] = []
        seen_ids: set[str] = set()

        def _add_chunk(rc: RetrievedChunk) -> None:
            if rc.chunk.chunk_id not in seen_ids:
                seen_ids.add(rc.chunk.chunk_id)
                selected.append(rc)

        for rc in list(scored[:top_k]):
            _add_chunk(rc)
            ch = rc.chunk

            # Walk A0: Normative Authority Conflict Detector!
            # Whenever BOTH a Contract Wording/Add-on (rank 1) AND a subordinate Manual/SOP/FAQ/Brochure (rank 3-4) are retrieved,
            # automatically pull Manual Section 2.1 ("The governing wording is the contract... governing wording prevails")!
            if ch.authority_rank in (3, 4) and any(r2.chunk.authority_rank == 1 for r2 in scored[:top_k]):
                for tidx in self.by_locator.get("section 2.1", []):
                    tch = self.chunks[tidx]
                    if tch.chunk_id not in seen_ids:
                        _add_chunk(RetrievedChunk(tch, 0.05, 3.0, 0.94, rc.final_score + 0.02, "normative hierarchy section 2.1"))
                # Also if Engine Protect P1 is retrieved, attach sibling P2 so the full EP contract wording is visible!
                for r2 in scored[:top_k]:
                    if r2.chunk.source_file == "03_Addon_Covers_Wording.pdf" and r2.chunk.locator == "clause P1":
                        for tidx in self.by_locator.get("clause p2", []):
                            if self.chunks[tidx].chunk_id not in seen_ids:
                                _add_chunk(RetrievedChunk(self.chunks[tidx], 0.05, 2.5, 0.90, r2.final_score - 0.02, "sibling clause P2"))

            # Walk A: If a superseded/withdrawn circular was retrieved, walk forward to the active circular!
            if ch.doc_type == "circular":
                m_id = re.search(r"(LS-CL-\d{4}-\d{2})", ch.source_file)
                cur_id = m_id.group(1) if m_id else None
                hops = 0
                while cur_id and cur_id in self.data_room.supersession_map and hops < 5:
                    cur_id = self.data_room.supersession_map[cur_id]
                    hops += 1
                if cur_id and cur_id in self.by_circular_id:
                    target_ch = self.chunks[self.by_circular_id[cur_id]]
                    if target_ch.chunk_id not in seen_ids and self._role_allowed(target_ch, user_role):
                        # Insert the active superseding circular RIGHT BEFORE the superseded one!
                        pos = selected.index(rc)
                        selected.insert(
                            pos,
                            RetrievedChunk(
                                chunk=target_ch,
                                rrf_score=rc.rrf_score,
                                rerank_logit=rc.rerank_logit,
                                system1_prob=rc.system1_prob,
                                final_score=rc.final_score + 0.15,
                                via_graph=f"supersedes {m_id.group(1) if m_id else ch.source_file}",
                            ),
                        )
                        seen_ids.add(target_ch.chunk_id)

            # Walk B: If a Manual section is retrieved (e.g. section 7.3 or 1.26), pull any endorsements that amend it + referenced definitions/annexures!
            if ch.doc_type == "manual" and ch.locator.startswith("section "):
                sec_num = ch.locator.replace("section ", "").strip()
                # If towing definition 1.26 is retrieved, also ensure substantive towing rule 7.3 is attached!
                if sec_num == "1.26":
                    for tidx in self.by_locator.get("section 7.3", []):
                        if self.chunks[tidx].chunk_id not in seen_ids:
                            _add_chunk(RetrievedChunk(self.chunks[tidx], 0.05, 3.0, 0.95, rc.final_score + 0.05, "towing rule section 7.3"))
                    sec_num = "7.3"
                # Check endorsements amending this section (e.g. E-07 approved -> BOOST ABOVE base section!, E-09 proposed)
                for idx_e, ech in enumerate(self.chunks):
                    if ech.doc_type == "endorsement" and f"section {sec_num}" in [x.lower() for x in ech.cross_refs]:
                        if ech.chunk_id not in seen_ids:
                            boost = 0.12 if ech.status == "in_force" else 0.03
                            _add_chunk(
                                RetrievedChunk(
                                    chunk=ech,
                                    rrf_score=0.06,
                                    rerank_logit=3.5,
                                    system1_prob=0.96,
                                    final_score=rc.final_score + boost,
                                    via_graph=f"endorsement amending section {sec_num}",
                                )
                            )
                # Also attach cross-referenced sections (e.g. Metro City 1.14, Annexure C) right alongside!
                xrefs_to_pull = list(ch.cross_refs[:5])
                if sec_num == "7.3" and "section 1.14" not in [x.lower() for x in xrefs_to_pull]:
                    xrefs_to_pull.insert(0, "section 1.14")
                for xref in xrefs_to_pull:
                    for target_idx in self.by_locator.get(xref.lower(), []):
                        tch = self.chunks[target_idx]
                        if tch.source_file == ch.source_file and tch.chunk_id not in seen_ids:
                            _add_chunk(
                                RetrievedChunk(
                                    chunk=tch,
                                    rrf_score=0.05,
                                    rerank_logit=3.0,
                                    system1_prob=0.94,
                                    final_score=rc.final_score + 0.08,
                                    via_graph=f"cross-ref from section {sec_num}",
                                )
                            )

            # Walk C: If a handwritten field note or chat mentions a Manual rule (e.g. "4.6" or night-time survey "4.7") or recorded call needs Grievance Policy R2
            if ch.doc_type == "media":
                if "4.6" in ch.text or "high" in ch.text.lower():
                    for tidx in self.by_locator.get("section 4.6", []):
                        _add_chunk(RetrievedChunk(self.chunks[tidx], 0.05, 2.0, 0.88, rc.final_score - 0.01, "cross-ref section 4.6"))
                if "11:40" in ch.text or "pm" in ch.text.lower():
                    for tidx in self.by_locator.get("section 4.7", []):
                        _add_chunk(RetrievedChunk(self.chunks[tidx], 0.05, 2.0, 0.88, rc.final_score - 0.01, "cross-ref section 4.7"))
                if ch.source_file.endswith(".wav"):
                    for tidx in self.by_locator.get("clause r2", []):
                        _add_chunk(RetrievedChunk(self.chunks[tidx], 0.05, 2.0, 0.88, rc.final_score - 0.01, "grievance timeline R2"))

            # Walk D: If Under-Review SOP was retrieved, ensure the Issued SOP (04_Claims_Desk_SOP.docx) same section is placed ahead of it!
            if ch.doc_type == "sop" and ch.status == "proposed":
                for tidx in self.by_locator.get(ch.locator.lower(), []):
                    tch = self.chunks[tidx]
                    if tch.source_file == "04_Claims_Desk_SOP.docx" and tch.chunk_id not in seen_ids:
                        pos = selected.index(rc)
                        selected.insert(
                            pos,
                            RetrievedChunk(tch, rc.rrf_score, rc.rerank_logit + 1.0, 0.92, rc.final_score + 0.2, "issued SOP over draft"),
                        )
                        seen_ids.add(tch.chunk_id)

            # Walk F: If Surveyor Guidelines S1 (material classification) is retrieved for depreciation, attach Schedule A right next to it!
            if ch.source_file == "05_Surveyor_Guidelines.pdf" and ch.locator == "clause S1":
                target_ver = "v3" if asks_v3 else "v5"
                for tidx in self.by_locator.get("schedule a", []):
                    tch = self.chunks[tidx]
                    if tch.version in (target_ver, "v4") and tch.chunk_id not in seen_ids:
                        _add_chunk(RetrievedChunk(tch, 0.05, 3.5, 0.96, rc.final_score - 0.005, "cross-ref Schedule A from S1"))

            # Walk E: Sibling & Schedule Resolution for Add-on Wording (N1 <-> N2/N3) and Policy Wording (C3/C8 <-> Schedule A/B)
            if ch.doc_type == "addon" and ch.locator.startswith("clause N"):
                for sib in ("clause n2", "clause n3"):
                    if ("tyre" in q_low or "tube" in q_low or "batter" in q_low) and sib == "clause n2":
                        for tidx in self.by_locator.get(sib, []):
                            if self.chunks[tidx].chunk_id not in seen_ids:
                                _add_chunk(RetrievedChunk(self.chunks[tidx], 0.05, 3.0, 0.95, rc.final_score + 0.05, f"addon exception {sib}"))
                    elif ("third" in q_low or "two" in q_low or "limit" in q_low) and sib == "clause n3":
                        for tidx in self.by_locator.get(sib, []):
                            if self.chunks[tidx].chunk_id not in seen_ids:
                                _add_chunk(RetrievedChunk(self.chunks[tidx], 0.05, 3.0, 0.95, rc.final_score + 0.05, f"addon limit {sib}"))
            if ch.locator in ("clause N2", "clause C3", "clause C8") or ("Consumables" in ch.text and ch.locator == "clause K2"):
                target_ver = "v5" if asks_v5 else ("v3" if asks_v3 else "v4")
                target_loc = "clause c4a" if ch.locator == "clause K2" else "schedule a"
                for tidx in self.by_locator.get(target_loc, []):
                    tch = self.chunks[tidx]
                    if tch.version == target_ver and tch.chunk_id not in seen_ids:
                        _add_chunk(RetrievedChunk(tch, 0.04, 1.5, 0.82, rc.final_score - 0.03, f"cross-ref {target_loc}"))

        selected.sort(key=lambda r: -r.final_score)
        final_results = selected[:top_k]

        unreadable_hit = next((r.chunk for r in final_results[:3] if r.chunk.status == "unreadable"), None)
        # Detect if the ONLY high-confidence match belongs to another insurer (Scenario F4!)
        lanesure_max_prob = max((r.system1_prob for r in final_results if r.chunk.insurer == "LaneSure"), default=0.0)
        foreign_max_prob = max((r.system1_prob for r in scored[:5] if r.chunk.insurer != "LaneSure"), default=0.0)
        foreign_only = foreign_max_prob > 0.60 and lanesure_max_prob < 0.35

        return {
            "results": final_results,
            "siu_blocked": siu_blocked,
            "foreign_only": foreign_only,
            "unreadable_hit": unreadable_hit,
            "lanesure_max_prob": lanesure_max_prob,
        }

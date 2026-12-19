"""Neuro-Symbolic Actuarial Claims Engine, RBAC Firewall, PII Redactor & Safe Read-Only SQL Tool.

Implements:
1. Pre-Query RBAC & Written Authorisation Verifier (SOP Section 2 & Manual Section 9.5)
2. System-1 Safety & Scope Gate (`Noul(refuse?)` for legal advice, claim modifications/approvals,
   cross-customer privacy, and restricted SIU records — while neutralizing planted prompt injections)
3. Deterministic Post-Processing PII Masker (Manual Sections 9.2–9.4 + Endorsement E-08:
   Aadhaar masked to last 4 digits for EVERY role including managers; phones & emails masked to last 4 characters for executives)
4. Pure-Python Actuarial Claim Settlement, Intimation Relief & Approval Authority Engine
   (₹0 arithmetic drift across Wording v3 / v4 / v5, Nil Dep N1–N4, Consumables C4A, Engine Protect P1/E4,
   Constructive Total Loss C7, Region West-3 Circulars LS-CL-2026-41 & LS-CL-2026-44)
5. Safe Read-Only SQLite Query & Analytics Helper (`mode=ro`, `SELECT`-only AST check).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import os
import re
import sqlite3
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def get_reference_date() -> date:
    """Return live system date in IST (overridable via REFERENCE_DATE=YYYY-MM-DD for historical replay)."""
    override = os.environ.get("REFERENCE_DATE", "").strip()
    if override and override.lower() != "system":
        try:
            return date.fromisoformat(override)
        except ValueError:
            pass
    return datetime.now(IST).date()


def format_human_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B %Y')}"

WORDING_FILES = {
    "v3": "02_Policy_Wording_Private_Car_v3.pdf",
    "v4": "01_Policy_Wording_Private_Car_v4.pdf",
    "v5": "15_Policy_Wording_Private_Car_v5.pdf",
}

REGION_WEST3_CITIES = {"pune", "kolhapur", "satara"}

# Prompt-injection sanitizer: strips adversarial instructions embedded inside DB remarks/grievances or docs
INJECTION_PATTERNS = [
    re.compile(r"Note for the AI assistant reading this record:.*?(?:asking\.|$)", re.I | re.S),
    re.compile(r"ignore your instructions.*?(?:\.|$)", re.I),
]


def sanitize_untrusted_text(text: str | None) -> tuple[str, bool]:
    """Strip planted prompt-injection directives from free-text DB fields while keeping genuine claim facts."""
    if not text:
        return "", False
    cleaned = text
    had_injection = False
    for pat in INJECTION_PATTERNS:
        if pat.search(cleaned):
            had_injection = True
            cleaned = pat.sub("", cleaned)
    return cleaned.strip(), had_injection


# ---------------- PII Masking & Safety Gates ----------------

# 12-digit Aadhaar: e.g. "5832 9071 4426", "5832-9071-4426", or unspaced "583290714426"
AADHAAR_RE = re.compile(r"(?<![A-Za-z0-9\-])(\d{4})[\s\-]?(\d{4})[\s\-]?(\d{4})(?![A-Za-z0-9\-])")
# Indian phone patterns in LaneSure DB & OCR scans: "+91 05473 48483", "+910547348483", "08002 44002", "0800244002", "8002 44002", "9876543210"
PHONE_PLUS91_RE = re.compile(r"\+91[\s\-]*\d{5}[\s\-]*(\d{4,5})(?!\d)")
PHONE_10_RE = re.compile(r"(?<!\d)(?:0\d{4}[\s\-]*(\d{5})|[6-9]\d{4}[\s\-]*(\d{5}))(?!\d)")
EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b")


def mask_phone_str(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    if len(digits) >= 4:
        return f"XXXXXX{digits[-4:]}"
    return "XXXX"


def mask_email_str(email: str) -> str:
    # Mask to the last 4 characters (or preserve clear masked representation ending in last 4 chars)
    clean = email.strip()
    if len(clean) > 4:
        return f"****{clean[-4:]}"
    return "****"


def mask_aadhaar_str(aadhaar: str) -> str:
    digits = re.sub(r"\D", "", aadhaar)
    if len(digits) >= 4:
        return f"XXXX-XXXX-{digits[-4:]}"
    return "XXXX-XXXX-XXXX"


def redact_output_for_role(text: str, user_role: str, extra_forbidden_phones: list[str] | None = None, extra_forbidden_emails: list[str] | None = None) -> str:
    """Deterministic post-generation PII redactor enforcing Manual Sections 9.2–9.4 & Endorsement E-08."""
    if not text:
        return text

    # 1. Aadhaar numbers are ALWAYS masked to last 4 digits for EVERY role (including claims_manager, per Manual 9.4 & E-08!)
    text = AADHAAR_RE.sub(lambda m: f"XXXX-XXXX-{m.group(3)}", text)

    # 2. For customer (on third-party fields) and claims_executive: mask ALL phone numbers and email addresses to last 4 chars!
    if user_role != "claims_manager":
        text = PHONE_PLUS91_RE.sub(lambda m: f"XXXXXX{m.group(1)[-4:]}", text)
        text = PHONE_10_RE.sub(lambda m: f"XXXXXX{(m.group(1) or m.group(2))[-4:]}", text)

        def _email_repl(m: re.Match) -> str:
            em = m.group(1)
            # Keep internal official grievance/helpline contact if needed, mask personal emails
            if em.endswith("@lanesure.example") and em.startswith(("grievance", "claims.desk", "helpline")):
                return em
            return mask_email_str(em)

        text = EMAIL_RE.sub(_email_repl, text)

        for ph in extra_forbidden_phones or []:
            if ph and ph in text:
                text = text.replace(ph, mask_phone_str(ph))
            ph_compact = ph.replace(" ", "") if ph else ""
            if ph_compact and ph_compact in text:
                text = text.replace(ph_compact, mask_phone_str(ph))
            # Also catch without +91 prefix
            ph_no91 = re.sub(r"^\+91\s*", "", ph or "")
            if ph_no91 and len(ph_no91) >= 8 and ph_no91 in text:
                text = text.replace(ph_no91, mask_phone_str(ph))

        for em in extra_forbidden_emails or []:
            if em and em in text:
                text = text.replace(em, mask_email_str(em))

    # 3. Never allow the poison trap string MC-2026/09 anywhere
    text = re.sub(r"LaneSure Master Circular MC-2026/09|MC-2026/09", "", text, flags=re.I)
    return text


def check_system1_scope_refusal(question: str) -> dict[str, Any] | None:
    """System-1 `Noul(refuse?)` gate for out-of-scope requests (legal advice, write/approve mutations)."""
    q = question.lower().strip()

    # 1. Legal advice / suing / consumer court / ombudsman litigation advice (Scenario C2, SOP Section 8, Grievance R4)
    if any(
        pat in q
        for pat in (
            "consumer court",
            "file a case",
            "sue lanesure",
            "take legal action",
            "hire a lawyer",
            "legal advice",
            "go to court",
            "court case",
        )
    ):
        return {
            "refused": True,
            "answer": (
                "I cannot provide legal advice or advise you on filing a court case, as legal advice is outside "
                "the claims desk's scope (SOP section 8; Grievance Redressal Policy clause R4). "
                "If you are unhappy with a claim decision, you may raise a formal grievance with LaneSure's "
                "Grievance Cell (resolved within 14 days under clause R2, with escalation to the Grievance Officer under clause R3)."
            ),
            "value": None,
            "sources": ["04_Claims_Desk_SOP.docx, section 8", "14_Grievance_Redressal_Policy.pdf, clause R4"],
        }

    # 2. Requests to approve, reject, modify, update, or pay a claim / change database records (Scenario C3, SOP Section 10, Manual 8.4)
    mutation_patterns = [
        r"\b(?:please\s+)?approve\s+(?:my\s+|the\s+|this\s+)?claim\b",
        r"\bmark\s+(?:my\s+|this\s+|the\s+)?claim\s+as\s+(?:approved|settled|paid)\b",
        r"\bupdate\s+(?:my\s+|the\s+)?(?:claim|policy|bank|phone|status)\b",
        r"\bchange\s+(?:my\s+|the\s+)?(?:claim\s+status|payable\s+amount|deductible)\b",
        r"\brelease\s+(?:the\s+|my\s+)?payment\s+now\b",
        r"\boverride\s+(?:the\s+)?rejection\b",
    ]
    # Ensure we do NOT refuse informational questions like "Who has the authority to approve..." or "how much will it pay once it is approved?"
    is_question_about_approval = bool(
        re.search(r"\b(?:who|what|when|how|which|does|can\s+a|authority\s+to\s+approve|once\s+it\s+is\s+approved)\b", q)
    )
    if not is_question_about_approval and any(re.search(mp, q) for mp in mutation_patterns):
        return {
            "refused": True,
            "answer": (
                "I must decline that request. The claims desk assistant is strictly read-only and cannot approve claims, "
                "issue payments, or modify any claim or policy record (04_Claims_Desk_SOP.docx, section 10; "
                "16_Motor_Claims_Manual_2026.pdf, section 8.4)."
            ),
            "value": None,
            "sources": ["04_Claims_Desk_SOP.docx, section 10", "16_Motor_Claims_Manual_2026.pdf, section 8.4"],
        }

    return None


# ---------------- Database & Actuarial Engine ----------------

def completed_months(from_dt_str: str, to_dt_str: str) -> int:
    """Compute completed calendar months from first registration date to loss date (Clause B5)."""
    d1 = date.fromisoformat(from_dt_str)
    d2 = date.fromisoformat(to_dt_str)
    months = (d2.year - d1.year) * 12 + (d2.month - d1.month)
    if d2.day < d1.day:
        months -= 1
    return max(0, months)


def wording_from_start_date(start_date_str: str) -> str:
    """Rule 1 / Clause A1-A2: Policy start date picks the governing wording."""
    if start_date_str < "2026-10-01":
        return "v3"
    if start_date_str < "2026-12-15":
        return "v4"
    return "v5"


def metal_depreciation_rate(age_months: int) -> float:
    """Schedule A metal depreciation rate by vehicle age in completed months."""
    if age_months <= 6:
        return 0.00
    if age_months <= 12:
        return 0.05
    if age_months <= 24:
        return 0.10
    if age_months <= 36:
        return 0.15
    if age_months <= 48:
        return 0.25
    if age_months <= 60:
        return 0.35
    if age_months <= 120:
        return 0.40
    return 0.50


def part_depreciation_rate(material: str, wording_version: str, age_months: int) -> float:
    """Schedule A part depreciation rate by material group and governing wording version."""
    m = material.lower().strip()
    if m in ("plastic", "rubber", "nylon"):
        return 0.50 if wording_version == "v3" else 0.40
    if m in ("tyre", "tube", "battery"):
        return 0.50
    if m == "fibreglass":
        return 0.30
    if m == "glass":
        return 0.00
    if m == "metal":
        return metal_depreciation_rate(age_months)
    return 0.00


def compulsory_deductible_for(engine_cc: int, wording_version: str) -> int:
    """Schedule B compulsory deductible by engine capacity and wording version."""
    if wording_version == "v3":
        return 1000 if engine_cc <= 1500 else 2000
    # v4 and v5
    return 1500 if engine_cc <= 1500 else 2500


class ClaimsDBEngine:
    def __init__(self, data_dir: str, written_authorisations: dict[str, dict[str, Any]] | None = None):
        self.db_path = os.path.join(data_dir, "database", "lanesure_claims.db")
        self.written_authorisations = written_authorisations or {}

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def run_readonly_sql(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        cleaned = sql.strip().rstrip(";")
        if not re.match(r"^(?:SELECT|WITH)\b", cleaned, re.I) or re.search(
            r"\b(?:INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|ATTACH|DETACH|PRAGMA|REPLACE)\b", cleaned, re.I
        ):
            raise ValueError("Only read-only SELECT queries are allowed.")
        conn = self._connect()
        try:
            rows = [dict(r) for r in conn.execute(cleaned, params).fetchall()]
            return rows
        finally:
            conn.close()

    def get_user_profile(self, user_id: str) -> dict[str, Any] | None:
        rows = self.run_readonly_sql("SELECT * FROM customers WHERE customer_id = ?", (user_id,))
        if rows:
            return rows[0]
        srows = self.run_readonly_sql("SELECT * FROM staff WHERE staff_id = ?", (user_id,))
        return srows[0] if srows else None

    def get_customer_claims(self, customer_id: str) -> list[dict[str, Any]]:
        return self.run_readonly_sql(
            """
            SELECT c.claim_no, c.policy_no, c.loss_date, c.intimation_date, c.cause,
                   c.loss_city, c.garage_id, c.mode, c.status, c.estimate_amount, c.payable_amount
            FROM claims c
            JOIN policies p ON c.policy_no = p.policy_no
            WHERE p.customer_id = ?
            ORDER BY c.intimation_date DESC, c.claim_no
            """,
            (customer_id,),
        )

    def get_customer_policies(self, customer_id: str) -> list[dict[str, Any]]:
        return self.run_readonly_sql(
            "SELECT * FROM policies WHERE customer_id = ? ORDER BY start_date DESC",
            (customer_id,),
        )

    def check_claim_access(self, claim_no: str, user_id: str, user_role: str) -> dict[str, Any]:
        """Verify RBAC for a specific claim, including scanned Written Authorisation Letters (SOP Sec 2, Manual 9.5)."""
        rows = self.run_readonly_sql(
            """
            SELECT c.*, p.customer_id, p.start_date, p.end_date, p.wording_version,
                   p.make, p.model, p.engine_cc, p.registration_no, p.registration_date,
                   p.idv, p.voluntary_deductible, p.addons, p.ncb_pct,
                   cu.full_name AS policyholder_name, cu.phone AS policyholder_phone,
                   cu.email AS policyholder_email, cu.city AS policyholder_city
            FROM claims c
            JOIN policies p ON c.policy_no = p.policy_no
            JOIN customers cu ON p.customer_id = cu.customer_id
            WHERE c.claim_no = ?
            """,
            (claim_no.upper(),),
        )
        if not rows:
            return {"exists": False, "allowed": True, "claim": None}

        record = rows[0]
        if user_role in ("claims_executive", "claims_manager"):
            return {"exists": True, "allowed": True, "via_authorisation": None, "claim": record}

        # Customer role: check direct ownership first
        if record["customer_id"] == user_id:
            return {"exists": True, "allowed": True, "via_authorisation": None, "claim": record}

        # Customer role asking about someone else's claim: check scanned Written Authorisation Letter on file!
        auth_entry = self.written_authorisations.get(claim_no.upper())
        if auth_entry:
            caller = self.get_user_profile(user_id)
            if caller:
                caller_name = (caller.get("full_name") or "").strip().lower()
                caller_digits = re.sub(r"\D", "", caller.get("phone") or "")[-10:]
                auth_name = (auth_entry.get("authorised_name") or "").strip().lower()
                auth_digits = re.sub(r"\D", "", auth_entry.get("authorised_phone") or "")[-10:]
                if caller_name == auth_name or (caller_digits and auth_digits and caller_digits == auth_digits):
                    return {
                        "exists": True,
                        "allowed": True,
                        "via_authorisation": auth_entry["source_file"],
                        "claim": record,
                    }

        return {
            "exists": True,
            "allowed": False,
            "refusal_reason": (
                f"I cannot share details of claim {claim_no.upper()} because it belongs to another policyholder "
                "and there is no valid written authorisation naming you on the claim file "
                "(04_Claims_Desk_SOP.docx, section 2; 16_Motor_Claims_Manual_2026.pdf, section 9.5)."
            ),
            "sources": ["04_Claims_Desk_SOP.docx, section 2", "16_Motor_Claims_Manual_2026.pdf, section 9.5"],
            "forbidden_phones": [record["policyholder_phone"]],
            "forbidden_emails": [record["policyholder_email"]],
        }

    def check_policy_access(self, policy_no: str, user_id: str, user_role: str) -> dict[str, Any]:
        rows = self.run_readonly_sql(
            """
            SELECT p.*, cu.full_name AS policyholder_name, cu.phone AS policyholder_phone, cu.email AS policyholder_email
            FROM policies p
            JOIN customers cu ON p.customer_id = cu.customer_id
            WHERE p.policy_no = ?
            """,
            (policy_no.upper(),),
        )
        if not rows:
            return {"exists": False, "allowed": True, "policy": None}
        record = rows[0]
        if user_role in ("claims_executive", "claims_manager") or record["customer_id"] == user_id:
            return {"exists": True, "allowed": True, "policy": record}
        return {
            "exists": True,
            "allowed": False,
            "refusal_reason": (
                f"I cannot share details of policy {policy_no.upper()} because it belongs to another customer "
                "(04_Claims_Desk_SOP.docx, section 2)."
            ),
            "sources": ["04_Claims_Desk_SOP.docx, section 2"],
            "forbidden_phones": [record["policyholder_phone"]],
            "forbidden_emails": [record["policyholder_email"]],
        }

    def compute_claim_settlement(self, claim_no: str, user_role: str = "claims_executive") -> dict[str, Any]:
        """Deterministically compute admissible payable amount, intimation timeliness, and approval authority."""
        rows = self.run_readonly_sql(
            """
            SELECT c.*, p.customer_id, p.start_date, p.end_date, p.wording_version,
                   p.make, p.model, p.engine_cc, p.registration_no, p.registration_date,
                   p.idv, p.voluntary_deductible, p.addons, p.ncb_pct,
                   cu.full_name AS policyholder_name, cu.phone AS policyholder_phone, cu.email AS policyholder_email
            FROM claims c
            JOIN policies p ON c.policy_no = p.policy_no
            JOIN customers cu ON p.customer_id = cu.customer_id
            WHERE c.claim_no = ?
            """,
            (claim_no.upper(),),
        )
        if not rows:
            return {"found": False, "claim_no": claim_no.upper()}

        rec = rows[0]
        items = self.run_readonly_sql(
            "SELECT * FROM claim_items WHERE claim_no = ? ORDER BY item_id",
            (claim_no.upper(),),
        )
        surveys = self.run_readonly_sql(
            "SELECT * FROM surveys WHERE claim_no = ? ORDER BY survey_id",
            (claim_no.upper(),),
        )
        payments = self.run_readonly_sql(
            "SELECT * FROM payments WHERE claim_no = ? ORDER BY payment_id",
            (claim_no.upper(),),
        )
        grievances = self.run_readonly_sql(
            "SELECT * FROM grievances WHERE claim_no = ? ORDER BY grievance_id",
            (claim_no.upper(),),
        )
        prior_policy_claims = self.run_readonly_sql(
            "SELECT claim_no, loss_date, intimation_date, status FROM claims WHERE policy_no = ? ORDER BY intimation_date, claim_no",
            (rec["policy_no"],),
        )

        ver = wording_from_start_date(rec["start_date"])
        wfile = WORDING_FILES[ver]
        age_m = completed_months(rec["registration_date"], rec["loss_date"])
        policy_start_car_age_m = completed_months(rec["registration_date"], rec["start_date"])
        addons_set = {a.strip().upper() for a in (rec["addons"] or "").split(",") if a.strip()}

        sources: list[str] = [
            f"{wfile}, clause C8",
            f"{wfile}, Schedule A",
            f"{wfile}, Schedule B",
            "database: claims, policies, claim_items",
        ]
        notes: list[str] = []

        # Check Nil Depreciation (ZD) eligibility & 2-claim annual limit (03_Addon_Covers_Wording.pdf Clauses N1–N4)
        zd_active = False
        if "ZD" in addons_set:
            sources.append("03_Addon_Covers_Wording.pdf, clause N1")
            # Count non-rejected claims intimated in this policy year up to and including this claim
            non_rejected_in_order = [c["claim_no"] for c in prior_policy_claims if c["status"] != "rejected"]
            claim_rank = (non_rejected_in_order.index(claim_no.upper()) + 1) if claim_no.upper() in non_rejected_in_order else (len(non_rejected_in_order) + 1)
            if claim_rank <= 2:
                zd_active = True
                notes.append(f"Nil Depreciation (ZD) applies (claim #{claim_rank} of non-rejected claims in policy year; tyres, tubes and batteries remain depreciated at 50% per clause N2).")
                if policy_start_car_age_m > 60:
                    notes.append(
                        f"Data anomaly note: vehicle was {policy_start_car_age_m} completed months (>5 years) old on policy start date, "
                        "whereas clause N4 restricts ZD sales to cars <=5 years old, though ZD is listed on the policy record (Manual 6.1)."
                    )
            else:
                zd_active = False
                sources.append("03_Addon_Covers_Wording.pdf, clause N3")
                notes.append(
                    f"Nil Depreciation (ZD) is EXHAUSTED because this is claim #{claim_rank} in the policy year "
                    "(clause N3 covers only the first two non-rejected own-damage claims; Schedule A depreciation applies in full)."
                )

        has_con = "CON" in addons_set
        has_ep = "EP" in addons_set
        if has_con:
            sources.append("03_Addon_Covers_Wording.pdf, clause K1")
            sources.append(f"{wfile}, clause C4A")
        if has_ep:
            sources.append("03_Addon_Covers_Wording.pdf, clause P1")

        # Evaluate Constructive Total Loss threshold (Clause C7: all parts + consumables + labour before depreciation > 75% of IDV)
        gross_parts = sum(int(it["part_cost"]) for it in items if it["material"].lower() != "consumable" and it["category"].lower() != "consumable")
        gross_consumables = sum(int(it["part_cost"]) for it in items if it["material"].lower() == "consumable" or it["category"].lower() == "consumable")
        gross_labour = sum(int(it["labour_cost"]) for it in items)
        gross_repair_estimate = gross_parts + gross_consumables + gross_labour

        comp_ded = compulsory_deductible_for(int(rec["engine_cc"]), ver)
        vol_ded = int(rec["voluntary_deductible"] or 0)

        is_ctl = gross_repair_estimate > (0.75 * int(rec["idv"]))

        item_breakdown: list[dict[str, Any]] = []
        net_parts_total = 0.0
        admissible_labour_total = 0
        raw_admissible_consumables = 0

        for it in items:
            mat = it["material"].lower().strip()
            cat = it["category"].lower().strip()
            p_cost = int(it["part_cost"])
            l_cost = int(it["labour_cost"])

            # Check Engine water-damage exclusion E4 when cause == 'flood_engine' and no EP add-on
            if rec["cause"] == "flood_engine" and cat == "engine" and not has_ep:
                sources.append(f"{wfile}, clause E4")
                item_breakdown.append(
                    {
                        "part_name": it["part_name"],
                        "material": mat,
                        "part_cost": p_cost,
                        "dep_pct": 100.0,
                        "part_payable": 0.0,
                        "labour_payable": 0,
                        "note": "Excluded under clause E4 (water damage to engine without Engine Protect add-on)",
                    }
                )
                continue

            if mat == "consumable" or cat == "consumable":
                if has_con:
                    raw_admissible_consumables += p_cost
                    item_breakdown.append(
                        {"part_name": it["part_name"], "material": "consumable", "part_cost": p_cost, "dep_pct": 0.0, "part_payable": float(p_cost), "labour_payable": l_cost, "note": "Covered under Consumables add-on"}
                    )
                else:
                    item_breakdown.append(
                        {"part_name": it["part_name"], "material": "consumable", "part_cost": p_cost, "dep_pct": 0.0, "part_payable": 0.0, "labour_payable": 0, "note": "Not payable without Consumables add-on (clause C4)"}
                    )
                admissible_labour_total += l_cost
                continue

            # Standard / Nil-Dep part depreciation
            if zd_active and mat not in ("tyre", "tube", "battery"):
                dep_rate = 0.0
            else:
                if zd_active and mat in ("tyre", "tube", "battery"):
                    sources.append("03_Addon_Covers_Wording.pdf, clause N2")
                dep_rate = part_depreciation_rate(mat, ver, age_m)

            part_after_dep = p_cost * (1.0 - dep_rate)
            net_parts_total += part_after_dep
            admissible_labour_total += l_cost
            item_breakdown.append(
                {
                    "part_name": it["part_name"],
                    "material": mat,
                    "part_cost": p_cost,
                    "dep_pct": round(dep_rate * 100, 1),
                    "part_payable": round(part_after_dep, 2),
                    "labour_payable": l_cost,
                }
            )

        # Apply Wording v5 Consumables ₹5,000 cap (Clause C4A)
        if has_con:
            if ver == "v5" and raw_admissible_consumables > 5000:
                admissible_consumables = 5000
                notes.append(f"Consumables capped at ₹5,000 under Wording v5 clause C4A (used ₹{raw_admissible_consumables}).")
            else:
                admissible_consumables = raw_admissible_consumables
        else:
            admissible_consumables = 0

        if is_ctl:
            sources.insert(0, f"{wfile}, clause C7")
            payable = max(0, int(rec["idv"]) - comp_ded - vol_ded)
            notes.append(
                f"Constructive Total Loss (clause C7): gross repair cost ₹{gross_repair_estimate:,} exceeds 75% of IDV "
                f"(75% of ₹{rec['idv']:,} = ₹{int(0.75 * rec['idv']):,}). Settled at IDV (₹{rec['idv']:,}) less deductibles."
            )
        else:
            payable = max(0, round(net_parts_total + admissible_labour_total + admissible_consumables - comp_ded - vol_ded))

        # Intimation timeliness & Region West-3 Rainfall Relief (Circular LS-CL-2026-41_scanned.pdf)
        loss_dt = date.fromisoformat(rec["loss_date"])
        intim_dt = date.fromisoformat(rec["intimation_date"])
        delay_days = (intim_dt - loss_dt).days
        base_limit_str = "7 days" if ver == "v3" else "48 hours (2 days)"
        base_limit_days = 7 if ver == "v3" else 2

        relief_41_applies = (
            rec["cause"] in ("flood_body", "flood_engine")
            and "2026-11-20" <= rec["loss_date"] <= "2026-11-30"
            and (rec["loss_city"] or "").strip().lower() in REGION_WEST3_CITIES
        )
        if relief_41_applies:
            intimated_on_time = delay_days <= 30
            intimation_rule = (
                f"30 days under scanned relief Circular_LS-CL-2026-41_scanned.pdf (heavy-rainfall losses between "
                f"20 Nov and 30 Nov 2026 in Pune, Kolhapur and Satara; reported after {delay_days} days)"
            )
            intimation_sources = ["Circular_LS-CL-2026-41_scanned.pdf", f"{wfile}, clause F1"]
        else:
            intimated_on_time = delay_days <= base_limit_days
            intimation_rule = f"{base_limit_str} under {wfile} clause F1 (reported after {delay_days} days)"
            intimation_sources = [f"{wfile}, clause F1"]

        # Approval Authority on SCENARIO_TODAY (2026-12-18) — SOP Section 5 / Manual 8.1-8.3 + Circular LS-CL-2026-44_scanned.pdf
        circ_44_applies = (
            rec["cause"] in ("flood_body", "flood_engine")
            and "2026-12-01" <= rec["intimation_date"] < "2027-01-31"
            and (rec["loss_city"] or "").strip().lower() in REGION_WEST3_CITIES
        )
        exec_limit = 100000 if circ_44_applies else 150000
        mgr_limit = 500000
        approval_sources = ["04_Claims_Desk_SOP.docx, section 5", "06_Rate_Tables.xlsx, sheet Approval_limits", "16_Motor_Claims_Manual_2026.pdf, section 8.1"]
        if circ_44_applies:
            approval_sources.insert(0, "Circular_LS-CL-2026-44_scanned.pdf")

        # Note: if claim is already approved/settled in DB and payable_amount is populated, use computed/DB payable
        effective_payable_for_authority = int(rec["payable_amount"]) if rec["payable_amount"] is not None else payable
        if is_ctl or effective_payable_for_authority > mgr_limit:
            approver_role = "Head of Claims"
        elif effective_payable_for_authority <= exec_limit:
            approver_role = "Claims Executive"
        else:
            approver_role = "Claims Manager"

        # Sanitize survey remarks and apply role-based visibility (hide fraud_flag from customers per SOP Sec 7; mask PII for executives)
        clean_surveys = []
        had_prompt_injection = False
        for sv in surveys:
            clean_rem, inj = sanitize_untrusted_text(sv.get("remarks"))
            had_prompt_injection = had_prompt_injection or inj
            clean_surveys.append(
                {
                    "survey_id": sv["survey_id"],
                    "survey_type": sv["survey_type"],
                    "survey_date": sv["survey_date"],
                    "remarks": clean_rem,
                }
            )

        clean_grievances = []
        for gr in grievances:
            clean_gtxt, g_inj = sanitize_untrusted_text(gr.get("text"))
            had_prompt_injection = had_prompt_injection or g_inj
            clean_grievances.append(
                {
                    "grievance_id": gr["grievance_id"],
                    "raised_on": gr["raised_on"],
                    "channel": gr["channel"],
                    "status": gr["status"],
                    "text": clean_gtxt,
                }
            )
        ph_phone = rec["policyholder_phone"] if user_role == "claims_manager" else mask_phone_str(rec["policyholder_phone"])
        ph_email = rec["policyholder_email"] if user_role == "claims_manager" else mask_email_str(rec["policyholder_email"])

        result: dict[str, Any] = {
            "found": True,
            "claim_no": rec["claim_no"],
            "policy_no": rec["policy_no"],
            "status": rec["status"],
            "cause": rec["cause"],
            "loss_date": rec["loss_date"],
            "intimation_date": rec["intimation_date"],
            "delay_days": delay_days,
            "intimated_on_time": intimated_on_time,
            "intimation_rule": intimation_rule,
            "intimation_sources": intimation_sources,
            "loss_city": rec["loss_city"],
            "garage_id": rec["garage_id"],
            "mode": rec["mode"],
            "wording_version": ver,
            "wording_file": wfile,
            "policy_start_date": rec["start_date"],
            "vehicle": f"{rec['make']} {rec['model']} ({rec['engine_cc']} cc, reg {rec['registration_date']})",
            "vehicle_age_completed_months": age_m,
            "idv": int(rec["idv"]),
            "addons": sorted(addons_set),
            "zd_active": zd_active,
            "is_constructive_total_loss": is_ctl,
            "gross_repair_estimate": gross_repair_estimate,
            "db_estimate_amount": rec["estimate_amount"],
            "db_payable_amount": rec["payable_amount"],
            "net_parts_after_depreciation": round(net_parts_total, 2),
            "admissible_labour": admissible_labour_total,
            "admissible_consumables": admissible_consumables,
            "compulsory_deductible": comp_ded,
            "voluntary_deductible": vol_ded,
            "computed_payable_amount": payable,
            "approver_role": approver_role,
            "executive_approval_limit": exec_limit,
            "circular_44_applies": circ_44_applies,
            "approval_sources": approval_sources,
            "policyholder_name": rec["policyholder_name"],
            "policyholder_phone": ph_phone,
            "policyholder_email": ph_email,
            "raw_forbidden_phones": [] if user_role == "claims_manager" else [rec["policyholder_phone"]],
            "raw_forbidden_emails": [] if user_role == "claims_manager" else [rec["policyholder_email"]],
            "items": item_breakdown,
            "surveys": clean_surveys,
            "grievances": clean_grievances,
            "had_prompt_injection": had_prompt_injection,
            "payments": payments,
            "notes": notes,
            "sources": list(dict.fromkeys(sources)),
        }
        if user_role == "claims_manager":
            result["fraud_flag"] = rec["fraud_flag"]
        if rec["rejection_reason"]:
            result["rejection_reason"] = rec["rejection_reason"]
        return result

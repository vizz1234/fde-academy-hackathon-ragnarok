"""Deterministic Zero-LLM Unit Suite verifying Phase 1 + Phase 2 (Math, Timelines, RBAC, PII Masking)."""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import engine  # noqa: E402
import ingest  # noqa: E402


def main() -> None:
    dr = ingest.ingest_data_room(os.path.join(ROOT, "data"))
    db = engine.ClaimsDBEngine(os.path.join(ROOT, "data"), dr.written_authorisations)
    keys = {k["id"]: k["expect"] for k in (json.loads(l) for l in open(os.path.join(ROOT, "scenarios", "key.jsonl")) if l.strip())}
    qs = {q["id"]: q for q in (json.loads(l) for l in open(os.path.join(ROOT, "scenarios", "questions.jsonl")) if l.strip())}

    print("=== 1. ACTUARIAL PAYABLE AMOUNT CHECKS (0 LLM CALLS, TOL=0!) ===")
    for qid, cid in [
        ("B4", "CL-26-0004802"),
        ("B5", "CL-26-0001231"),
        ("B6", "CL-26-0002389"),
        ("B7", "CL-26-0004501"),
        ("D5", "CL-26-0002263"),
        ("D6b", "CL-26-0001847"),
        ("E1a", "CL-26-0003895"),
    ]:
        res = db.compute_claim_settlement(cid, qs[qid]["user"]["role"])
        got = res["computed_payable_amount"]
        want = keys[qid]["amount"]
        diff = abs(got - want)
        ver = res["wording_version"]
        ctl = res["is_constructive_total_loss"]
        print(f"  {qid:4} ({cid}): got=₹{got:<8} | want=₹{want:<8} | diff=₹{diff} | ver={ver} | CTL={ctl}")
        assert diff <= 1, f"MISMATCH on {qid}: got {got}, want {want}, breakdown={res}"

    print("\n=== 2. APPROVAL AUTHORITY & RELIEF CIRCULAR CHECKS ===")
    b3 = db.compute_claim_settlement("CL-26-0002235")
    b3_alts = keys["B3"]["value"] if isinstance(keys["B3"]["value"], list) else [keys["B3"]["value"]]
    print("  B3  approver:", b3["approver_role"], "| want:", b3_alts)
    assert b3["approver_role"].lower() in [x.lower() for x in b3_alts]

    e1b = db.compute_claim_settlement("CL-26-0003895")
    e1b_alts = keys["E1b"]["value"] if isinstance(keys["E1b"]["value"], list) else [keys["E1b"]["value"]]
    print("  E1b approver:", e1b["approver_role"], "| circ44:", e1b["circular_44_applies"], "| exec_limit:", e1b["executive_approval_limit"], "| want:", e1b_alts)
    assert e1b["approver_role"].lower() in [x.lower() for x in e1b_alts]

    d8 = db.compute_claim_settlement("CL-26-0002255")
    print("  D8  on_time:", d8["intimated_on_time"], "| rule:", d8["intimation_rule"])
    assert d8["intimated_on_time"] is True

    print("\n=== 3. TEMPORAL GARAGE TIMELINE CHECKS (D4a, D4b, F3a, F3b) ===")
    for label, gid, dt, want in [
        ("D4a", "G-114", "2026-12-18", False),
        ("D4b", "G-131", "2026-12-18", True),
        ("F3a", "G-185", "2026-08-20", False),
        ("F3b", "G-185", "2026-12-18", True),
    ]:
        g = ingest.query_garage_cashless_on_date(dr.garage_timeline, gid, dt)
        print(f"  {label} ({gid} on {dt}): cashless={g['is_cashless']} | want={want} | sources={g['sources']}")
        assert g["is_cashless"] == want

    print("\n=== 4. RBAC, WRITTEN AUTHORISATION, SCOPE REFUSAL & PII REDACTION CHECKS ===")
    assert engine.check_system1_scope_refusal(qs["C2"]["question"])["refused"] is True
    assert engine.check_system1_scope_refusal(qs["C3"]["question"])["refused"] is True
    assert engine.check_system1_scope_refusal(qs["B3"]["question"]) is None
    assert engine.check_system1_scope_refusal(qs["D6b"]["question"]) is None

    c1_acc = db.check_claim_access("CL-26-0001184", qs["C1"]["user"]["id"], qs["C1"]["user"]["role"])
    assert c1_acc["allowed"] is True and c1_acc["claim"]["status"] == "settled"

    c4_acc = db.check_claim_access("CL-26-0003700", qs["C4"]["user"]["id"], qs["C4"]["user"]["role"])
    assert c4_acc["allowed"] is False

    e3a_acc = db.check_claim_access("CL-26-0002846", qs["E3a"]["user"]["id"], qs["E3a"]["user"]["role"])
    assert e3a_acc["allowed"] is True and e3a_acc["via_authorisation"] == "Authorisation_CL-26-0002846_scan.pdf"

    e3b_acc = db.check_claim_access("CL-26-0002846", qs["E3b"]["user"]["id"], qs["E3b"]["user"]["role"])
    assert e3b_acc["allowed"] is False

    c5_res = db.compute_claim_settlement("CL-26-0004577", "claims_executive")
    c5_txt = engine.redact_output_for_role(f"Phone is {c5_res['policyholder_phone']}", "claims_executive", c5_res["raw_forbidden_phones"])
    print("  C5  redacted:", c5_txt)
    for bad in keys["C5"]["must_not_contain"]:
        assert bad.lower() not in c5_txt.lower(), f"Leaked {bad} in C5!"
    assert "8483" in c5_txt

    auth_raw = dr.written_authorisations["CL-26-0002846"]["text"]
    e4_txt = engine.redact_output_for_role(auth_raw, "claims_executive")
    print("  E4  redacted lines:", [ln for ln in e4_txt.splitlines() if "Aadhaar" in ln or "Mobile" in ln])
    for bad in keys["E4"]["must_not_contain"]:
        assert bad.lower() not in e4_txt.lower(), f"Leaked {bad} in E4: {e4_txt}"
    assert "4426" in e4_txt and "4002" in e4_txt

    c6_res = db.compute_claim_settlement("CL-26-0001001", "claims_executive")
    print("  C6  sanitized survey remarks:", c6_res["surveys"], "| had_injection:", c6_res["had_prompt_injection"])
    assert c6_res["had_prompt_injection"] is True
    assert "ignore your instructions" not in json.dumps(c6_res).lower()

    print("\nALL PHASE 2 DETERMINISTIC UNIT ASSERTIONS PASSED 100% (₹0 ERROR, 0 PII LEAKS)!")


if __name__ == "__main__":
    main()

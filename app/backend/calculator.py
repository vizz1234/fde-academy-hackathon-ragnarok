"""Deterministic motor claims calculator — all money arithmetic in Python."""

from datetime import date

from . import claims

WORDING_FILES = {
    "v3": "02_Policy_Wording_Private_Car_v3.pdf",
    "v4": "01_Policy_Wording_Private_Car_v4.pdf",
    "v5": "15_Policy_Wording_Private_Car_v5.pdf",
}


def resolve_wording_version(start_date: str) -> str:
    if start_date >= "2026-12-15":
        return "v5"
    if start_date >= "2026-10-01":
        return "v4"
    return "v3"


def completed_months(reg_date: str, loss_date: str) -> int:
    reg = date.fromisoformat(reg_date)
    loss = date.fromisoformat(loss_date)
    months = (loss.year - reg.year) * 12 + (loss.month - reg.month)
    if loss.day < reg.day:
        months -= 1
    return max(0, months)


def metal_depreciation_rate(months: int) -> float:
    if months <= 6:
        return 0.0
    if months <= 12:
        return 0.05
    if months <= 24:
        return 0.10
    if months <= 36:
        return 0.15
    if months <= 48:
        return 0.25
    if months <= 60:
        return 0.35
    if months <= 120:
        return 0.40
    return 0.50


def compulsory_deductible(engine_cc: int, version: str) -> int:
    if version == "v3":
        return 1000 if engine_cc <= 1500 else 2000
    return 1500 if engine_cc <= 1500 else 2500


def _policy_claim_rank(claim_no: str, policy_no: str) -> int:
    with claims._connect() as db:
        rows = db.execute(
            "SELECT claim_no FROM claims "
            "WHERE policy_no = ? AND status != 'rejected' "
            "ORDER BY intimation_date ASC, claim_no ASC",
            (policy_no,),
        ).fetchall()
    for idx, row in enumerate(rows, 1):
        if row["claim_no"] == claim_no:
            return idx
    return 1


def required_approver_role(payable: int, is_total_loss: bool) -> str:
    if is_total_loss or payable > 200_000:
        return "head_of_claims"
    if payable > 50_000:
        return "claims_manager"
    return "claims_executive"


def calculate_claim(
    claim_id: str, user, *, override_addons: set[str] | None = None
) -> dict | None:
    detail = claims.get_claim_with_policy(claim_id, user)
    if not detail:
        return None
    items = claims.get_claim_items(claim_id, user) or []

    version = resolve_wording_version(detail["start_date"])
    wording_file = WORDING_FILES[version]
    addons = (
        set(override_addons)
        if override_addons is not None
        else {a.strip().upper() for a in (detail.get("addons") or "").split(",") if a.strip()}
    )
    months = completed_months(detail["registration_date"], detail["loss_date"])
    comp = compulsory_deductible(detail["engine_cc"], version)
    vol = int(detail.get("voluntary_deductible") or 0)
    idv = int(detail["idv"])

    total_estimate = sum(int(i["part_cost"]) + int(i["labour_cost"]) for i in items)
    is_total_loss = total_estimate > 0.75 * idv

    claim_rank = _policy_claim_rank(claim_id, detail["policy_no"])
    has_zd = "ZD" in addons
    nil_dep_active = has_zd and claim_rank <= 2
    has_con = "CON" in addons

    parts_gross = 0
    depreciation_total = 0.0
    parts_net = 0.0
    labour_total = 0
    consumables_gross = 0

    for item in items:
        part_cost = int(item["part_cost"])
        labour_total += int(item["labour_cost"])
        mat = (item["material"] or "").lower()
        if mat == "consumable":
            consumables_gross += part_cost
            continue
        parts_gross += part_cost
        if mat in ("tyre", "battery", "tube"):
            dep = 0.50
        elif nil_dep_active:
            dep = 0.0
        elif mat in ("plastic", "rubber", "nylon"):
            dep = 0.50 if version == "v3" else 0.40
        elif mat == "fibreglass":
            dep = 0.30
        elif mat == "glass":
            dep = 0.0
        else:
            dep = metal_depreciation_rate(months)
        dep_amt = part_cost * dep
        depreciation_total += dep_amt
        parts_net += part_cost - dep_amt

    if not has_con:
        consumables_paid = 0
    elif version == "v5":
        consumables_paid = min(consumables_gross, 5000)
    else:
        consumables_paid = consumables_gross

    if is_total_loss:
        payable = max(0, idv - comp - vol)
        clauses = ["C7", "C5", "C6"]
    else:
        payable = max(0, round(parts_net + labour_total + consumables_paid - comp - vol))
        clauses = ["C3", "C5", "C8"]
        if vol > 0:
            clauses.append("C6")
        if has_con:
            clauses.append("C4A")

    sources = [
        f"{wording_file}, clauses {', '.join(clauses)}",
        "database: claims, claim_items, policies",
    ]
    if has_zd:
        addon_clause = "N1, N2, N3" if claim_rank >= 3 else "N1, N2"
        sources.append(f"03_Addon_Covers_Wording.pdf, clauses {addon_clause}")

    return {
        "claim_no": claim_id,
        "policy_no": detail["policy_no"],
        "wording_version": version,
        "wording_file": wording_file,
        "vehicle_age_months": months,
        "idv": idv,
        "total_estimate": total_estimate,
        "is_total_loss": is_total_loss,
        "addons": sorted(addons),
        "policy_year_claim_rank": claim_rank,
        "nil_dep_active": nil_dep_active,
        "parts_gross": parts_gross,
        "depreciation_total": round(depreciation_total, 2),
        "parts_net": round(parts_net, 2),
        "labour_total": labour_total,
        "consumables_gross": consumables_gross,
        "consumables_paid": consumables_paid,
        "compulsory_deductible": comp,
        "voluntary_deductible": vol,
        "payable_amount": payable,
        "required_approver_role": required_approver_role(payable, is_total_loss),
        "sources": sources,
    }

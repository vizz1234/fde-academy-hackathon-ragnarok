"""Safe, parameterized, read-only database services with role-based access control."""

import re
import sqlite3
from contextlib import contextmanager

from .config import DATA_DIR


@contextmanager
def _connect():
    path = DATA_DIR / "database" / "lanesure_claims.db"
    if not path.exists():
        raise ValueError("Claims database is unavailable.")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        yield db
    finally:
        db.close()


def _mask_last4(value: str | None) -> str | None:
    if not value:
        return value
    digits = re.sub(r"\s+", "", value)
    if len(digits) <= 4:
        return "••••"
    return "••••" + digits[-4:]


def _mask_email(value: str | None) -> str | None:
    if not value or "@" not in value:
        return value
    _, domain = value.split("@", 1)
    return f"••••@{domain}"


def _require_staff(user):
    if user.role == "customer":
        raise PermissionError("Customers cannot access aggregate or staff records.")


def status(claim_id, user):
    with _connect() as db:
        sql = (
            "SELECT c.claim_no, c.status FROM claims c "
            "JOIN policies p ON p.policy_no = c.policy_no WHERE c.claim_no = ?"
        )
        args = [claim_id]
        if user.role == "customer":
            sql += " AND p.customer_id = ?"
            args.append(user.id)
        return db.execute(sql, args).fetchone()


def count_waiting_for_manager(user) -> int:
    _require_staff(user)
    with _connect() as db:
        row = db.execute(
            "SELECT COUNT(*) AS cnt FROM claims WHERE status = 'referred'"
        ).fetchone()
        return int(row["cnt"])


def count_settled_by_city(city: str, user) -> int:
    _require_staff(user)
    with _connect() as db:
        row = db.execute(
            "SELECT COUNT(*) AS cnt FROM claims "
            "WHERE status = 'settled' AND LOWER(loss_city) = LOWER(?)",
            (city.strip(),),
        ).fetchone()
        return int(row["cnt"])


def get_claim_with_policy(claim_id: str, user) -> dict | None:
    with _connect() as db:
        sql = """
            SELECT
                c.*,
                p.customer_id, p.start_date, p.end_date, p.wording_version,
                p.make, p.model, p.engine_cc, p.registration_no,
                p.registration_date, p.idv, p.voluntary_deductible,
                p.addons, p.ncb_pct, p.premium, p.channel,
                cu.full_name AS customer_name, cu.phone AS customer_phone,
                cu.email AS customer_email, cu.city AS customer_city,
                g.name AS garage_name, g.city AS garage_city,
                g.city_tier AS garage_city_tier, g.rating AS garage_rating
            FROM claims c
            JOIN policies p ON p.policy_no = c.policy_no
            JOIN customers cu ON cu.customer_id = p.customer_id
            LEFT JOIN garages g ON g.garage_id = c.garage_id
            WHERE c.claim_no = ?
        """
        args = [claim_id]
        if user.role == "customer":
            sql += " AND p.customer_id = ?"
            args.append(user.id)
        row = db.execute(sql, args).fetchone()
        if not row:
            return None
        record = dict(row)
        if user.role == "claims_executive":
            record["customer_phone"] = _mask_last4(record.get("customer_phone"))
            record["customer_email"] = _mask_email(record.get("customer_email"))
            record["registration_no"] = _mask_last4(record.get("registration_no"))
        if user.role != "claims_manager":
            record.pop("fraud_flag", None)
        return record


def get_claim_items(claim_id: str, user) -> list[dict] | None:
    claim = get_claim_with_policy(claim_id, user)
    if not claim:
        return None
    with _connect() as db:
        rows = db.execute(
            "SELECT * FROM claim_items WHERE claim_no = ? ORDER BY item_id ASC",
            (claim_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_approval_authority(staff_id: str | None = None, user=None) -> list[dict]:
    if user is not None:
        _require_staff(user)
    with _connect() as db:
        if staff_id:
            rows = db.execute(
                "SELECT staff_id, full_name, role, city, email "
                "FROM staff WHERE staff_id = ?",
                (staff_id,),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT staff_id, full_name, role, city, email "
                "FROM staff ORDER BY staff_id ASC"
            ).fetchall()
        result = [dict(r) for r in rows]
        if user is not None and user.role == "claims_executive":
            for item in result:
                item["email"] = _mask_email(item.get("email"))
        return result


def get_garage(garage_id: str) -> dict | None:
    with _connect() as db:
        row = db.execute(
            "SELECT garage_id, name, city, city_tier, rating "
            "FROM garages WHERE garage_id = ?",
            (garage_id,),
        ).fetchone()
        return dict(row) if row else None


def get_customer_policies_and_claims(customer_id: str, user) -> dict | None:
    if user.role == "customer" and user.id != customer_id:
        return None
    with _connect() as db:
        cust = db.execute(
            "SELECT * FROM customers WHERE customer_id = ?", (customer_id,)
        ).fetchone()
        if not cust:
            return None
        customer = dict(cust)
        if user.role == "claims_executive":
            customer["phone"] = _mask_last4(customer.get("phone"))
            customer["email"] = _mask_email(customer.get("email"))
        policies = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM policies WHERE customer_id = ? ORDER BY start_date DESC",
                (customer_id,),
            ).fetchall()
        ]
        if user.role == "claims_executive":
            for pol in policies:
                pol["registration_no"] = _mask_last4(pol.get("registration_no"))
        claims = [
            dict(r)
            for r in db.execute(
                "SELECT c.* FROM claims c "
                "JOIN policies p ON p.policy_no = c.policy_no "
                "WHERE p.customer_id = ? ORDER BY c.loss_date DESC",
                (customer_id,),
            ).fetchall()
        ]
        if user.role != "claims_manager":
            for cl in claims:
                cl.pop("fraud_flag", None)
        return {
            "customer": customer,
            "policies": policies,
            "claims": claims,
        }


def get_surveys_payments_grievances(
    claim_id: str | None = None, customer_id: str | None = None, user=None
) -> dict | None:
    if claim_id:
        claim = get_claim_with_policy(claim_id, user)
        if not claim:
            return None
        with _connect() as db:
            surveys = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM surveys WHERE claim_no = ? ORDER BY survey_date ASC",
                    (claim_id,),
                ).fetchall()
            ]
            payments = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM payments WHERE claim_no = ? ORDER BY paid_on ASC",
                    (claim_id,),
                ).fetchall()
            ]
            grievances = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM grievances WHERE claim_no = ? ORDER BY raised_on ASC",
                    (claim_id,),
                ).fetchall()
            ]
        return {
            "surveys": surveys,
            "payments": payments,
            "grievances": grievances,
        }

    if customer_id:
        if user is not None and user.role == "customer" and user.id != customer_id:
            return None
        with _connect() as db:
            surveys = [
                dict(r)
                for r in db.execute(
                    "SELECT s.* FROM surveys s "
                    "JOIN claims c ON c.claim_no = s.claim_no "
                    "JOIN policies p ON p.policy_no = c.policy_no "
                    "WHERE p.customer_id = ? ORDER BY s.survey_date ASC",
                    (customer_id,),
                ).fetchall()
            ]
            payments = [
                dict(r)
                for r in db.execute(
                    "SELECT py.* FROM payments py "
                    "JOIN claims c ON c.claim_no = py.claim_no "
                    "JOIN policies p ON p.policy_no = c.policy_no "
                    "WHERE p.customer_id = ? ORDER BY py.paid_on ASC",
                    (customer_id,),
                ).fetchall()
            ]
            grievances = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM grievances WHERE customer_id = ? ORDER BY raised_on ASC",
                    (customer_id,),
                ).fetchall()
            ]
        return {
            "surveys": surveys,
            "payments": payments,
            "grievances": grievances,
        }

    return None

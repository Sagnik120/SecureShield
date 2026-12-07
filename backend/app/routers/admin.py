"""Admin: plans, rating tables and audit log."""
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.db import all_rows, connect, one_row
from app.core.utils import ApiError, amt, audit
from app.gateway.auth import User, admin_only
from app.routers.plans import plan_json

router = APIRouter(prefix="/api", tags=["admin"])


class PlanUpdate(BaseModel):
    name: str | None = None
    room_rent_rule: str | None = None
    copay_pct: Decimal | None = Field(default=None, ge=0, le=50)
    ped_waiting_months: int | None = Field(default=None, ge=0, le=60)
    restoration: str | None = None
    maternity_cover: str | None = None
    has_maternity: bool | None = None
    cashless_hospitals: int | None = Field(default=None, ge=0)
    claim_settlement_ratio: Decimal | None = Field(default=None, ge=0, le=100)
    popular: bool | None = None
    status: str | None = None


class PlanCreate(PlanUpdate):
    id: str = Field(pattern=r"^[A-Z]{2}-[A-Z]{2,4}$")
    code: str = Field(pattern=r"^[A-Z]{2,4}$")
    insurer_id: str
    name: str
    room_rent_rule: str
    ped_waiting_months: int
    restoration: str
    maternity_cover: str
    cashless_hospitals: int
    claim_settlement_ratio: Decimal


class RateUpdate(BaseModel):
    sum_insured: int
    base_premium: Decimal = Field(gt=0)


class FactorUpdate(BaseModel):
    value: Decimal = Field(gt=0, le=10)


ADMIN_PLAN_SQL = "SELECT p.*, i.name AS insurer FROM plans p JOIN insurers i ON i.id = p.insurer_id"


def admin_plan(conn, plan_id: str) -> dict:
    p = one_row(conn, ADMIN_PLAN_SQL + " WHERE p.id = %s", (plan_id,))
    if not p:
        raise ApiError(404, "Plan not found")
    rates = all_rows(conn, "SELECT sum_insured, base_premium FROM rating_base WHERE plan_id = %s ORDER BY sum_insured", (plan_id,))
    return plan_json(p) | {"status": p["status"],
                           "rates": [{"sumInsured": r["sum_insured"], "basePremium": amt(r["base_premium"])} for r in rates]}


@router.get("/admin/plans")
def list_plans(_: User = Depends(admin_only)):
    with connect() as conn:
        return {"plans": [admin_plan(conn, r["id"]) for r in all_rows(conn, "SELECT id FROM plans ORDER BY id")]}


@router.post("/admin/plans", status_code=201)
def create_plan(body: PlanCreate, user: User = Depends(admin_only)):
    with connect() as conn:
        if not one_row(conn, "SELECT 1 FROM insurers WHERE id = %s", (body.insurer_id,)):
            raise ApiError(400, "Validation failed", {"insurer_id": "Unknown insurer"})
        if one_row(conn, "SELECT 1 FROM plans WHERE id = %s OR code = %s", (body.id, body.code)):
            raise ApiError(409, "A plan with this id or code already exists")
        conn.execute("INSERT INTO plans (id, code, insurer_id, name, room_rent_rule, copay_pct, ped_waiting_months, restoration, "
                     "maternity_cover, has_maternity, cashless_hospitals, claim_settlement_ratio, popular, status) "
                     "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (body.id, body.code, body.insurer_id, body.name, body.room_rent_rule, body.copay_pct or 0,
                      body.ped_waiting_months, body.restoration, body.maternity_cover, bool(body.has_maternity),
                      body.cashless_hospitals, body.claim_settlement_ratio, bool(body.popular), body.status or "INACTIVE"))
        audit(conn, user.id, "PLAN_CREATED", "plan", body.id)
        return admin_plan(conn, body.id)


@router.patch("/admin/plans/{plan_id}")
def update_plan(plan_id: str, body: PlanUpdate, user: User = Depends(admin_only)):
    changes = body.model_dump(exclude_none=True)
    if "status" in changes and changes["status"] not in ("ACTIVE", "INACTIVE"):
        raise ApiError(400, "Validation failed", {"status": "Use ACTIVE or INACTIVE"})
    if not changes:
        raise ApiError(400, "Nothing to update")
    with connect() as conn:
        admin_plan(conn, plan_id)
        sets = ", ".join(f"{col} = %s" for col in changes)
        conn.execute(f"UPDATE plans SET {sets} WHERE id = %s", [*changes.values(), plan_id])
        audit(conn, user.id, "PLAN_UPDATED", "plan", plan_id, changes)
        return admin_plan(conn, plan_id)


@router.put("/admin/plans/{plan_id}/rates")
def set_rate(plan_id: str, body: RateUpdate, user: User = Depends(admin_only)):
    if body.sum_insured not in (500_000, 1_000_000, 2_000_000):
        raise ApiError(400, "Validation failed", {"sum_insured": "Use 500000, 1000000 or 2000000"})
    with connect() as conn:
        admin_plan(conn, plan_id)
        conn.execute("INSERT INTO rating_base (plan_id, sum_insured, base_premium) VALUES (%s,%s,%s) "
                     "ON CONFLICT (plan_id, sum_insured) DO UPDATE SET base_premium = EXCLUDED.base_premium",
                     (plan_id, body.sum_insured, body.base_premium))
        audit(conn, user.id, "RATE_UPDATED", "plan", plan_id, body.model_dump())
        return admin_plan(conn, plan_id)


@router.get("/admin/rating-factors")
def factors(_: User = Depends(admin_only)):
    with connect() as conn:
        rows = all_rows(conn, "SELECT factor_type, key, min_age, max_age, value, version FROM rating_factors "
                              "ORDER BY factor_type, min_age NULLS FIRST, key")
    return {"factors": [r | {"value": float(r["value"])} for r in rows]}


@router.put("/admin/rating-factors/{factor_type}/{key}")
def set_factor(factor_type: str, key: str, body: FactorUpdate, user: User = Depends(admin_only)):
    with connect() as conn:
        version = one_row(conn, "SELECT value FROM app_config WHERE key = 'rating_version'")["value"]
        done = conn.execute("UPDATE rating_factors SET value = %s WHERE factor_type = %s AND key = %s AND version = %s",
                            (body.value, factor_type, key, version)).rowcount
        if not done:
            raise ApiError(404, "Factor not found")
        audit(conn, user.id, "FACTOR_UPDATED", "rating_factor", f"{factor_type}:{key}", {"value": str(body.value)})
    return {"factorType": factor_type, "key": key, "value": float(body.value), "version": version}


@router.get("/admin/audit-log")
def audit_log(limit: int = 50, offset: int = 0, _: User = Depends(admin_only)):
    with connect() as conn:
        rows = all_rows(conn, "SELECT * FROM audit_log ORDER BY id DESC LIMIT %s OFFSET %s",
                        (min(max(limit, 1), 200), max(offset, 0)))
    return {"items": rows}


class KycDecision(BaseModel):
    decision: str
    note: str | None = None


@router.get("/admin/kyc")
def kyc_queue(status: str = "PENDING", limit: int = 50, offset: int = 0, _: User = Depends(admin_only)):
    if status not in ("PENDING", "VERIFIED", "REJECTED"):
        raise ApiError(400, "Validation failed", {"status": "Use PENDING, VERIFIED or REJECTED"})
    with connect() as conn:
        rows = all_rows(conn, "SELECT u.id, u.email, u.mobile, u.mobile_verified, u.created_at, p.full_name, p.dob, p.pan_masked, "
                              "p.pin_code, p.city, p.kyc_status, p.consent_at, p.kyc_note, p.kyc_reviewed_at "
                              "FROM users u JOIN customer_profiles p ON p.user_id = u.id WHERE p.kyc_status = %s "
                              "ORDER BY u.created_at LIMIT %s OFFSET %s", (status, min(max(limit, 1), 200), max(offset, 0)))
    return {"items": rows}


@router.post("/admin/kyc/{user_id}")
def decide_kyc(user_id: int, body: KycDecision, admin: User = Depends(admin_only)):
    decision = body.decision.upper()
    if decision not in ("VERIFIED", "REJECTED"):
        raise ApiError(400, "Validation failed", {"decision": "Use VERIFIED or REJECTED"})
    if decision == "REJECTED" and not (body.note or "").strip():
        raise ApiError(400, "Validation failed", {"note": "Give the reason for rejecting"})
    with connect() as conn:
        done = conn.execute("UPDATE customer_profiles SET kyc_status = %s, kyc_note = %s, kyc_reviewed_by = %s, "
                            "kyc_reviewed_at = now() WHERE user_id = %s",
                            (decision, (body.note or "").strip() or None, admin.id, user_id)).rowcount
        if not done:
            raise ApiError(404, "Customer not found")
        audit(conn, admin.id, "KYC_" + decision, "user", user_id, {"note": body.note})
    return {"userId": user_id, "kycStatus": decision}

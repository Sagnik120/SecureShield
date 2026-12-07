"""Module B: plan list with engine premiums, filters, sort and side-by-side comparison."""
from fastapi import APIRouter

from app.core.db import all_rows, connect
from app.services.rating import COVERS, check_members, premium_for
from app.rules.premium import RatingError
from app.core.utils import ApiError, amt, city_for_pin

router = APIRouter(prefix="/api/plans", tags=["plans"])

PLAN_SQL = ("SELECT p.*, i.name AS insurer FROM plans p JOIN insurers i ON i.id = p.insurer_id "
            "WHERE p.status = 'ACTIVE' AND p.product_line = 'health'")


def plan_json(p: dict) -> dict:
    return {
        "id": p["id"], "code": p["code"], "name": p["name"], "insurer": p["insurer"], "popular": p["popular"],
        "features": {
            "roomRent": p["room_rent_rule"],
            "copayPct": amt(p["copay_pct"]),
            "waitingPeriodMonths": p["ped_waiting_months"],
            "restoration": p["restoration"],
            "maternity": p["maternity_cover"],
            "hasMaternity": p["has_maternity"],
            "cashlessHospitals": p["cashless_hospitals"],
            "claimSettlementRatio": amt(p["claim_settlement_ratio"]),
        },
    }


def parse_members(raw: str) -> list[dict]:
    """'self:35,spouse:33,child:6' -> [{"relationship": "self", "age": 35}, ...]"""
    members = []
    for part in (raw or "").split(","):
        rel, _, age = part.strip().partition(":")
        if not rel or not age.isdigit():
            raise ApiError(400, "Validation failed", {"members": "Use the format self:35,spouse:33,child:6"})
        members.append({"relationship": rel.lower(), "age": int(age)})
    return members


def check_cover(cover: int) -> None:
    if cover not in COVERS:
        raise ApiError(400, "Validation failed", {"cover": "Cover must be 500000, 1000000 or 2000000"})


def priced_plans(conn, members: list[dict], cover: int) -> list[dict]:
    out = []
    for p in all_rows(conn, PLAN_SQL + " ORDER BY p.id"):
        item = plan_json(p)
        try:
            q = premium_for(conn, p["id"], cover, members)
            item.update(annualPremium=amt(q["planPremium"]), available=True, unavailableReason=None)
        except RatingError as e:
            item.update(annualPremium=None, available=False, unavailableReason=str(e))
        out.append(item)
    return out


@router.get("")
def list_plans(members: str, cover: int, pin: str | None = None, sort: str = "premium",
               no_copay: bool = False, maternity: bool = False, max_waiting_months: int | None = None):
    """Quick quote result (SS-B1, SS-B2, SS-B4). Premiums always come from the rating engine."""
    family = parse_members(members)
    check_members(family)
    check_cover(cover)
    with connect() as conn:
        plans = priced_plans(conn, family, cover)
    if no_copay:
        plans = [p for p in plans if p["features"]["copayPct"] == 0]
    if maternity:
        plans = [p for p in plans if p["features"]["hasMaternity"]]
    if max_waiting_months is not None:
        plans = [p for p in plans if p["features"]["waitingPeriodMonths"] <= max_waiting_months]
    sorters = {
        "premium": lambda p: (not p["available"], p["annualPremium"] or 0),
        "waiting": lambda p: (not p["available"], p["features"]["waitingPeriodMonths"], p["annualPremium"] or 0),
        "claims": lambda p: (not p["available"], -p["features"]["claimSettlementRatio"]),
        "hospitals": lambda p: (not p["available"], -p["features"]["cashlessHospitals"]),
    }
    if sort not in sorters:
        raise ApiError(400, "Validation failed", {"sort": "Use premium, waiting, claims or hospitals"})
    plans.sort(key=sorters[sort])
    return {"members": family, "cover": cover, "pin": pin, "city": city_for_pin(pin or ""),
            "note": "Annual premium before the 5% online discount and add-ons", "plans": plans}


@router.get("/compare")
def compare(ids: str, members: str | None = None, cover: int | None = None):
    """Side-by-side comparison of up to three plans (SS-B3). Pass members + cover to include premiums."""
    wanted = [i.strip() for i in ids.split(",") if i.strip()]
    if not 1 <= len(wanted) <= 3:
        raise ApiError(400, "Validation failed", {"ids": "Choose one to three plans"})
    with connect() as conn:
        rows = all_rows(conn, PLAN_SQL + " AND p.id = ANY(%s)", (wanted,))
        if len(rows) != len(set(wanted)):
            raise ApiError(404, "One or more plans were not found")
        family = parse_members(members) if members else None
        if family:
            check_members(family)
            check_cover(cover or 0)
        result = []
        for p in sorted(rows, key=lambda r: wanted.index(r["id"])):
            item = plan_json(p)
            if family:
                try:
                    item["annualPremium"] = amt(premium_for(conn, p["id"], cover, family)["planPremium"])
                except RatingError as e:
                    item["annualPremium"], item["unavailableReason"] = None, str(e)
            result.append(item)
    return {"plans": result}

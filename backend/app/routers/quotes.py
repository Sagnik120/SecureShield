"""Module C: premium breakdown preview (public) and saved quotes (customer)."""
import json
from datetime import timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core import config
from app.core.db import all_rows, connect, one_row
from app.core.utils import ApiError, amt
from app.gateway.auth import User, customer_only
from app.services.rating import COVERS, check_members, config_value, premium_for
from app.rules.premium import RatingError

router = APIRouter(prefix="/api/quotes", tags=["quotes"])


class Member(BaseModel):
    relationship: str  # self | spouse | child
    age: int
    name: str | None = None


class QuoteRequest(BaseModel):
    plan_id: str
    sum_insured: int
    members: list[Member]
    addons: list[str] = []


def breakdown(conn, body: QuoteRequest) -> dict:
    if body.sum_insured not in COVERS:
        raise ApiError(400, "Validation failed", {"sum_insured": "Cover must be 500000, 1000000 or 2000000"})
    members = [m.model_dump() for m in body.members]
    for m in members:
        m["relationship"] = m["relationship"].lower()
    check_members(members)
    plan = one_row(conn, "SELECT p.id, p.code, p.name, i.name AS insurer FROM plans p JOIN insurers i ON i.id = p.insurer_id "
                         "WHERE p.id = %s AND p.status = 'ACTIVE'", (body.plan_id,))
    if not plan:
        raise ApiError(404, "Plan not found")
    try:
        q = premium_for(conn, body.plan_id, body.sum_insured, members, body.addons)
    except RatingError as e:
        raise ApiError(400, str(e))
    names = {r["code"]: r["name"] for r in all_rows(conn, "SELECT code, name FROM addons")}
    return {"plan": plan, "members": members, "sumInsured": body.sum_insured, "raw": q,
            "breakdown": {
                "base": amt(q["base"]), "familyType": q["familyType"], "familyFactor": q["familyFactor"],
                "eldestAge": q["eldestAge"], "ageFactor": q["ageFactor"], "planPremium": amt(q["planPremium"]),
                "discountPct": q["discountPct"], "discount": amt(q["discount"]),
                "addons": [{"code": k, "name": names[k], "price": amt(v)} for k, v in q["addons"].items()],
                "addonsTotal": amt(q["addonsTotal"]), "taxPct": q["taxPct"], "taxes": amt(q["taxes"]),
                "total": amt(q["total"]), "monthly": amt(q["monthly"]), "ratingVersion": q["ratingVersion"]}}


@router.get("/addons")
def addons():
    with connect() as conn:
        return {"addons": [{"code": r["code"], "name": r["name"], "price": amt(r["price"])}
                           for r in all_rows(conn, "SELECT * FROM addons ORDER BY price DESC")]}


@router.post("/preview")
def preview(body: QuoteRequest):
    with connect() as conn:
        out = breakdown(conn, body)
    out.pop("raw")
    return out


@router.post("", status_code=201)
def save_quote(body: QuoteRequest, user: User = Depends(customer_only)):
    """Saves the server-calculated quote (never trusted from the client), valid for 7 days (SS-C5)."""
    with connect() as conn:
        out = breakdown(conn, body)
        q = out.pop("raw")
        seq = one_row(conn, "SELECT nextval('quote_ref_seq') AS n")["n"]
        ref = f"{out['plan']['code']}-{body.sum_insured // 100000}L-{config.today().year}-{seq}"
        valid_till = config.today() + timedelta(days=int(config_value(conn, "quote_valid_days")))
        row = one_row(conn, "INSERT INTO quotes (quote_ref, customer_id, plan_id, sum_insured, members, base, family_factor, "
                            "age_factor, plan_premium, discount, addons, addons_total, taxes, total, monthly, valid_till) "
                            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                      (ref, user.id, body.plan_id, body.sum_insured, json.dumps(out["members"]), q["base"], q["familyFactor"],
                       q["ageFactor"], q["planPremium"], q["discount"], json.dumps({k: str(v) for k, v in q["addons"].items()}),
                       q["addonsTotal"], q["taxes"], q["total"], q["monthly"], valid_till))
    return {**out, "id": row["id"], "quoteRef": ref, "validTill": valid_till, "emailed": False}


def quote_json(r: dict) -> dict:
    return {"id": r["id"], "quoteRef": r["quote_ref"], "planId": r["plan_id"], "planName": r["plan_name"],
            "sumInsured": r["sum_insured"], "members": r["members"], "planPremium": amt(r["plan_premium"]),
            "discount": amt(r["discount"]), "addons": {k: amt(v) for k, v in r["addons"].items()},
            "addonsTotal": amt(r["addons_total"]), "taxes": amt(r["taxes"]), "total": amt(r["total"]),
            "monthly": amt(r["monthly"]), "validTill": r["valid_till"], "expired": r["valid_till"] < config.today()}


@router.get("")
def my_quotes(user: User = Depends(customer_only)):
    with connect() as conn:
        rows = all_rows(conn, "SELECT q.*, p.name AS plan_name FROM quotes q JOIN plans p ON p.id = q.plan_id "
                              "WHERE q.customer_id = %s ORDER BY q.id DESC LIMIT 50", (user.id,))
    return {"quotes": [quote_json(r) for r in rows]}


@router.get("/{ref}")
def get_quote(ref: str, user: User = Depends(customer_only)):
    with connect() as conn:
        r = one_row(conn, "SELECT q.*, p.name AS plan_name FROM quotes q JOIN plans p ON p.id = q.plan_id "
                          "WHERE q.quote_ref = %s AND q.customer_id = %s", (ref, user.id))
    if not r:
        raise ApiError(404, "Quote not found")
    return quote_json(r)

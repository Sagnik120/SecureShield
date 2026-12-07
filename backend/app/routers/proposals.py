"""Module D: proposal with health declaration; underwriting runs on the server."""
import json
from collections import Counter
from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core import config
from app.core.db import all_rows, connect, one_row
from app.core.utils import ApiError, audit
from app.gateway.auth import User, customer_only
from app.rules import underwriting
from app.rules.dates import age_on

router = APIRouter(prefix="/api/proposals", tags=["proposals"])


class ProposalMember(BaseModel):
    name: str
    dob: date
    relationship: str
    has_condition: bool = False
    condition_details: str | None = None
    condition_since: date | None = None


class Nominee(BaseModel):
    name: str
    relationship: str
    share: int = 100


class ProposalRequest(BaseModel):
    quote_ref: str
    members: list[ProposalMember]
    nominee: Nominee
    address: str
    pin_code: str
    declaration_true: bool
    wording_read: bool


def validate(body: ProposalRequest) -> None:
    errors = {}
    if not body.declaration_true:
        errors["declaration_true"] = "Please confirm the information is true and complete"
    if not body.wording_read:
        errors["wording_read"] = "Please confirm you have read the policy wording"
    if not body.nominee.name.strip():
        errors["nominee.name"] = "Enter the nominee's name"
    if body.nominee.share != 100:
        errors["nominee.share"] = "A single nominee must have a 100% share"
    if len(body.address.strip()) < 5:
        errors["address"] = "Enter the communication address"
    if not (body.pin_code.isdigit() and len(body.pin_code) == 6):
        errors["pin_code"] = "PIN code must be 6 digits"
    for i, m in enumerate(body.members):
        if m.relationship.lower() not in ("self", "spouse", "child"):
            errors[f"members[{i}].relationship"] = "Use self, spouse or child"
        if m.has_condition and not (m.condition_details or "").strip():
            errors[f"members[{i}].condition_details"] = "Describe the condition"
    if not body.members:
        errors["members"] = "Add at least one member"
    if errors:
        raise ApiError(400, "Validation failed", errors)


def proposal_json(conn, p: dict) -> dict:
    members = all_rows(conn, "SELECT name, dob, relationship, has_condition, condition_details, condition_since "
                             "FROM proposal_members WHERE proposal_id = %s ORDER BY id", (p["id"],))
    return {"id": p["id"], "quoteRef": p["quote_ref"], "status": p["status"], "reasons": p["reasons"],
            "checks": p["checks"], "canPay": p["status"] == "ACCEPTED", "members": members,
            "nominee": {"name": p["nominee_name"], "relationship": p["nominee_relationship"], "share": p["nominee_share"]},
            "address": p["address"], "pinCode": p["pin_code"], "total": int(p["total"])}


@router.post("", status_code=201)
def create_proposal(body: ProposalRequest, user: User = Depends(customer_only)):
    validate(body)
    today = config.today()
    with connect() as conn:
        quote = one_row(conn, "SELECT * FROM quotes WHERE quote_ref = %s AND customer_id = %s", (body.quote_ref, user.id))
        if not quote:
            raise ApiError(404, "Quote not found")
        if quote["valid_till"] < today:
            raise ApiError(400, "This quote has expired. Please get a new quote")

        members = [m.model_dump() | {"relationship": m.relationship.lower()} for m in body.members]
        result = underwriting.evaluate(members, quote["sum_insured"], today)

        if result["status"] != "DECLINED":
            quoted = Counter((m["relationship"], m["age"]) for m in quote["members"])
            declared = Counter((m["relationship"], age_on(m["dob"], today)) for m in members)
            if quoted != declared:
                raise ApiError(400, "The members or ages differ from the quote. Please get a new quote for these members")

        p = one_row(conn, "INSERT INTO proposals (quote_id, customer_id, status, reasons, checks, nominee_name, "
                          "nominee_relationship, nominee_share, address, pin_code) "
                          "VALUES (%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s,%s,%s,%s) RETURNING id",
                    (quote["id"], user.id, result["status"], json.dumps(result["reasons"]), json.dumps(result["checks"]),
                     body.nominee.name.strip(), body.nominee.relationship, body.nominee.share, body.address.strip(), body.pin_code))
        for m in members:
            conn.execute("INSERT INTO proposal_members (proposal_id, name, dob, relationship, has_condition, condition_details, "
                         "condition_since) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                         (p["id"], m["name"], m["dob"], m["relationship"], m["has_condition"],
                          m["condition_details"], m["condition_since"]))
        audit(conn, user.id, "PROPOSAL_" + result["status"], "proposal", p["id"], {"reasons": result["reasons"]})
        return get_one(conn, p["id"], user.id)


def get_one(conn, proposal_id: int, user_id: int) -> dict:
    p = one_row(conn, "SELECT pr.*, q.quote_ref, q.total FROM proposals pr JOIN quotes q ON q.id = pr.quote_id "
                      "WHERE pr.id = %s AND pr.customer_id = %s", (proposal_id, user_id))
    if not p:
        raise ApiError(404, "Proposal not found")
    return proposal_json(conn, p)


@router.get("/{proposal_id}")
def get_proposal(proposal_id: int, user: User = Depends(customer_only)):
    with connect() as conn:
        return get_one(conn, proposal_id, user.id)


"""Admin review queues: referred proposals (underwriting) and claim decisions."""
import json
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.db import all_rows, connect, one_row
from app.core.utils import ApiError, amt, audit, invalid
from app.gateway.auth import User, admin_only

router = APIRouter(prefix="/api/admin", tags=["admin reviews"])


class ProposalDecision(BaseModel):
    decision: str
    note: str


class ClaimDecision(BaseModel):
    decision: str
    amount: Decimal | None = None
    note: str | None = None


def page(limit, offset):
    return min(max(limit, 1), 200), max(offset, 0)


@router.get("/proposals")
def proposal_queue(status: str = "REFERRED", limit: int = 50, offset: int = 0, _: User = Depends(admin_only)):
    with connect() as conn:
        items = all_rows(conn, "SELECT pr.id, pr.status, pr.reasons, pr.checks, pr.created_at, pr.review_note, q.quote_ref, "
                               "q.sum_insured, q.total, pl.name AS plan_name, cp.full_name AS customer "
                               "FROM proposals pr JOIN quotes q ON q.id = pr.quote_id JOIN plans pl ON pl.id = q.plan_id "
                               "JOIN customer_profiles cp ON cp.user_id = pr.customer_id WHERE pr.status = %s "
                               "ORDER BY pr.created_at LIMIT %s OFFSET %s", (status.upper(), *page(limit, offset)))
        for item in items:
            item["total"] = amt(item["total"])
            item["members"] = all_rows(conn, "SELECT name, dob, relationship, has_condition, condition_details, condition_since "
                                             "FROM proposal_members WHERE proposal_id = %s ORDER BY id", (item["id"],))
    return {"items": items}


@router.post("/proposals/{proposal_id}/decision")
def decide_proposal(proposal_id: int, body: ProposalDecision, admin: User = Depends(admin_only)):
    decision = body.decision.upper()
    if decision not in ("ACCEPTED", "DECLINED"):
        raise invalid(decision="Use ACCEPTED or DECLINED")
    if not body.note.strip():
        raise invalid(note="Give the reason for the decision")
    with connect() as conn:
        pr = one_row(conn, "SELECT status, reasons FROM proposals WHERE id = %s FOR UPDATE", (proposal_id,))
        if not pr:
            raise ApiError(404, "Proposal not found")
        if pr["status"] != "REFERRED":
            raise ApiError(409, "Only a referred proposal can be reviewed")
        reasons = pr["reasons"] + [f"Underwriter {decision.lower()}: {body.note.strip()}"]
        conn.execute("UPDATE proposals SET status = %s, reasons = %s, review_note = %s, reviewed_by = %s, reviewed_at = now() "
                     "WHERE id = %s", (decision, json.dumps(reasons), body.note.strip(), admin.id, proposal_id))
        audit(conn, admin.id, "PROPOSAL_" + decision, "proposal", proposal_id, {"note": body.note})
    return {"id": proposal_id, "status": decision, "canPay": decision == "ACCEPTED"}


@router.get("/claims")
def claim_queue(status: str = "ELIGIBILITY_CHECK", limit: int = 50, offset: int = 0, _: User = Depends(admin_only)):
    with connect() as conn:
        items = all_rows(conn, "SELECT c.id, c.claim_no, c.status, c.hospital, c.admission_date, c.mode, c.cause, c.estimate, "
                               "c.consumables, c.eligibility, c.decision, c.approved_amount, c.decision_note, po.policy_no, "
                               "po.sum_insured, m.name AS member FROM claims c JOIN policies po ON po.id = c.policy_id "
                               "JOIN policy_members m ON m.id = c.member_id WHERE c.status = %s "
                               "ORDER BY c.intimated_at LIMIT %s OFFSET %s", (status.upper(), *page(limit, offset)))
    for item in items:
        item["estimate"], item["consumables"] = amt(item["estimate"]), amt(item["consumables"])
        item["approved_amount"] = amt(item["approved_amount"]) if item["approved_amount"] is not None else None
    return {"items": items}


@router.post("/claims/{claim_id}/decision")
def decide_claim(claim_id: int, body: ClaimDecision, admin: User = Depends(admin_only)):
    decision = body.decision.upper()
    note = (body.note or "").strip() or None
    if decision not in ("APPROVED", "REJECTED"):
        raise invalid(decision="Use APPROVED or REJECTED")
    if decision == "REJECTED" and not note:
        raise invalid(note="Give the reason for rejecting")
    with connect() as conn:
        c = one_row(conn, "SELECT c.status, po.sum_insured FROM claims c JOIN policies po ON po.id = c.policy_id "
                          "WHERE c.id = %s FOR UPDATE OF c", (claim_id,))
        if not c:
            raise ApiError(404, "Claim not found")
        if c["status"] != "ELIGIBILITY_CHECK":
            raise ApiError(409, "A claim can be decided only after its documents are complete and checked")
        amount = None
        if decision == "APPROVED":
            if body.amount is None or not 0 < body.amount <= c["sum_insured"]:
                raise invalid(amount="Enter an approved amount between 1 and the sum insured")
            amount = body.amount
        conn.execute("UPDATE claims SET status = 'DECIDED', decision = %s, approved_amount = %s, decision_note = %s, "
                     "decided_by = %s, decided_at = now() WHERE id = %s", (decision, amount, note, admin.id, claim_id))
        audit(conn, admin.id, "CLAIM_" + decision, "claim", claim_id, {"amount": amount, "note": note})
    return {"id": claim_id, "status": "DECIDED", "decision": decision, "approvedAmount": amt(amount) if amount else None}

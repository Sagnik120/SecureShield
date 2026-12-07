"""Module F: My policies, free-look cancellation, renewal information."""
from fastapi import APIRouter, Depends

from app.core import config
from app.core.db import all_rows, connect, one_row
from app.core.utils import ApiError, amt, audit
from app.gateway.auth import User, customer_only
from app.services.rating import config_value
from app.rules.claims import free_look_refund

router = APIRouter(prefix="/api/policies", tags=["policies"])

SQL = ("SELECT po.*, p.name AS plan_name, i.name AS insurer FROM policies po JOIN plans p ON p.id = po.plan_id "
       "JOIN insurers i ON i.id = p.insurer_id")


def status_of(po: dict, today) -> str:
    if po["status"] == "CANCELLED":
        return "Cancelled"
    if today < po["start_date"]:
        return "Starts on " + po["start_date"].strftime("%d %b %Y")
    return "Active" if today <= po["end_date"] else "Expired"


def policy_json(conn, po: dict) -> dict:
    today = config.today()
    grace = int(config_value(conn, "grace_days"))
    days_left = (po["end_date"] - today).days
    members = all_rows(conn, "SELECT id, name, dob, relationship FROM policy_members WHERE policy_id = %s ORDER BY id", (po["id"],))
    return {
        "id": po["id"], "policyNo": po["policy_no"], "planId": po["plan_id"], "planName": po["plan_name"],
        "insurer": po["insurer"], "sumInsured": po["sum_insured"], "startDate": po["start_date"], "endDate": po["end_date"],
        "premiumPaid": amt(po["premium_paid"]), "status": status_of(po, today), "freeLookEnd": po["free_look_end"],
        "canCancel": po["status"] != "CANCELLED" and today <= po["free_look_end"],
        "wordingVersion": po["wording_version"], "nominee": po["nominee"], "members": members,
        "refundAmount": amt(po["refund_amount"]) if po["refund_amount"] is not None else None,
        "renewal": {"daysUntilRenewal": max(days_left, 0), "dueSoon": 0 <= days_left <= 30,
                    "inGracePeriod": -grace <= days_left < 0, "graceDays": grace,
                    "canRenew": po["status"] != "CANCELLED" and -grace <= days_left <= 60},
    }


@router.get("")
def my_policies(user: User = Depends(customer_only)):
    with connect() as conn:
        rows = all_rows(conn, SQL + " WHERE po.customer_id = %s ORDER BY po.start_date DESC", (user.id,))
        return {"policies": [policy_json(conn, r) for r in rows]}


def owned(conn, policy_id: int, user_id: int, lock: bool = False) -> dict:
    po = one_row(conn, SQL + " WHERE po.id = %s AND po.customer_id = %s" + (" FOR UPDATE OF po" if lock else ""),
                 (policy_id, user_id))
    if not po:  # another customer's policy looks exactly like a missing one
        raise ApiError(404, "Policy not found")
    return po


@router.get("/{policy_id}")
def get_policy(policy_id: int, user: User = Depends(customer_only)):
    with connect() as conn:
        return policy_json(conn, owned(conn, policy_id, user.id))


@router.post("/{policy_id}/cancel")
def cancel(policy_id: int, user: User = Depends(customer_only)):
    today = config.today()
    with connect() as conn:
        po = owned(conn, policy_id, user.id, lock=True)
        if po["status"] == "CANCELLED":
            raise ApiError(409, "This policy is already cancelled")
        if today > po["free_look_end"]:
            raise ApiError(409, "The 30-day free-look period has ended")
        has_claim = one_row(conn, "SELECT 1 FROM claims WHERE policy_id = %s", (policy_id,)) is not None
        refund = free_look_refund(po["premium_paid"], po["start_date"], po["end_date"], today, has_claim)
        conn.execute("UPDATE policies SET status = 'CANCELLED', refund_amount = %s, cancelled_at = now() WHERE id = %s",
                     (refund, policy_id))
        audit(conn, user.id, "POLICY_CANCELLED", "policy", policy_id, {"refund": str(refund)})
        po = owned(conn, policy_id, user.id)
        return policy_json(conn, po) | {"message": "No refund: a claim was made on this policy" if has_claim
                                        else "Refund of the premium minus the risk premium for the days in force"}

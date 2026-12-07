"""Module E: sandbox payment. Idempotent; the policy is issued in the same transaction, only on success."""
import json
from datetime import timedelta

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel

from app.core import config
from app.core.db import all_rows, connect, one_row
from app.core.utils import ApiError, amt, audit
from app.gateway.auth import User, customer_only
from app.services.rating import config_value
from app.rules.dates import policy_period

router = APIRouter(prefix="/api/payments", tags=["payments"])

FAIL_CARD = "4000000000000002"


class PaymentRequest(BaseModel):
    proposal_id: int
    method: str  # UPI | CARD | NETBANKING
    upi_id: str | None = None
    card_number: str | None = None
    bank: str | None = None
    idempotency_key: str | None = None


def sandbox_result(body: PaymentRequest) -> str | None:
    """Returns a failure reason, or None for success. No real money ever moves."""
    if body.method == "UPI":
        if not body.upi_id or "@" not in body.upi_id:
            raise ApiError(400, "Validation failed", {"upi_id": "Enter a UPI ID such as name@okbank"})
        return "The sandbox bank declined this UPI payment" if body.upi_id.lower().startswith("fail") else None
    if body.method == "CARD":
        digits = (body.card_number or "").replace(" ", "")
        if not (digits.isdigit() and 12 <= len(digits) <= 19):
            raise ApiError(400, "Validation failed", {"card_number": "Enter a valid card number"})
        return "The sandbox declined this card" if digits == FAIL_CARD else None
    if body.method == "NETBANKING":
        return "The sandbox bank declined this payment" if (body.bank or "").upper() == "FAIL" else None
    raise ApiError(400, "Validation failed", {"method": "Use UPI, CARD or NETBANKING"})


def wording_in_force(conn, plan_id: str, on) -> str:
    row = one_row(conn, "SELECT version FROM wording_rules WHERE plan_id = %s AND effective_date <= %s "
                        "AND (superseded_on IS NULL OR superseded_on >= %s) ORDER BY effective_date DESC LIMIT 1",
                  (plan_id, on, on))
    return row["version"] if row else "N/A"


def payment_json(conn, pay: dict) -> dict:
    out = {"paymentId": pay["id"], "status": pay["status"], "amount": amt(pay["amount"]), "method": pay["method"],
           "failureReason": pay["failure_reason"], "policy": None}
    if pay["policy_id"]:
        pol = one_row(conn, "SELECT policy_no, start_date, end_date, free_look_end, wording_version, premium_paid "
                            "FROM policies WHERE id = %s", (pay["policy_id"],))
        out["policy"] = {"id": pay["policy_id"], "policyNo": pol["policy_no"], "startDate": pol["start_date"],
                         "endDate": pol["end_date"], "freeLookEnd": pol["free_look_end"],
                         "wordingVersion": pol["wording_version"], "premiumPaid": amt(pol["premium_paid"])}
    if pay["status"] == "FAILED":
        out["message"] = "No policy was issued. You can try again."
    return out


@router.post("")
def pay(body: PaymentRequest, user: User = Depends(customer_only),
        idempotency_key: str | None = Header(default=None)):
    key = (idempotency_key or body.idempotency_key or "").strip()
    if not 8 <= len(key) <= 100:
        raise ApiError(400, "Validation failed", {"idempotency_key": "Send a unique Idempotency-Key (8 to 100 characters)"})
    body.method = body.method.upper()
    failure = sandbox_result(body)

    with connect() as conn:
        kyc = one_row(conn, "SELECT kyc_status FROM customer_profiles WHERE user_id = %s", (user.id,))
        if not kyc or kyc["kyc_status"] != "VERIFIED":
            raise ApiError(409, "Your KYC must be verified by SecureShield before you can pay")
        existing = one_row(conn, "SELECT * FROM payments WHERE idempotency_key = %s", (key,))
        if existing:
            if existing["customer_id"] != user.id:
                raise ApiError(404, "Payment not found")
            return payment_json(conn, existing)

        prop = one_row(conn, "SELECT pr.*, q.total, q.plan_id, q.sum_insured FROM proposals pr JOIN quotes q ON q.id = pr.quote_id "
                             "WHERE pr.id = %s AND pr.customer_id = %s FOR UPDATE OF pr", (body.proposal_id, user.id))
        if not prop:
            raise ApiError(404, "Proposal not found")
        if prop["status"] != "ACCEPTED":
            raise ApiError(409, f"This proposal was {prop['status'].lower()} by underwriting and cannot be paid")
        again = one_row(conn, "SELECT * FROM payments WHERE idempotency_key = %s", (key,))
        if again and again["customer_id"] == user.id:  # a concurrent request with the same key finished first
            return payment_json(conn, again)
        paid = one_row(conn, "SELECT * FROM payments WHERE proposal_id = %s AND status = 'SUCCESS'", (prop["id"],))
        if paid:
            return payment_json(conn, paid)

        amount = prop["total"]  # from the server-side quote, never from the client
        if failure:
            pay_row = one_row(conn, "INSERT INTO payments (proposal_id, customer_id, method, amount, status, failure_reason, "
                                    "idempotency_key) VALUES (%s,%s,%s,%s,'FAILED',%s,%s) RETURNING *",
                              (prop["id"], user.id, body.method, amount, failure, key))
            audit(conn, user.id, "PAYMENT_FAILED", "payment", pay_row["id"])
            return payment_json(conn, pay_row)

        policy_id = issue_policy(conn, prop, user.id)
        pay_row = one_row(conn, "INSERT INTO payments (proposal_id, customer_id, method, amount, status, idempotency_key, "
                                "policy_id) VALUES (%s,%s,%s,%s,'SUCCESS',%s,%s) RETURNING *",
                          (prop["id"], user.id, body.method, amount, key, policy_id))
        audit(conn, user.id, "PAYMENT_SUCCESS", "payment", pay_row["id"], {"policy_id": policy_id})
        return payment_json(conn, pay_row)


def issue_policy(conn, prop: dict, user_id: int) -> int:
    today = config.today()
    start = today + timedelta(days=1)
    free_look_days = int(config_value(conn, "free_look_days"))
    seq = one_row(conn, "SELECT nextval('policy_no_seq') AS n")["n"]
    policy_no = f"POL-HF-{start:%y}-{seq:06d}"
    pol = one_row(conn, "INSERT INTO policies (policy_no, plan_id, customer_id, proposal_id, sum_insured, start_date, end_date, "
                        "premium_paid, free_look_end, wording_version, nominee) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                  (policy_no, prop["plan_id"], user_id, prop["id"], prop["sum_insured"], start, policy_period(start),
                   prop["total"], start + timedelta(days=free_look_days - 1), wording_in_force(conn, prop["plan_id"], start),
                   json.dumps({"name": prop["nominee_name"], "relationship": prop["nominee_relationship"],
                               "share": prop["nominee_share"]})))
    for m in all_rows(conn, "SELECT * FROM proposal_members WHERE proposal_id = %s ORDER BY id", (prop["id"],)):
        conn.execute("INSERT INTO policy_members (policy_id, name, dob, relationship, declared_condition) VALUES (%s,%s,%s,%s,%s)",
                     (pol["id"], m["name"], m["dob"], m["relationship"], m["condition_details"] if m["has_condition"] else None))
    audit(conn, user_id, "POLICY_ISSUED", "policy", pol["id"], {"policy_no": policy_no})
    return pol["id"]


@router.get("/{payment_id}/receipt")
def receipt(payment_id: int, user: User = Depends(customer_only)):
    with connect() as conn:
        p = one_row(conn, "SELECT * FROM payments WHERE id = %s AND customer_id = %s", (payment_id, user.id))
        if not p:
            raise ApiError(404, "Payment not found")
        out = payment_json(conn, p)
    return out | {"paidAt": p["created_at"], "sandbox": True}

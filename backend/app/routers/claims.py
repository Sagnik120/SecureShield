"""Module G: raise a claim, upload documents, claim tracker. Eligibility is prepared in code; a person decides."""
import json
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel

from app.core import config
from app.core.db import all_rows, connect, one_row
from app.core.utils import ApiError, amt, audit
from app.gateway.auth import User, customer_only
from app.rules import claims as claim_rules

router = APIRouter(prefix="/api/claims", tags=["claims"])

DOC_LABELS = {"ID_CARD": "Health card or ID", "DOCTORS_ADVICE": "Doctor's advice",
              "COST_ESTIMATE": "Cost estimate", "DISCHARGE_SUMMARY": "Discharge summary"}
REQUIRED_NOW = ("ID_CARD", "DOCTORS_ADVICE", "COST_ESTIMATE")  # discharge summary follows after discharge
MAX_BYTES = 5 * 1024 * 1024
ALLOWED_TYPES = {"application/pdf", "image/jpeg", "image/png"}


class ClaimRequest(BaseModel):
    policy_id: int
    member_id: int
    hospital: str
    admission_date: date
    mode: str  # CASHLESS | REIMBURSEMENT
    cause: str = "ILLNESS"  # ILLNESS | ACCIDENT
    estimate: Decimal
    consumables: Decimal = Decimal("0")
    related_to_declared_condition: bool = False


def tracker(c: dict) -> list[dict]:
    def step(name, at, done):
        return {"step": name, "status": "DONE" if done else "PENDING", "date": at}
    order = ["INTIMATED", "DOCUMENTS_COMPLETE", "ELIGIBILITY_CHECK", "DECIDED"]
    reached = order.index(c["status"])
    return [step("Intimated", c["intimated_at"], True),
            step("Documents complete", c["docs_complete_at"], reached >= 1),
            step("Eligibility check", c["eligibility_at"], reached >= 2),
            step("Decision", c["decided_at"], reached >= 3) | {"note": "A claims officer decides"}]


def claim_json(conn, c: dict) -> dict:
    docs = all_rows(conn, "SELECT doc_type, status, file_name, uploaded_at FROM claim_documents WHERE claim_id = %s ORDER BY id",
                    (c["id"],))
    return {
        "id": c["id"], "claimNo": c["claim_no"], "policyId": c["policy_id"], "policyNo": c["policy_no"],
        "planName": c["plan_name"], "member": c["member_name"], "hospital": c["hospital"],
        "admissionDate": c["admission_date"], "mode": c["mode"], "cause": c["cause"], "estimate": amt(c["estimate"]),
        "status": c["status"], "decision": c["decision"], "decisionNote": c["decision_note"],
        "approvedAmount": amt(c["approved_amount"]) if c["approved_amount"] is not None else None,
        "tracker": tracker(c), "eligibility": c["eligibility"],
        "documents": [{"type": d["doc_type"], "label": DOC_LABELS[d["doc_type"]], "status": d["status"],
                       "fileName": d["file_name"], "uploadedAt": d["uploaded_at"],
                       "note": "Due after discharge" if d["doc_type"] == "DISCHARGE_SUMMARY" and d["status"] == "DUE"
                               and c["mode"] == "CASHLESS" else None} for d in docs],
    }


SQL = ("SELECT c.*, po.policy_no, p.name AS plan_name, m.name AS member_name FROM claims c "
       "JOIN policies po ON po.id = c.policy_id JOIN plans p ON p.id = po.plan_id "
       "JOIN policy_members m ON m.id = c.member_id")


def owned(conn, claim_id: int, user_id: int) -> dict:
    c = one_row(conn, SQL + " WHERE c.id = %s AND c.customer_id = %s", (claim_id, user_id))
    if not c:
        raise ApiError(404, "Claim not found")
    return c


@router.post("", status_code=201)
def raise_claim(body: ClaimRequest, user: User = Depends(customer_only)):
    errors = {}
    mode, cause = body.mode.upper(), body.cause.upper()
    if mode not in ("CASHLESS", "REIMBURSEMENT"):
        errors["mode"] = "Choose cashless or reimbursement"
    if cause not in ("ILLNESS", "ACCIDENT"):
        errors["cause"] = "Choose illness or accident"
    if len(body.hospital.strip()) < 3:
        errors["hospital"] = "Enter the hospital name"
    if body.estimate <= 0:
        errors["estimate"] = "Enter the estimated amount"
    if body.consumables < 0 or body.consumables > body.estimate:
        errors["consumables"] = "Consumables must be between 0 and the estimate"
    if body.admission_date > config.today():
        errors["admission_date"] = "Admission date cannot be in the future"
    if errors:
        raise ApiError(400, "Validation failed", errors)

    today = config.today()
    with connect() as conn:
        po = one_row(conn, "SELECT * FROM policies WHERE id = %s AND customer_id = %s", (body.policy_id, user.id))
        if not po:
            raise ApiError(404, "Policy not found")
        if po["status"] == "CANCELLED" or not (po["start_date"] <= today <= po["end_date"]):
            raise ApiError(409, "A claim can only be raised on an active policy")
        if not one_row(conn, "SELECT 1 FROM policy_members WHERE id = %s AND policy_id = %s", (body.member_id, po["id"])):
            raise ApiError(400, "Validation failed", {"member_id": "This person is not insured on the policy"})
        seq = one_row(conn, "SELECT nextval('claim_no_seq') AS n")["n"]
        claim_no = f"CL-{today:%y}-{seq:04d}"
        c = one_row(conn, "INSERT INTO claims (claim_no, policy_id, member_id, customer_id, hospital, admission_date, mode, cause, "
                          "related_to_declared_condition, estimate, consumables) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                    (claim_no, po["id"], body.member_id, user.id, body.hospital.strip(), body.admission_date, mode, cause,
                     body.related_to_declared_condition, body.estimate, body.consumables))
        for doc in DOC_LABELS:
            conn.execute("INSERT INTO claim_documents (claim_id, doc_type) VALUES (%s, %s)", (c["id"], doc))
        audit(conn, user.id, "CLAIM_INTIMATED", "claim", c["id"], {"claim_no": claim_no})
        return claim_json(conn, owned(conn, c["id"], user.id))


@router.get("")
def my_claims(user: User = Depends(customer_only)):
    with connect() as conn:
        rows = all_rows(conn, SQL + " WHERE c.customer_id = %s ORDER BY c.id DESC LIMIT 50", (user.id,))
        return {"claims": [claim_json(conn, r) for r in rows]}


@router.get("/{claim_id}")
def get_claim(claim_id: int, user: User = Depends(customer_only)):
    with connect() as conn:
        return claim_json(conn, owned(conn, claim_id, user.id))


@router.post("/{claim_id}/documents")
def upload_document(claim_id: int, doc_type: str = Form(...), file: UploadFile = File(...),
                    user: User = Depends(customer_only)):
    doc_type = doc_type.upper()
    if doc_type not in DOC_LABELS:
        raise ApiError(400, "Validation failed", {"doc_type": "Use ID_CARD, DOCTORS_ADVICE, COST_ESTIMATE or DISCHARGE_SUMMARY"})
    if file.content_type not in ALLOWED_TYPES:
        raise ApiError(400, "Validation failed", {"file": "Upload a PDF, JPG or PNG"})
    content = file.file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ApiError(400, "Validation failed", {"file": "The file must be 5 MB or smaller"})

    with connect() as conn:
        c = owned(conn, claim_id, user.id)
        conn.execute("UPDATE claim_documents SET status = 'RECEIVED', file_name = %s, content_type = %s, content = %s, "
                     "uploaded_at = now() WHERE claim_id = %s AND doc_type = %s",
                     ((file.filename or "document")[:200], file.content_type, content, claim_id, doc_type))
        received = {r["doc_type"] for r in all_rows(conn, "SELECT doc_type FROM claim_documents WHERE claim_id = %s "
                                                          "AND status = 'RECEIVED'", (claim_id,))}
        if c["status"] == "INTIMATED" and set(REQUIRED_NOW) <= received:
            run_eligibility(conn, c)
        audit(conn, user.id, "CLAIM_DOCUMENT", "claim", claim_id, {"doc_type": doc_type})
        return claim_json(conn, owned(conn, claim_id, user.id))


def run_eligibility(conn, c: dict) -> None:
    po = one_row(conn, "SELECT * FROM policies WHERE id = %s", (c["policy_id"],))
    wording = one_row(conn, "SELECT * FROM wording_rules WHERE plan_id = %s AND version = %s", (po["plan_id"], po["wording_version"])) \
        or {"version": po["wording_version"], "ped_waiting_months": 36, "initial_waiting_days": 30}
    result = claim_rules.eligibility(po, c, wording)
    conn.execute("UPDATE claims SET status = 'ELIGIBILITY_CHECK', docs_complete_at = now(), eligibility_at = now(), "
                 "eligibility = %s WHERE id = %s", (json.dumps(result), c["id"]))

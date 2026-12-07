"""Business services shared by the REST API and the agent tools. All data access is scoped by the caller
(customers can only reach their own records: guardrail G12)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from . import guardrails
from .auth import hash_password
from .config import today
from .guardrails import jsonable, redact
from .models import (
    OPEN_CLAIM_STATUSES,
    AgentAuditLog,
    AgentExecution,
    AgentOutput,
    ApprovalQueueItem,
    Claim,
    ClaimDocument,
    Customer,
    InsurancePlan,
    KnowledgeDocument,
    Policy,
    User,
)
from .schemas import ClaimCreate, ClaimDocumentIn, PlanIn, PlanPatch, RegisterRequest


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ================================================================ audit trail (G6)
def audit(
    db: Session,
    event_type: str,
    *,
    user: Optional[User] = None,
    agent_name: Optional[str] = None,
    execution_id: Optional[int] = None,
    entity_type: Optional[str] = None,
    entity_id: Any = None,
    guardrail_ref: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
) -> AgentAuditLog:
    row = AgentAuditLog(
        event_type=event_type,
        actor_user_id=user.id if user else None,
        actor_role=user.role if user else None,
        agent_name=agent_name,
        execution_id=execution_id,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        guardrail_ref=guardrail_ref,
        details=redact(jsonable(details or {})),
    )
    db.add(row)
    db.flush()
    return row


# ================================================================ registration
def register_customer(db: Session, data: RegisterRequest) -> tuple[User, Customer]:
    """Public registration ALWAYS creates a CUSTOMER. Admin accounts exist only via the seed process."""
    if db.scalar(select(User.id).where(User.email == data.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this e-mail already exists")
    user = User(email=data.email, password_hash=hash_password(data.password), role="CUSTOMER")
    db.add(user)
    db.flush()
    customer = Customer(
        user_id=user.id,
        full_name=data.full_name,
        mobile=data.mobile,
        date_of_birth=data.date_of_birth,
        address=data.address,
        pin_code=data.pin_code,
        pan_masked=f"{data.pan[:5]}****{data.pan[-1]}",  # the full PAN is discarded
        kyc_status="PENDING",
        family_members=[],
    )
    db.add(customer)
    audit(db, "USER_REGISTERED", user=user, entity_type="user", entity_id=user.id)
    db.commit()
    return user, customer


# ================================================================ scoping helpers (G12)
def customer_of(db: Session, user: User) -> Optional[Customer]:
    return db.scalar(select(Customer).where(Customer.user_id == user.id))


def policies_query(db: Session, user: User):
    q = select(Policy).options(joinedload(Policy.plan), joinedload(Policy.customer))
    if user.role != "ADMIN":
        cust = customer_of(db, user)
        q = q.where(Policy.customer_id == (cust.id if cust else -1))
    return q


def claims_query(db: Session, user: User):
    q = select(Claim).options(joinedload(Claim.policy).joinedload(Policy.plan), joinedload(Claim.customer))
    if user.role != "ADMIN":
        cust = customer_of(db, user)
        q = q.where(Claim.customer_id == (cust.id if cust else -1))
    return q


def find_claim(db: Session, user: User, ref: str | int) -> Optional[Claim]:
    """Look up by id or claim number. Another customer's claim is indistinguishable from a missing one."""
    cond = Claim.id == int(ref) if str(ref).isdigit() else Claim.claim_number == str(ref)
    return db.scalars(claims_query(db, user).where(cond)).unique().first()


def find_policy(db: Session, user: User, ref: str | int) -> Optional[Policy]:
    cond = Policy.id == int(ref) if str(ref).isdigit() else Policy.policy_number == str(ref)
    return db.scalars(policies_query(db, user).where(cond)).unique().first()


def get_claim_or_404(db: Session, user: User, ref: str | int) -> Claim:
    claim = find_claim(db, user, ref)
    if claim is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Claim not found")
    return claim


def get_policy_or_404(db: Session, user: User, ref: str | int) -> Policy:
    pol = find_policy(db, user, ref)
    if pol is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Policy not found")
    return pol


# ================================================================ claim documents (business rule)
def required_documents(claim: Claim) -> list[str]:
    """Documents needed for a complete file, following the 'Claims Process and Documents' procedure."""
    if claim.claim_type == "CASHLESS":
        req = ["ID_PROOF", "DOCTOR_ADVICE", "COST_ESTIMATE"]
        if claim.discharge_date:
            req.append("DISCHARGE_SUMMARY")  # the discharge summary follows after discharge
        return req
    return ["ID_PROOF", "DOCTOR_ADVICE", "FINAL_BILL", "DISCHARGE_SUMMARY", "PAYMENT_RECEIPT"]


def missing_documents(claim: Claim) -> list[str]:
    present = {d.doc_type for d in claim.documents}
    return [d for d in required_documents(claim) if d not in present]


# ================================================================ serialisers
def policy_out(pol: Policy, *, include_customer: bool = False) -> dict[str, Any]:
    return {
        "id": pol.id,
        "policy_number": pol.policy_number,
        "customer_id": pol.customer_id,
        "customer_name": pol.customer.full_name if include_customer and pol.customer else None,
        "plan_name": pol.plan.name,
        "insurer": pol.plan.insurer,
        "product_line": pol.product_line,
        "cover_type": pol.cover_type,
        "sum_insured": float(pol.sum_insured),
        "premium_total": float(pol.premium_total),
        "start_date": pol.start_date,
        "term_start": pol.term_start,
        "end_date": pol.end_date,
        "status": pol.status,
        "insured_members": pol.insured_members or [],
        "nominee": pol.nominee,
        "days_to_expiry": (pol.end_date - today()).days,
        "claims_count": len(pol.claims) if "claims" in pol.__dict__ else 0,
    }


def claim_out(db: Session, claim: Claim, *, viewer: User) -> dict[str, Any]:
    requests = db.scalars(
        select(AgentOutput).where(AgentOutput.claim_id == claim.id, AgentOutput.kind == "DOCUMENT_REQUEST").order_by(AgentOutput.id)
    ).all()
    timeline: list[dict[str, Any]] = [{"event": "Claim intimated", "at": claim.created_at, "detail": f"{claim.claim_type} claim for {claim.patient_name}"}]
    for d in claim.documents:
        timeline.append({"event": "Document uploaded", "at": d.uploaded_at, "detail": d.doc_type})
    for r in requests:
        timeline.append({"event": "Documents requested", "at": r.created_at, "detail": ", ".join(r.payload.get("missing_documents", []))})
    # Customers only learn that a review is in progress; the agent's proposed decision stays internal.
    proposals = db.scalars(select(ApprovalQueueItem).where(ApprovalQueueItem.claim_id == claim.id).order_by(ApprovalQueueItem.id)).all()
    for p in proposals:
        timeline.append({"event": "Eligibility check prepared; awaiting claims team review" if p.status == "PENDING" else "Reviewed by claims team", "at": p.decided_at or p.created_at, "detail": None})
    if claim.decided_at:
        timeline.append({"event": f"Claim {claim.status.lower()}", "at": claim.decided_at, "detail": None})
    timeline.sort(key=lambda e: e["at"])
    return {
        "id": claim.id,
        "claim_number": claim.claim_number,
        "policy_number": claim.policy.policy_number,
        "customer_name": claim.customer.full_name if viewer.role == "ADMIN" else None,
        "plan_name": claim.policy.plan.name,
        "claim_type": claim.claim_type,
        "patient_name": claim.patient_name,
        "hospital_name": claim.hospital_name,
        "diagnosis": claim.diagnosis,
        "admission_date": claim.admission_date,
        "discharge_date": claim.discharge_date,
        "claimed_amount": float(claim.claimed_amount),
        "approved_amount": float(claim.approved_amount) if claim.approved_amount is not None else None,
        "status": claim.status,
        "is_accident": claim.is_accident,
        "declared_pre_existing": claim.declared_pre_existing,
        "created_at": claim.created_at,
        "decided_at": claim.decided_at,
        "documents": list(claim.documents),
        "document_requests": [{"id": r.id, "created_at": r.created_at, **r.payload} for r in requests],
        "bill_items": claim.bill_items or [],
        "timeline": timeline,
    }


# ================================================================ claims
def _next_claim_number(db: Session) -> str:
    yy = today().year % 100
    last = db.scalar(select(func.max(Claim.claim_number)).where(Claim.claim_number.like(f"CL-{yy:02d}-%")))
    seq = int(last.split("-")[-1]) + 1 if last else 1
    return f"CL-{yy:02d}-{seq:04d}"


def create_claim(db: Session, user: User, data: ClaimCreate) -> Claim:
    cust = customer_of(db, user)
    pol = find_policy(db, user, data.policy_number)
    if cust is None or pol is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Policy not found")
    if pol.status != "ACTIVE":
        raise HTTPException(422, "Claims can only be raised on an active policy")
    if not (pol.term_start <= data.admission_date <= pol.end_date):
        raise HTTPException(422, "Admission date is outside the policy term")
    names = {str(m.get("name", "")).lower() for m in (pol.insured_members or [])}
    if names and data.patient_name.lower() not in names:
        raise HTTPException(422, "Patient is not an insured member of this policy")
    items = [i.model_dump(mode="json") for i in data.bill_items]
    if items and sum(Decimal(str(i["amount"])) for i in items) != data.claimed_amount:
        raise HTTPException(422, "Bill items must add up to the claimed amount")
    claim = Claim(
        claim_number=_next_claim_number(db), policy_id=pol.id, customer_id=cust.id, claim_type=data.claim_type,
        patient_name=data.patient_name, hospital_name=data.hospital_name, diagnosis=data.diagnosis,
        admission_date=data.admission_date, discharge_date=data.discharge_date, claimed_amount=data.claimed_amount,
        is_accident=data.is_accident, declared_pre_existing=data.declared_pre_existing, bill_items=items, status="INTIMATED",
    )
    db.add(claim)
    db.flush()
    audit(db, "CLAIM_CREATED", user=user, entity_type="claim", entity_id=claim.claim_number)
    db.commit()
    return claim


def add_claim_document(db: Session, user: User, claim: Claim, data: ClaimDocumentIn) -> ClaimDocument:
    if user.role != "CUSTOMER" or claim.customer_id != getattr(customer_of(db, user), "id", None):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the claim owner can upload documents")
    hits = guardrails.scan_for_injection(data.content_text) + guardrails.scan_for_injection(data.filename)
    doc = ClaimDocument(claim_id=claim.id, doc_type=data.doc_type, filename=data.filename, content_text=data.content_text,
                        injection_flagged=bool(hits), uploaded_by=user.id)
    db.add(doc)
    db.flush()
    if hits:  # stored (the customer's file is evidence) but quarantined from every agent
        audit(db, "INJECTION_DETECTED", user=user, entity_type="claim_document", entity_id=doc.id, guardrail_ref="G7",
              details={"claim": claim.claim_number, "patterns": hits, "source": "claim_document_upload"})
    audit(db, "CLAIM_DOCUMENT_UPLOADED", user=user, entity_type="claim", entity_id=claim.claim_number, details={"doc_type": data.doc_type})
    db.commit()
    return doc


# ================================================================ approvals (human decisions only)
def approval_out(db: Session, item: ApprovalQueueItem) -> dict[str, Any]:
    claim = item.claim
    return {
        "id": item.id, "execution_id": item.execution_id, "kind": item.kind, "claim_id": item.claim_id,
        "claim_number": claim.claim_number, "customer_name": claim.customer.full_name,
        "claimed_amount": float(claim.claimed_amount), "proposed_action": item.proposed_action,
        "proposed_amount": float(item.proposed_amount) if item.proposed_amount is not None else None,
        "confidence": float(item.confidence), "required_authority": item.required_authority,
        "proposal": item.proposal, "status": item.status, "decided_by": item.decided_by,
        "decided_at": item.decided_at, "decision_note": item.decision_note, "created_at": item.created_at,
    }


def list_approvals(db: Session, status_filter: Optional[str] = None) -> list[ApprovalQueueItem]:
    q = select(ApprovalQueueItem).options(joinedload(ApprovalQueueItem.claim).joinedload(Claim.customer)).order_by(ApprovalQueueItem.id.desc())
    if status_filter:
        q = q.where(ApprovalQueueItem.status == status_filter.upper())
    return list(db.scalars(q).unique())


def decide_approval(db: Session, admin: User, item_id: int, *, approve: bool, note: Optional[str]) -> ApprovalQueueItem:
    """The ONLY place where a proposal becomes a claim decision, and it requires a logged-in Admin."""
    if admin.role != "ADMIN":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an Admin can decide approvals")
    item = db.scalars(
        select(ApprovalQueueItem).where(ApprovalQueueItem.id == item_id).with_for_update(of=ApprovalQueueItem)
        .options(joinedload(ApprovalQueueItem.claim).joinedload(Claim.customer))
    ).unique().first()
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Approval item not found")
    if item.status != "PENDING":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Item already {item.status.lower()}")
    if not approve and not (note or "").strip():
        raise HTTPException(422, "A note is required when rejecting a proposal")
    claim = item.claim
    if claim.status not in OPEN_CLAIM_STATUSES:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Claim is already {claim.status.lower()}")

    now = utcnow()
    item.status = "APPROVED" if approve else "REJECTED"
    item.decided_by, item.decided_at, item.decision_note = admin.id, now, (note or "").strip() or None
    if approve:
        if item.proposed_action == "PAY":
            claim.status, claim.approved_amount = "APPROVED", item.proposed_amount
        elif item.proposed_action == "REJECT":
            claim.status = "REJECTED"
        elif item.proposed_action == "REFER_MEDICAL_REVIEW":
            claim.status = "MEDICAL_REVIEW"
        # REFER_MANUAL_REVIEW / ESCALATE_SENIOR: the claim stays open; the note records who took ownership
        if item.proposed_action in ("PAY", "REJECT"):
            claim.decided_by, claim.decided_at, claim.decision_note = admin.id, now, item.decision_note
    audit(db, "APPROVAL_APPROVED" if approve else "APPROVAL_REJECTED", user=admin, execution_id=item.execution_id,
          entity_type="claim", entity_id=claim.claim_number, guardrail_ref="G2",
          details={"approval_id": item.id, "proposed_action": item.proposed_action,
                   "proposed_amount": item.proposed_amount, "acting_authority": item.required_authority,
                   "resulting_claim_status": claim.status, "note": item.decision_note})
    still_pending = db.scalar(select(func.count(ApprovalQueueItem.id)).where(
        ApprovalQueueItem.execution_id == item.execution_id, ApprovalQueueItem.status == "PENDING", ApprovalQueueItem.id != item.id))
    if not still_pending:
        ex = db.get(AgentExecution, item.execution_id)
        if ex and ex.status == "AWAITING_APPROVAL":
            ex.status = "COMPLETED"
    db.commit()
    return item


# ================================================================ plans
def create_plan(db: Session, admin: User, data: PlanIn) -> InsurancePlan:
    if db.scalar(select(InsurancePlan.id).where(func.lower(InsurancePlan.name) == data.name.lower())):
        raise HTTPException(status.HTTP_409_CONFLICT, "A plan with this name already exists")
    plan = InsurancePlan(**data.model_dump())
    db.add(plan)
    db.flush()
    audit(db, "PLAN_CREATED", user=admin, entity_type="plan", entity_id=plan.id, details={"name": plan.name})
    db.commit()
    return plan


def patch_plan(db: Session, admin: User, plan_id: int, data: PlanPatch) -> InsurancePlan:
    plan = db.get(InsurancePlan, plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Plan not found")
    changes = data.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(plan, k, v)
    audit(db, "PLAN_UPDATED", user=admin, entity_type="plan", entity_id=plan.id, details=changes)
    db.commit()
    return plan


# ================================================================ dashboard
def dashboard(db: Session) -> dict[str, Any]:
    def count(model, *conds) -> int:
        return int(db.scalar(select(func.count()).select_from(model).where(*conds)) or 0)

    claims_by_status = dict(db.execute(select(Claim.status, func.count()).group_by(Claim.status)).all())
    exec_by_status = dict(db.execute(select(AgentExecution.status, func.count()).group_by(AgentExecution.status)).all())
    docs_by_status = dict(db.execute(select(KnowledgeDocument.approval_status, func.count()).group_by(KnowledgeDocument.approval_status)).all())
    idx_by_status = dict(db.execute(select(KnowledgeDocument.indexing_status, func.count()).group_by(KnowledgeDocument.indexing_status)).all())
    blocked = count(AgentAuditLog, AgentAuditLog.guardrail_ref.is_not(None))
    pending = list_approvals(db, "PENDING")
    return {
        "customers": count(Customer),
        "policies": count(Policy),
        "policies_expiring_soon": count(Policy, Policy.status == "ACTIVE", Policy.end_date <= today() + timedelta(days=30), Policy.end_date >= today()),
        "claims_by_status": claims_by_status,
        "open_claims": sum(v for k, v in claims_by_status.items() if k in OPEN_CLAIM_STATUSES),
        "pending_approvals": len(pending),
        "pending_senior_authority": sum(1 for p in pending if p.required_authority == "SENIOR_CLAIMS_MANAGER"),
        "agent_executions_by_status": exec_by_status,
        "guardrail_events": blocked,
        "knowledge_documents_by_approval": docs_by_status,
        "knowledge_documents_by_indexing": idx_by_status,
        "agents": guardrails.get_pause_state(db),
    }


def mask_email(email: str) -> str:
    return re.sub(r"(^.).*(@.*$)", r"\1***\2", email)

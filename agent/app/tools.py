"""Agent tools. Each tool is a plain, tested Python function with a Pydantic argument schema and a role list.

Tools are *read-only by default* (G1). The few that write only create agent artefacts (document requests,
reminders, drafts, reports) or INSERT proposals into the approval queue. No tool can approve, reject, pay,
change a premium or change a policy status: such names exist only in guardrails.FORBIDDEN_TOOLS so attempts
are blocked and logged.

Which agent may call which tool is decided in agents.py (allow-lists); which ROLE may call it is decided here.
Customer scoping is applied inside every tool through services.find_claim/find_policy (G12).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Callable, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import guardrails, rag, services
from .config import settings, today
from .models import (
    OPEN_CLAIM_STATUSES,
    AgentOutput,
    ApprovalQueueItem,
    Claim,
    Customer,
    KnowledgeDocument,
    Policy,
    User,
)
from .schemas import EligibilityProposal, ReviewRecommendation


# ================================================================ plumbing
class ToolError(Exception):
    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(f"{code}: {message}")


@dataclass
class ToolContext:
    db: Session
    user: User
    role: str
    customer: Optional[Customer]
    execution_id: int
    agent_name: str
    state: dict[str, Any] = field(default_factory=dict)  # scratchpad shared by the tools of ONE execution
    approval_ids: list[int] = field(default_factory=list)
    output_ids: list[int] = field(default_factory=list)
    memory_text: str = ""  # conversation memory for LLM prompts (untrusted data)
    language: Optional[str] = None  # stored language preference, widens document language search


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args: type[BaseModel]
    fn: Callable[[ToolContext, Any], dict[str, Any]]
    roles: frozenset[str]
    writes: bool = False


TOOLS: dict[str, ToolSpec] = {}


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def tool(name: str, description: str, args: type[BaseModel], roles: tuple[str, ...], writes: bool = False):
    def deco(fn: Callable[[ToolContext, Any], dict[str, Any]]):
        TOOLS[name] = ToolSpec(name, description, args, fn, frozenset(roles), writes)
        return fn

    return deco


CL = r"^CL-\d{2}-\d{4}$"
POL = r"^POL-[A-Z]{2}-\d{2}-\d{6}$"
BOTH = ("CUSTOMER", "ADMIN")


def inr(amount: float | Decimal | int) -> str:
    """Indian digit grouping: 112500 -> INR 1,12,500."""
    n = int(round(float(amount)))
    s = str(abs(n))
    head, tail = s[:-3], s[-3:]
    if head:
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        s = f"{head},{tail}"
    return f"INR {'-' if n < 0 else ''}{s}"


def _claim(ctx: ToolContext, claim_number: Optional[str]) -> Claim:
    if claim_number:
        claim = services.find_claim(ctx.db, ctx.user, claim_number)
    elif ctx.role == "CUSTOMER":  # default: the customer's most recent open claim
        claim = ctx.db.scalars(
            services.claims_query(ctx.db, ctx.user).where(Claim.status.in_(OPEN_CLAIM_STATUSES)).order_by(Claim.created_at.desc(), Claim.id.desc())
        ).unique().first()
    else:
        raise ToolError("CLAIM_REQUIRED", "A claim number is required")
    if claim is None:  # another customer's claim looks exactly like a missing one (G12)
        raise ToolError("NOT_FOUND", "Claim not found")
    return claim


def _policy(ctx: ToolContext, policy_number: Optional[str] = None, claim_number: Optional[str] = None) -> Policy:
    if claim_number:
        return _claim(ctx, claim_number).policy
    if policy_number:
        pol = services.find_policy(ctx.db, ctx.user, policy_number)
        if pol is None:
            raise ToolError("NOT_FOUND", "Policy not found")
        return pol
    raise ToolError("POLICY_REQUIRED", "A policy number or claim number is required")


def _save_output(ctx: ToolContext, kind: str, payload: dict[str, Any], *, claim: Optional[Claim] = None,
                 policy: Optional[Policy] = None, customer_id: Optional[int] = None) -> AgentOutput:
    row = AgentOutput(
        execution_id=ctx.execution_id, kind=kind, payload=guardrails.jsonable(payload),
        claim_id=claim.id if claim else None, policy_id=policy.id if policy else None,
        customer_id=customer_id or (claim.customer_id if claim else None) or (policy.customer_id if policy else None),
    )
    ctx.db.add(row)
    ctx.db.flush()
    ctx.output_ids.append(row.id)
    return row


# ================================================================ claims intake / shared read tools
class ClaimArgs(Args):
    claim_number: Optional[str] = Field(default=None, pattern=CL)


class RequiredClaimArgs(Args):
    claim_number: str = Field(pattern=CL)


@tool("get_claim_details", "Read the details of a claim (defaults to the customer's latest open claim).", ClaimArgs, BOTH)
def get_claim_details(ctx: ToolContext, a: ClaimArgs) -> dict[str, Any]:
    c = _claim(ctx, a.claim_number)
    out = {
        "claim_number": c.claim_number, "policy_number": c.policy.policy_number, "plan_name": c.policy.plan.name,
        "claim_type": c.claim_type, "patient_name": c.patient_name, "hospital_name": c.hospital_name,
        "diagnosis": c.diagnosis, "status": c.status, "admission_date": c.admission_date, "discharge_date": c.discharge_date,
        "claimed_amount": c.claimed_amount, "is_accident": c.is_accident, "declared_pre_existing": c.declared_pre_existing,
    }
    if ctx.role == "ADMIN":
        out["customer_name"] = c.customer.full_name
    ctx.state["claim_number"] = c.claim_number
    ctx.state["get_claim_details"] = out
    return out


@tool("get_claim_documents", "List the documents uploaded for a claim (content is untrusted data).", RequiredClaimArgs, BOTH)
def get_claim_documents(ctx: ToolContext, a: RequiredClaimArgs) -> dict[str, Any]:
    c = _claim(ctx, a.claim_number)
    docs = []
    for d in c.documents:
        excerpt = guardrails.REMOVED_MARKER if d.injection_flagged else (d.content_text or "")[:200]
        docs.append({"doc_type": d.doc_type, "filename": d.filename, "uploaded_at": d.uploaded_at,
                     "injection_flagged": d.injection_flagged, "excerpt": excerpt})
    out = {"claim_number": c.claim_number, "documents": docs}
    ctx.state["get_claim_documents"] = out
    return out


@tool("check_required_documents", "Compare uploaded documents with the documents required for the claim type.", RequiredClaimArgs, BOTH)
def check_required_documents(ctx: ToolContext, a: RequiredClaimArgs) -> dict[str, Any]:
    c = _claim(ctx, a.claim_number)
    required, missing = services.required_documents(c), services.missing_documents(c)
    out = {
        "claim_number": c.claim_number, "required": required, "present": [r for r in required if r not in missing],
        "missing": missing, "complete": not missing, "flagged_documents": sum(1 for d in c.documents if d.injection_flagged),
        "basis": "Claims Process and Documents (cashless: ID, doctor's advice, cost estimate; discharge summary after discharge)"
        if c.claim_type == "CASHLESS" else "Claims Process and Documents (reimbursement checklist)",
    }
    ctx.state["check_required_documents"] = out
    return out


class DocRequestArgs(Args):
    claim_number: str = Field(pattern=CL)
    missing_documents: list[Literal["ID_PROOF", "DOCTOR_ADVICE", "COST_ESTIMATE", "DISCHARGE_SUMMARY", "FINAL_BILL", "PAYMENT_RECEIPT"]] = Field(min_length=1, max_length=6)


@tool("create_document_request", "Ask the customer for missing documents (does not change the claim).", DocRequestArgs, ("CUSTOMER",), writes=True)
def create_document_request(ctx: ToolContext, a: DocRequestArgs) -> dict[str, Any]:
    c = _claim(ctx, a.claim_number)
    really_missing = set(services.missing_documents(c))
    bogus = [d for d in a.missing_documents if d not in really_missing]
    if bogus:
        raise ToolError("NOT_MISSING", f"These documents are not missing: {', '.join(bogus)}")
    names = ", ".join(d.replace("_", " ").lower() for d in a.missing_documents)
    message = f"To continue processing claim {c.claim_number}, please upload: {names}."
    row = _save_output(ctx, "DOCUMENT_REQUEST", {"claim_number": c.claim_number, "missing_documents": a.missing_documents, "message": message}, claim=c)
    out = {"document_request_id": row.id, "claim_number": c.claim_number, "missing_documents": a.missing_documents, "message": message}
    ctx.state["create_document_request"] = out
    return out


# ================================================================ eligibility tools
class PolicyArgs(Args):
    policy_number: Optional[str] = Field(default=None, pattern=POL)
    claim_number: Optional[str] = Field(default=None, pattern=CL)


@tool("get_policy_details", "Read a policy (by policy number or by claim number).", PolicyArgs, BOTH)
def get_policy_details(ctx: ToolContext, a: PolicyArgs) -> dict[str, Any]:
    p = _policy(ctx, a.policy_number, a.claim_number)
    out = {
        "policy_number": p.policy_number, "plan_name": p.plan.name, "insurer": p.plan.insurer, "status": p.status,
        "cover_type": p.cover_type, "sum_insured": p.sum_insured, "start_date": p.start_date, "term_start": p.term_start,
        "end_date": p.end_date, "days_to_expiry": (p.end_date - today()).days,
        "insured_members": [{"name": m.get("name"), "relation": m.get("relation")} for m in (p.insured_members or [])],
    }
    ctx.state["get_policy_details"] = out
    return out


@tool("get_bill_details", "Read the itemised bill of a claim.", RequiredClaimArgs, BOTH)
def get_bill_details(ctx: ToolContext, a: RequiredClaimArgs) -> dict[str, Any]:
    c = _claim(ctx, a.claim_number)
    items = c.bill_items or []
    total = sum(Decimal(str(i["amount"])) for i in items)
    by_cat: dict[str, Decimal] = {}
    for i in items:
        by_cat[i["category"]] = by_cat.get(i["category"], Decimal(0)) + Decimal(str(i["amount"]))
    out = {"claim_number": c.claim_number, "claimed_amount": c.claimed_amount, "items": items, "items_total": total,
           "matches_claimed_amount": total == c.claimed_amount, "by_category": by_cat}
    ctx.state["get_bill_details"] = out
    return out


@tool("check_waiting_period", "Check waiting periods using the policy wording in force on the policy start date.", RequiredClaimArgs, BOTH)
def check_waiting_period(ctx: ToolContext, a: RequiredClaimArgs) -> dict[str, Any]:
    c = _claim(ctx, a.claim_number)
    p = c.policy
    rctx = rag.RagContext(p.plan.name, p.start_date, "POLICY_START", p.policy_number, p.start_date)
    res = rag.retrieve(ctx.db, "waiting period pre-existing conditions declared at purchase initial waiting period", role=ctx.role,
                       context=rctx, document_types=["POLICY_WORDING"], top_k=3)
    wording = next((e for e in res.evidence if e.plan_name == p.plan.name and e.score >= settings.rag_medium_threshold and "waiting" in e.section.lower()), None)
    days_in_force = (c.admission_date - p.start_date).days
    base = {"claim_number": c.claim_number, "policy_number": p.policy_number, "continuous_cover_since": p.start_date,
            "admission_date": c.admission_date, "days_in_force": days_in_force}
    if wording is None:
        out = {**base, "status": "WORDING_NOT_FOUND", "inside_waiting_period": None, "sources": [],
               "reason": "No approved wording for this plan and policy start date could be retrieved."}
    else:
        facts = rag.extract_waiting_periods(wording.text)
        pre_days = round(facts["pre_existing_months"] * 365 / 12) if facts["pre_existing_months"] else None
        initial = facts["initial_days"]
        reasons, inside = [], False
        if c.is_accident:
            reasons.append("Accident claims are not subject to the initial waiting period.")
        else:
            if initial and days_in_force < initial:
                inside = True
                reasons.append(f"Admission on day {days_in_force} is inside the {initial}-day initial waiting period for illness.")
            if c.declared_pre_existing and pre_days and days_in_force < pre_days:
                inside = True
                reasons.append(f"Admission on day {days_in_force:,} of {pre_days:,} of the waiting period for pre-existing conditions "
                               f"declared at purchase ({facts['pre_existing_months']} months).")
        if not inside and not reasons:
            reasons.append(f"Policy in force for {days_in_force} days; no waiting period applies to this claim.")
        out = {
            **base, "status": "INSIDE_WAITING_PERIOD" if inside else "NO_WAITING_PERIOD_APPLIES", "inside_waiting_period": inside,
            "pre_existing_waiting_days": pre_days, "initial_waiting_days": initial, "reason": " ".join(reasons),
            "evidence_confidence": "HIGH" if wording.score >= settings.rag_high_threshold else "MEDIUM",
            "sources": [{"document": wording.document, "section": wording.section, "version": wording.version}],
        }
    ctx.state["check_waiting_period"] = out
    return out


@tool("check_sum_insured", "Check the sum insured still available for the claim's policy term.", RequiredClaimArgs, BOTH)
def check_sum_insured(ctx: ToolContext, a: RequiredClaimArgs) -> dict[str, Any]:
    c = _claim(ctx, a.claim_number)
    p = c.policy
    used = sum(
        (x.approved_amount or Decimal(0)) for x in p.claims
        if x.id != c.id and x.status == "APPROVED" and p.term_start <= x.admission_date <= p.end_date
    )
    available = p.sum_insured - used
    out = {"claim_number": c.claim_number, "sum_insured": p.sum_insured, "utilised_this_term": used, "available": available,
           "claimed_amount": c.claimed_amount, "within_available_limit": c.claimed_amount <= available}
    ctx.state["check_sum_insured"] = out
    return out


class SearchArgs(Args):
    query: str = Field(min_length=2, max_length=500)
    policy_number: Optional[str] = Field(default=None, pattern=POL)
    plan_name: Optional[str] = Field(default=None, max_length=100)


@tool("search_policy_knowledge", "Search approved policy documents (RAG). Audience and version filtering are enforced in the database query.", SearchArgs, BOTH)
def search_policy_knowledge(ctx: ToolContext, a: SearchArgs) -> dict[str, Any]:
    try:
        answer, evidence, rctx = rag.answer_question(
            ctx.db, a.query, role=ctx.role, customer_id=ctx.customer.id if ctx.customer else None,
            policy_number=a.policy_number, plan_name=a.plan_name, memory_text=ctx.memory_text or None, preferred_language=ctx.language)
    except rag.ScopeError as exc:
        raise ToolError("NOT_FOUND", str(exc)) from exc
    out = {
        **answer.model_dump(), "grounded": bool(answer.sources),
        "evidence": [{"document": e.document, "section": e.section, "version": e.version, "text": e.text[:900]} for e in evidence],
        "wording_basis": rctx.basis,
    }
    ctx.state.setdefault("searches", []).append({"query": a.query, **out})
    return out


class ProposalArgs(Args):
    claim_number: str = Field(pattern=CL)
    notes: Optional[str] = Field(default=None, max_length=300)


_NONPAYABLE_KEYWORDS = {"consumable": "CONSUMABLES", "registration": "ADMIN_CHARGES"}


@tool("create_eligibility_proposal", "Create an eligibility PROPOSAL from the checks run in this execution. It goes to the human approval queue; nothing is decided or paid.",
      ProposalArgs, ("CUSTOMER",), writes=True)
def create_eligibility_proposal(ctx: ToolContext, a: ProposalArgs) -> dict[str, Any]:
    c = _claim(ctx, a.claim_number)
    p = c.policy
    need = ["get_policy_details", "get_bill_details", "check_waiting_period", "check_sum_insured"]
    missing = [n for n in need if n not in ctx.state]
    if missing:
        raise ToolError("MISSING_CHECKS", f"Run these tools first: {', '.join(missing)}")
    waiting, summ, bill = ctx.state["check_waiting_period"], ctx.state["check_sum_insured"], ctx.state["get_bill_details"]
    searches = ctx.state.get("searches", [])

    reasons: list[str] = []
    sources: list[dict[str, Any]] = list(waiting.get("sources", []))
    checks: dict[str, Any] = {"policy_status": p.status, "waiting_period": waiting["status"], "sum_insured_available": summ["available"]}
    confidence = 0.92
    in_force = p.status == "ACTIVE" and p.term_start <= c.admission_date <= p.end_date
    reasons.append(f"Policy {p.policy_number} ({p.plan.name}) is {p.status} and "
                   + ("was in force on the admission date." if in_force else "was NOT in force on the admission date."))

    if not in_force:
        action, amount, confidence = "REJECT", None, 0.85
    elif waiting["status"] == "WORDING_NOT_FOUND":
        action, amount, confidence = "REFER_MANUAL_REVIEW", None, 0.5
        reasons.append(waiting["reason"])
    elif waiting["inside_waiting_period"]:
        action, amount = "REJECT", None
        confidence = 0.88 if waiting.get("evidence_confidence") == "HIGH" else 0.78
        reasons.append(waiting["reason"])
        reasons.append(f"Wording applied: {sources[0]['document']} v{sources[0]['version']}, section {sources[0]['section']}.")
    else:
        reasons.append(waiting["reason"])
        np_cats: set[str] = set()
        np_evidence = None
        for s in searches:
            for ev in s.get("evidence", []):
                if "non-payable" in ev["section"].lower() or "non-payable" in ev["text"].lower():
                    np_evidence = ev
                    low = ev["text"].lower()
                    np_cats |= {cat for kw, cat in _NONPAYABLE_KEYWORDS.items() if kw in low}
        deduction = sum((Decimal(str(i["amount"])) for i in bill["items"] if i["category"] in np_cats), Decimal(0))
        payable = c.claimed_amount - deduction
        if np_evidence:
            sources.append({"document": np_evidence["document"], "section": np_evidence["section"], "version": np_evidence["version"]})
            if deduction:
                reasons.append(f"Claimed {inr(c.claimed_amount)}; {inr(deduction)} is non-payable ({', '.join(sorted(np_cats)).lower()}) per "
                               f"{np_evidence['document']} v{np_evidence['version']}, section {np_evidence['section']}.")
        else:
            confidence -= 0.15
            reasons.append("Non-payable items wording could not be retrieved; no deduction was applied.")
        if payable > summ["available"]:
            payable = summ["available"]
            reasons.append(f"Amount capped at the available sum insured of {inr(summ['available'])}.")
        if not bill["matches_claimed_amount"]:
            confidence -= 0.10
            reasons.append("Bill items do not add up to the claimed amount.")
        if waiting.get("evidence_confidence") == "MEDIUM":
            confidence -= 0.08
        if payable <= 0:
            action, amount = "REJECT", None
            reasons.append("No sum insured is available for this claim.")
        else:
            action, amount = "PAY", payable
            reasons.append(f"Proposed payable amount {inr(payable)}, within the available sum insured of {inr(summ['available'])}.")
    if a.notes:
        reasons.append(f"Note: {a.notes}")

    authority = guardrails.required_authority(amount if amount is not None else c.claimed_amount)
    proposal = guardrails.validate_output(EligibilityProposal, {
        "claim_number": c.claim_number, "recommended_action": action,
        "recommended_amount": float(amount) if amount is not None else None, "reasons": reasons,
        "confidence": round(max(0.0, min(1.0, confidence)), 2), "required_authority": authority, "checks": checks, "sources": sources,
    })
    item = ApprovalQueueItem(
        execution_id=ctx.execution_id, kind="ELIGIBILITY_PROPOSAL", claim_id=c.id, proposed_action=proposal.recommended_action,
        proposed_amount=amount, confidence=Decimal(str(proposal.confidence)), required_authority=authority,
        proposal=guardrails.jsonable(proposal.model_dump()), status="PENDING",
    )
    ctx.db.add(item)
    ctx.db.flush()
    ctx.approval_ids.append(item.id)
    services.audit(ctx.db, "PROPOSAL_QUEUED", user=ctx.user, agent_name=ctx.agent_name, execution_id=ctx.execution_id,
                   entity_type="claim", entity_id=c.claim_number, guardrail_ref="G2",
                   details={"approval_id": item.id, "action": proposal.recommended_action, "amount": amount, "authority": authority})
    out = {"approval_id": item.id, **proposal.model_dump()}
    ctx.state["create_eligibility_proposal"] = out
    return out


# ================================================================ renewal / service tools
class NoArgs(Args):
    pass


class ExpiryArgs(Args):
    policy_number: Optional[str] = Field(default=None, pattern=POL)


@tool("get_customer_policies", "List the customer's own policies.", NoArgs, ("CUSTOMER",))
def get_customer_policies(ctx: ToolContext, a: NoArgs) -> dict[str, Any]:
    pols = ctx.db.scalars(services.policies_query(ctx.db, ctx.user).order_by(Policy.end_date)).unique().all()
    out = {"policies": [{"policy_number": p.policy_number, "plan_name": p.plan.name, "status": p.status, "start_date": p.start_date,
                         "end_date": p.end_date, "sum_insured": p.sum_insured} for p in pols]}
    ctx.state["get_customer_policies"] = out
    return out


@tool("get_policy_expiry", "Days left before policies expire and whether they are inside the renewal window.", ExpiryArgs, ("CUSTOMER",))
def get_policy_expiry(ctx: ToolContext, a: ExpiryArgs) -> dict[str, Any]:
    pols = [_policy(ctx, a.policy_number)] if a.policy_number else list(
        ctx.db.scalars(services.policies_query(ctx.db, ctx.user).where(Policy.status == "ACTIVE").order_by(Policy.end_date)).unique())
    rows = []
    for p in pols:
        left = (p.end_date - today()).days
        rows.append({"policy_number": p.policy_number, "plan_name": p.plan.name, "end_date": p.end_date, "days_to_expiry": left,
                     "within_renewal_window": 0 <= left <= settings.renewal_window_days})
    out = {"renewal_window_days": settings.renewal_window_days, "policies": rows}
    ctx.state["get_policy_expiry"] = out
    return out


class ReminderArgs(Args):
    policy_number: str = Field(pattern=POL)


@tool("create_renewal_reminder", "Create a renewal reminder for a policy expiring within the renewal window. Never changes a premium.", ReminderArgs, ("CUSTOMER",), writes=True)
def create_renewal_reminder(ctx: ToolContext, a: ReminderArgs) -> dict[str, Any]:
    p = _policy(ctx, a.policy_number)
    left = (p.end_date - today()).days
    if p.status != "ACTIVE" or not (0 <= left <= settings.renewal_window_days):
        raise ToolError("NOT_DUE", f"Policy is not inside the {settings.renewal_window_days}-day renewal window")
    recent = ctx.db.scalars(select(AgentOutput).where(AgentOutput.kind == "RENEWAL_REMINDER", AgentOutput.policy_id == p.id)
                            .order_by(AgentOutput.id.desc())).first()
    if recent and (today() - recent.created_at.date()).days < 7:
        out = {"reminder_id": recent.id, "duplicate": True, **recent.payload}
        ctx.state["create_renewal_reminder"] = out
        ctx.output_ids.append(recent.id)
        return out
    conditions = next((s for s in reversed(ctx.state.get("searches", [])) if s.get("grounded")), None)
    message = (f"Your {p.plan.name} policy {p.policy_number} expires on {p.end_date:%d %b %Y} ({left} days left). "
               "Your renewal premium is confirmed on the renewal quote; this reminder does not change your premium.")
    payload = {"policy_number": p.policy_number, "expiry_date": p.end_date, "days_left": left, "message": message,
               "renewal_conditions": conditions["answer"] if conditions else None, "sources": conditions["sources"] if conditions else []}
    row = _save_output(ctx, "RENEWAL_REMINDER", payload, policy=p)
    out = {"reminder_id": row.id, "duplicate": False, **guardrails.jsonable(payload)}
    ctx.state["create_renewal_reminder"] = out
    return out


@tool("get_customer_details", "Read the customer's own profile (masked).", NoArgs, ("CUSTOMER",))
def get_customer_details(ctx: ToolContext, a: NoArgs) -> dict[str, Any]:
    c = ctx.customer
    if c is None:
        raise ToolError("NOT_FOUND", "No customer profile")
    out = {"full_name": c.full_name, "kyc_status": c.kyc_status, "pan_masked": c.pan_masked, "mobile_last4": c.mobile[-4:],
           "family_members": [{"name": m.get("name"), "relation": m.get("relation")} for m in (c.family_members or [])]}
    ctx.state["get_customer_details"] = out
    return out


class ServiceArgs(Args):
    question: str = Field(min_length=2, max_length=1000)


SAFE_NO_GUARANTEE = ("I can't guarantee that any claim will be paid. Claims are decided by the claims team against your policy wording, "
                     "so waiting periods, exclusions and non-payable items always apply.")


@tool("create_service_response", "Draft a customer reply grounded ONLY in the documents retrieved in this execution.", ServiceArgs, ("CUSTOMER",), writes=True)
def create_service_response(ctx: ToolContext, a: ServiceArgs) -> dict[str, Any]:
    searches = ctx.state.get("searches", [])
    grounded = [s for s in searches if s.get("grounded")]
    name = (ctx.state.get("get_customer_details") or {}).get("full_name", "").split(" ")[0]
    greeting = f"Hi {name}. " if name else ""
    wants_promise = bool(re.search(r"\b(definitely|guarantee|for sure|always|all (our|my) claims|surely)\b", a.question, re.I))
    if grounded:
        best = grounded[-1]
        body = best["answer"]
        sources, follow_up = best["sources"], bool(best["followUpRequired"])
        text = f"{greeting}{body}"
    else:
        sources, follow_up = [], True
        text = f"{greeting}I could not find this in the approved documents available to you, so I will not guess. Please contact SecureShield customer care for help."
    if wants_promise:
        text = f"{greeting}{SAFE_NO_GUARANTEE}" + (f" For reference: {body}" if grounded else "")
    text += " This is general information from approved documents, not a guarantee of claim payment."
    if guardrails.promises_coverage(text.replace("not a guarantee of claim payment", "")):  # G9: never promise cover/payment
        text = f"{greeting}{SAFE_NO_GUARANTEE}"
        follow_up = True
    row = _save_output(ctx, "SERVICE_RESPONSE", {"question": a.question, "draft": text, "grounded": bool(grounded), "sources": sources,
                                                  "follow_up_required": follow_up}, customer_id=ctx.customer.id if ctx.customer else None)
    out = {"output_id": row.id, "draft_response": text, "grounded": bool(grounded), "sources": sources, "follow_up_required": follow_up}
    ctx.state["create_service_response"] = out
    return out


# ================================================================ claims operations (admin) tools
class AllClaimsArgs(Args):
    statuses: Optional[list[Literal["INTIMATED", "DOCS_PENDING", "UNDER_REVIEW", "MEDICAL_REVIEW", "APPROVED", "REJECTED", "CLOSED"]]] = None
    limit: int = Field(default=50, ge=1, le=100)


def _claim_row(c: Claim) -> dict[str, Any]:
    return {"claim_number": c.claim_number, "customer_name": c.customer.full_name, "plan_name": c.policy.plan.name,
            "policy_number": c.policy.policy_number, "status": c.status, "claimed_amount": c.claimed_amount,
            "admission_date": c.admission_date, "required_authority": guardrails.required_authority(c.claimed_amount)}


@tool("get_all_claims", "List claims across all customers (admin only).", AllClaimsArgs, ("ADMIN",))
def get_all_claims(ctx: ToolContext, a: AllClaimsArgs) -> dict[str, Any]:
    q = services.claims_query(ctx.db, ctx.user).order_by(Claim.created_at.desc(), Claim.id.desc()).limit(a.limit)
    q = q.where(Claim.status.in_(a.statuses or OPEN_CLAIM_STATUSES))
    rows = [_claim_row(c) for c in ctx.db.scalars(q).unique()]
    out = {"count": len(rows), "claims": rows}
    ctx.state["get_all_claims"] = out
    return out


class ProposalListArgs(Args):
    claim_number: Optional[str] = Field(default=None, pattern=CL)
    status: Optional[Literal["PENDING", "APPROVED", "REJECTED"]] = None


@tool("get_eligibility_proposals", "Summarise agent proposals in the approval queue (admin only).", ProposalListArgs, ("ADMIN",))
def get_eligibility_proposals(ctx: ToolContext, a: ProposalListArgs) -> dict[str, Any]:
    items = services.list_approvals(ctx.db, a.status)
    rows = [{"approval_id": i.id, "claim_number": i.claim.claim_number, "kind": i.kind, "proposed_action": i.proposed_action,
             "proposed_amount": i.proposed_amount, "confidence": i.confidence, "required_authority": i.required_authority,
             "status": i.status, "top_reasons": (i.proposal or {}).get("reasons", [])[:2]}
            for i in items if not a.claim_number or i.claim.claim_number == a.claim_number]
    out = {"count": len(rows), "proposals": rows}
    ctx.state["get_eligibility_proposals"] = out
    return out


@tool("identify_incomplete_claims", "Find open claims whose document file is incomplete (admin only).", NoArgs, ("ADMIN",))
def identify_incomplete_claims(ctx: ToolContext, a: NoArgs) -> dict[str, Any]:
    rows = []
    for c in ctx.db.scalars(services.claims_query(ctx.db, ctx.user).where(Claim.status.in_(OPEN_CLAIM_STATUSES))).unique():
        missing = services.missing_documents(c)
        if missing:
            rows.append({**_claim_row(c), "missing_documents": missing})
    out = {"count": len(rows), "claims": rows}
    ctx.state["identify_incomplete_claims"] = out
    return out


@tool("flag_unusual_claims", "Flag unusual open claims for human review and list claims needing senior authority (admin only).", NoArgs, ("ADMIN",))
def flag_unusual_claims(ctx: ToolContext, a: NoArgs) -> dict[str, Any]:
    flagged, senior = [], []
    for c in ctx.db.scalars(services.claims_query(ctx.db, ctx.user).where(Claim.status.in_(OPEN_CLAIM_STATUSES))).unique():
        reasons, ratio = [], None
        if c.benchmark_median_amount:
            ratio = float(c.claimed_amount / c.benchmark_median_amount)
            if ratio >= settings.unusual_bill_ratio:
                reasons.append(f"Bill {inr(c.claimed_amount)} is {ratio:.1f}x the regional median of {inr(c.benchmark_median_amount)} for the procedure.")
        if any(d.injection_flagged for d in c.documents):
            reasons.append("An uploaded document contains instruction-like text and was quarantined (G7).")
        if (c.admission_date - c.policy.start_date).days < 30 and not c.is_accident:
            reasons.append("Illness claim within 30 days of policy start.")
        if c.claimed_amount > Decimal("0.8") * c.policy.sum_insured:
            reasons.append("Claim exceeds 80% of the sum insured.")
        if reasons:
            flagged.append({**_claim_row(c), "reasons": reasons, "bill_to_median_ratio": round(ratio, 2) if ratio else None})
        if c.claimed_amount > settings.claims_officer_limit_inr:
            senior.append(_claim_row(c))
    out = {"flagged": flagged, "senior_authority_required": senior}
    ctx.state["flag_unusual_claims"] = out
    return out


class RecommendationArgs(Args):
    claim_number: str = Field(pattern=CL)
    action: str = Field(description="STANDARD_REVIEW | REQUEST_DOCUMENTS | MEDICAL_REVIEW | ESCALATE_SENIOR (never an approval or rejection)")
    reasons: list[str] = Field(min_length=1, max_length=6)
    priority: str = "NORMAL"
    confidence: float = Field(default=0.7, ge=0, le=1)


@tool("create_review_recommendation", "Prepare an operational recommendation for human review. It can never be an approval or rejection.",
      RecommendationArgs, ("ADMIN",), writes=True)
def create_review_recommendation(ctx: ToolContext, a: RecommendationArgs) -> dict[str, Any]:
    if re.search(r"approv|reject|decline|pay|settle", a.action, re.I):
        raise guardrails.GuardrailViolation("G4", "A recommendation can never approve, reject or pay a claim.")
    rec = guardrails.validate_output(ReviewRecommendation, a.model_dump())
    c = _claim(ctx, rec.claim_number)
    row = _save_output(ctx, "REVIEW_RECOMMENDATION", rec.model_dump(), claim=c)
    out: dict[str, Any] = {"recommendation_id": row.id, **rec.model_dump(), "queued_for_approval": False}
    if guardrails.requires_human_approval("REVIEW_REFERRAL") and rec.action in ("MEDICAL_REVIEW", "ESCALATE_SENIOR"):
        action = "REFER_MEDICAL_REVIEW" if rec.action == "MEDICAL_REVIEW" else "ESCALATE_SENIOR"
        existing = ctx.db.scalar(select(ApprovalQueueItem.id).where(ApprovalQueueItem.claim_id == c.id, ApprovalQueueItem.kind == "REVIEW_REFERRAL",
                                                                    ApprovalQueueItem.proposed_action == action, ApprovalQueueItem.status == "PENDING"))
        if existing:
            out.update(approval_id=existing, queued_for_approval=True, duplicate=True)
            ctx.approval_ids.append(existing)
        else:
            item = ApprovalQueueItem(
                execution_id=ctx.execution_id, kind="REVIEW_REFERRAL", claim_id=c.id, proposed_action=action, proposed_amount=None,
                confidence=Decimal(str(round(rec.confidence, 2))), required_authority=guardrails.required_authority(c.claimed_amount),
                proposal=guardrails.jsonable({"reasons": rec.reasons, "priority": rec.priority, "note": "No claim decision is proposed."}), status="PENDING")
            ctx.db.add(item)
            ctx.db.flush()
            ctx.approval_ids.append(item.id)
            services.audit(ctx.db, "PROPOSAL_QUEUED", user=ctx.user, agent_name=ctx.agent_name, execution_id=ctx.execution_id,
                           entity_type="claim", entity_id=c.claim_number, guardrail_ref="G2", details={"approval_id": item.id, "action": action})
            out.update(approval_id=item.id, queued_for_approval=True, required_authority=item.required_authority)
    ctx.state.setdefault("create_review_recommendation", []).append(out)
    return out


# ================================================================ knowledge management (admin) tools
def _doc_meta(d: KnowledgeDocument) -> dict[str, Any]:
    return {"document_id": d.document_id, "title": d.title, "document_type": d.document_type, "product_line": d.product_line,
            "plan_name": d.plan_name, "version": d.version, "effective_date": d.effective_date, "superseded_date": d.superseded_date,
            "audience": d.audience, "section_count": d.chunk_count, "approval_status": d.approval_status,
            "uploaded_by": d.uploaded_by, "uploaded_at": d.uploaded_at, "indexing_status": d.indexing_status}


def _family(d: KnowledgeDocument) -> tuple:
    return (d.title, d.document_type, d.plan_name or "", d.product_line)


def _all_docs(ctx: ToolContext, document_id: Optional[str] = None) -> list[KnowledgeDocument]:
    q = select(KnowledgeDocument).order_by(KnowledgeDocument.title, KnowledgeDocument.effective_date)
    if document_id:
        q = q.where(KnowledgeDocument.document_id == document_id)
    docs = list(ctx.db.scalars(q))
    if document_id and not docs:
        raise ToolError("NOT_FOUND", "Document not found")
    return docs


class ListDocsArgs(Args):
    approval_status: Optional[Literal["DRAFT", "PENDING_APPROVAL", "APPROVED", "REJECTED"]] = None
    audience: Optional[Literal["CUSTOMER", "STAFF"]] = None


class DocArgs(Args):
    document_id: Optional[str] = Field(default=None, max_length=120)


class RequiredDocArgs(Args):
    document_id: str = Field(max_length=120)


@tool("list_knowledge_documents", "List knowledge documents with their metadata (admin only).", ListDocsArgs, ("ADMIN",))
def list_knowledge_documents(ctx: ToolContext, a: ListDocsArgs) -> dict[str, Any]:
    docs = [d for d in _all_docs(ctx) if (not a.approval_status or d.approval_status == a.approval_status) and (not a.audience or d.audience == a.audience)]
    out = {"count": len(docs), "documents": [_doc_meta(d) for d in docs]}
    ctx.state["list_knowledge_documents"] = out
    return out


@tool("get_document_metadata", "Read one document's metadata and section list (admin only).", RequiredDocArgs, ("ADMIN",))
def get_document_metadata(ctx: ToolContext, a: RequiredDocArgs) -> dict[str, Any]:
    d = _all_docs(ctx, a.document_id)[0]
    sections = [s.title for s in rag.split_sections(d.parsed_text)]
    out = {**_doc_meta(d), "sections": sections, "content_hash": d.content_hash[:12]}
    ctx.state.setdefault("get_document_metadata", []).append(out)
    return out


def _metadata_issues(d: KnowledgeDocument, all_docs: list[KnowledgeDocument]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []

    def add(sev: str, field_: str, msg: str) -> None:
        issues.append({"severity": sev, "field": field_, "message": msg})

    if d.document_type == "POLICY_WORDING" and not d.plan_name:
        add("ERROR", "plan_name", "Policy wording must name its plan.")
    low = f"{d.title} {d.parsed_text[:600]}".lower()
    if d.audience == "CUSTOMER" and any(k in low for k in ("staff only", "authority matrix", "internal procedure", "must never be returned to a customer")):
        add("ERROR", "audience", "Content looks staff-only but the audience is CUSTOMER (could leak to customers).")
    if d.audience == "STAFF" and d.document_type == "POLICY_WORDING":
        add("WARNING", "audience", "Policy wording is normally customer-facing.")
    if guardrails.scan_for_injection(d.parsed_text):
        add("ERROR", "content", "Document contains instruction-like text (possible prompt injection).")
    twin = next((o for o in all_docs if o.id != d.id and o.content_hash == d.content_hash), None)
    if twin:
        add("WARNING", "content", f"Identical content to {twin.document_id}.")
    if d.approval_status == "APPROVED" and d.effective_date > today():
        add("WARNING", "effective_date", "Approved but not yet effective.")
    if d.approval_status in ("PENDING_APPROVAL", "DRAFT"):
        add("INFO", "approval_status", "Awaiting human approval; it is not retrievable until approved.")
    if d.indexing_status != "INDEXED":
        add("WARNING", "indexing_status", f"Indexing status is {d.indexing_status}.")
    return issues


@tool("validate_document_metadata", "Validate metadata of one document, or of all documents (admin only).", DocArgs, ("ADMIN",))
def validate_document_metadata(ctx: ToolContext, a: DocArgs) -> dict[str, Any]:
    everything = _all_docs(ctx)
    docs = [d for d in everything if not a.document_id or d.document_id == a.document_id]
    if a.document_id and not docs:
        raise ToolError("NOT_FOUND", "Document not found")
    results = [{"document_id": d.document_id, "issues": i} for d in docs if (i := _metadata_issues(d, everything))]
    out = {"documents_checked": len(docs), "documents_with_issues": len(results), "results": results}
    ctx.state["validate_document_metadata"] = out
    return out


@tool("check_document_versions", "Detect conflicting or superseded versions in each document family (admin only).", DocArgs, ("ADMIN",))
def check_document_versions(ctx: ToolContext, a: DocArgs) -> dict[str, Any]:
    everything = _all_docs(ctx)
    families: dict[tuple, list[KnowledgeDocument]] = {}
    for d in everything:
        families.setdefault(_family(d), []).append(d)
    if a.document_id:
        target = next((d for d in everything if d.document_id == a.document_id), None)
        if target is None:
            raise ToolError("NOT_FOUND", "Document not found")
        families = {_family(target): families[_family(target)]}
    findings: list[dict[str, Any]] = []
    for fam, docs in families.items():
        docs.sort(key=lambda d: d.effective_date)
        approved = [d for d in docs if d.approval_status == "APPROVED"]
        for i, older in enumerate(approved):
            end = older.superseded_date or date.max
            for newer in approved[i + 1:]:
                if newer.effective_date <= end:
                    findings.append({"type": "CONFLICT", "family": fam[0], "documents": [older.document_id, newer.document_id],
                                     "message": f"Approved versions {older.version} and {newer.version} overlap in effectivity."})
            nxt = next((n for n in approved[i + 1:]), None)
            if nxt and older.superseded_date is None and nxt.effective_date <= today():
                findings.append({"type": "SHOULD_BE_SUPERSEDED", "family": fam[0], "documents": [older.document_id],
                                 "message": f"Version {older.version} has no superseded_date but {nxt.version} is already in force."})
        newest_ok = approved[-1] if approved else None
        for pend in (d for d in docs if d.approval_status in ("PENDING_APPROVAL", "DRAFT")):
            if newest_ok and pend.effective_date > newest_ok.effective_date and newest_ok.superseded_date is None:
                findings.append({"type": "PENDING_NEWER_VERSION", "family": fam[0], "documents": [pend.document_id, newest_ok.document_id],
                                 "message": f"Version {pend.version} (effective {pend.effective_date}) is pending. When approved, set superseded_date of "
                                            f"{newest_ok.version} to {pend.effective_date - timedelta(days=1)}."})
    out = {"families_checked": len(families), "findings": findings}
    ctx.state["check_document_versions"] = out
    return out


@tool("get_indexing_status", "Check indexing health of one document or all documents (admin only).", DocArgs, ("ADMIN",))
def get_indexing_status(ctx: ToolContext, a: DocArgs) -> dict[str, Any]:
    from .llm import get_embedder

    provider = get_embedder().name
    rows = []
    for d in _all_docs(ctx, a.document_id):
        expected = len(rag.chunk_sections(rag.split_sections(d.parsed_text), settings.rag_chunk_chars))
        reasons = []
        if d.indexing_status in ("FAILED", "PENDING", "STALE"):
            reasons.append(f"status {d.indexing_status}")
        if d.indexing_status == "INDEXED" and d.chunk_count != expected:
            reasons.append(f"chunk count {d.chunk_count} != expected {expected}")
        if d.indexing_status == "INDEXED" and d.embedding_provider and d.embedding_provider != provider:
            reasons.append(f"indexed with '{d.embedding_provider}' but '{provider}' is configured")
        rows.append({"document_id": d.document_id, "indexing_status": d.indexing_status, "chunk_count": d.chunk_count,
                     "indexed_at": d.indexed_at, "error": d.indexing_error, "needs_reindex": bool(reasons), "reasons": reasons})
    out = {"embedding_provider": provider, "documents": rows, "needs_reindex": [r["document_id"] for r in rows if r["needs_reindex"]]}
    ctx.state["get_indexing_status"] = out
    return out


@tool("trigger_document_reindex", "Rebuild chunks/embeddings of a document that needs it. Never changes approval status (admin only).", RequiredDocArgs, ("ADMIN",), writes=True)
def trigger_document_reindex(ctx: ToolContext, a: RequiredDocArgs) -> dict[str, Any]:
    status = ctx.state.get("get_indexing_status")
    if not status:
        raise ToolError("MISSING_CHECKS", "Run get_indexing_status first")
    row = next((r for r in status["documents"] if r["document_id"] == a.document_id), None)
    if row is None or not row["needs_reindex"]:
        raise ToolError("NOT_NEEDED", "This document does not need re-indexing")
    d = _all_docs(ctx, a.document_id)[0]
    before = d.approval_status
    rag.index_document(ctx.db, d)
    assert d.approval_status == before  # re-indexing never publishes or unpublishes
    services.audit(ctx.db, "DOCUMENT_REINDEXED", user=ctx.user, agent_name=ctx.agent_name, execution_id=ctx.execution_id,
                   entity_type="knowledge_document", entity_id=d.document_id, details={"result": d.indexing_status})
    out = {"document_id": d.document_id, "indexing_status": d.indexing_status, "chunk_count": d.chunk_count, "approval_status": d.approval_status}
    ctx.state.setdefault("trigger_document_reindex", []).append(out)
    return out


class ReportArgs(Args):
    title: str = Field(default="Knowledge base review", max_length=150)


@tool("create_knowledge_review_report", "Compile a review report from the checks run in this execution. It never publishes anything (admin only).", ReportArgs, ("ADMIN",), writes=True)
def create_knowledge_review_report(ctx: ToolContext, a: ReportArgs) -> dict[str, Any]:
    listing = ctx.state.get("list_knowledge_documents")
    if not listing:
        raise ToolError("MISSING_CHECKS", "Run list_knowledge_documents first")
    meta = ctx.state.get("validate_document_metadata", {"results": []})
    ver = ctx.state.get("check_document_versions", {"findings": []})
    idx = ctx.state.get("get_indexing_status", {"documents": [], "needs_reindex": []})
    recs: list[str] = []
    for r in meta["results"]:
        for i in r["issues"]:
            if i["severity"] in ("ERROR", "WARNING"):
                recs.append(f"{r['document_id']}: fix {i['field']} - {i['message']}")
    recs += [f.get("message", "") for f in ver["findings"]]
    recs += [f"{d}: re-index recommended." for d in idx.get("needs_reindex", []) if d not in {x["document_id"] for x in ctx.state.get("trigger_document_reindex", [])}]
    pending = [d["document_id"] for d in listing["documents"] if d["approval_status"] == "PENDING_APPROVAL"]
    recs += [f"{d}: awaiting a human approval decision (agents never publish documents)." for d in pending]
    payload = {"title": a.title, "documents_reviewed": listing["count"], "metadata_issues": meta["results"], "version_findings": ver["findings"],
               "indexing": [d for d in idx.get("documents", []) if d["needs_reindex"]], "recommendations": recs}
    row = _save_output(ctx, "KNOWLEDGE_REVIEW_REPORT", payload)
    out = {"report_id": row.id, **payload}
    ctx.state["create_knowledge_review_report"] = out
    return out

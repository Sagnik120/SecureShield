"""Pydantic schemas: API contracts (for the React frontend) and validators for agent / LLM output (G9)."""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ================================================================ auth
def _email(v: str) -> str:
    v = v.strip().lower()
    if not EMAIL_RE.match(v) or len(v) > 255:
        raise ValueError("invalid e-mail address")
    return v


class RegisterRequest(Strict):
    """Public registration. There is deliberately no `role` field: unknown fields are rejected (422)
    and the service layer always creates a CUSTOMER."""

    full_name: str = Field(min_length=2, max_length=150)
    email: str
    password: str = Field(min_length=8, max_length=72)
    mobile: str
    date_of_birth: date
    address: str = Field(min_length=5, max_length=500)
    pin_code: str
    pan: str
    consent: bool

    _e = field_validator("email")(_email)

    @field_validator("password")
    @classmethod
    def _pw(cls, v: str) -> str:
        if len(v.encode()) > 72:
            raise ValueError("password too long (max 72 bytes)")
        if not (re.search(r"[A-Za-z]", v) and re.search(r"\d", v)):
            raise ValueError("password must contain letters and digits")
        return v

    @field_validator("mobile")
    @classmethod
    def _mobile(cls, v: str) -> str:
        if not re.fullmatch(r"[6-9]\d{9}", v):
            raise ValueError("mobile must be a 10-digit Indian number")
        return v

    @field_validator("pin_code")
    @classmethod
    def _pin(cls, v: str) -> str:
        if not re.fullmatch(r"[1-9]\d{5}", v):
            raise ValueError("PIN code must be 6 digits")
        return v

    @field_validator("pan")
    @classmethod
    def _pan(cls, v: str) -> str:
        v = v.upper()
        if not PAN_RE.match(v):
            raise ValueError("PAN must look like ABCDE1234F")
        return v

    @field_validator("date_of_birth")
    @classmethod
    def _dob(cls, v: date) -> date:
        age = (date.today() - v).days // 365
        if age < 18 or age > 100:
            raise ValueError("customer must be an adult")
        return v

    @field_validator("consent")
    @classmethod
    def _consent(cls, v: bool) -> bool:
        if not v:
            raise ValueError("consent is required")
        return v


class LoginRequest(Strict):
    email: str
    password: str = Field(min_length=1, max_length=200)

    _e = field_validator("email")(_email)


class UserOut(ORM):
    id: int
    email: str
    role: Literal["CUSTOMER", "ADMIN"]
    is_active: bool


class CustomerOut(ORM):
    id: int
    full_name: str
    email: Optional[str] = None
    mobile: str
    date_of_birth: date
    address: str
    pin_code: str
    pan_masked: str
    kyc_status: str
    family_members: list[Any] = []


class MeOut(BaseModel):
    user: UserOut
    customer: Optional[CustomerOut] = None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


# ================================================================ claims & policies
class PlanOut(ORM):
    id: int
    name: str
    insurer: str
    product_line: str
    room_rent: str
    co_pay_percent: int
    waiting_period_years: int
    restoration: str
    maternity: str
    cashless_hospitals: int
    claim_settlement_ratio: int
    is_active: bool


class PlanIn(Strict):
    name: str = Field(min_length=2, max_length=100)
    insurer: str = Field(min_length=2, max_length=100)
    product_line: str = "HEALTH"
    room_rent: str
    co_pay_percent: int = Field(ge=0, le=100, default=0)
    waiting_period_years: int = Field(ge=0, le=10)
    restoration: str
    maternity: str
    cashless_hospitals: int = Field(ge=0)
    claim_settlement_ratio: int = Field(ge=0, le=100)
    is_active: bool = True


class PlanPatch(Strict):
    insurer: Optional[str] = None
    room_rent: Optional[str] = None
    co_pay_percent: Optional[int] = Field(default=None, ge=0, le=100)
    waiting_period_years: Optional[int] = Field(default=None, ge=0, le=10)
    restoration: Optional[str] = None
    maternity: Optional[str] = None
    cashless_hospitals: Optional[int] = Field(default=None, ge=0)
    claim_settlement_ratio: Optional[int] = Field(default=None, ge=0, le=100)
    is_active: Optional[bool] = None


class PolicyOut(BaseModel):
    id: int
    policy_number: str
    customer_id: int
    customer_name: Optional[str] = None
    plan_name: str
    insurer: str
    product_line: str
    cover_type: str
    sum_insured: float
    premium_total: float
    start_date: date
    term_start: date
    end_date: date
    status: str
    insured_members: list[Any]
    nominee: Optional[dict[str, Any]] = None
    days_to_expiry: Optional[int] = None
    claims_count: int = 0


class BillItem(Strict):
    description: str = Field(min_length=1, max_length=200)
    category: Literal["ROOM_RENT", "PROFESSIONAL_FEES", "PHARMACY", "CONSUMABLES", "DIAGNOSTICS", "PROCEDURE", "ADMIN_CHARGES", "OTHER"]
    amount: Decimal = Field(gt=0)


class ClaimCreate(Strict):
    policy_number: str
    claim_type: Literal["CASHLESS", "REIMBURSEMENT"] = "CASHLESS"
    patient_name: str = Field(min_length=2, max_length=150)
    hospital_name: str = Field(min_length=2, max_length=200)
    diagnosis: str = Field(min_length=2, max_length=1000)
    admission_date: date
    discharge_date: Optional[date] = None
    claimed_amount: Decimal = Field(gt=0, le=Decimal("100000000"))
    is_accident: bool = False
    declared_pre_existing: bool = False
    bill_items: list[BillItem] = []


class ClaimDocumentIn(Strict):
    doc_type: Literal["ID_PROOF", "DOCTOR_ADVICE", "COST_ESTIMATE", "DISCHARGE_SUMMARY", "FINAL_BILL", "PAYMENT_RECEIPT", "OTHER"]
    filename: str = Field(min_length=1, max_length=255)
    content_text: str = Field(default="", max_length=20000)


class ClaimDocumentOut(ORM):
    id: int
    doc_type: str
    filename: str
    injection_flagged: bool
    uploaded_at: datetime


class ClaimOut(BaseModel):
    id: int
    claim_number: str
    policy_number: str
    customer_name: Optional[str] = None
    plan_name: str
    claim_type: str
    patient_name: str
    hospital_name: str
    diagnosis: str
    admission_date: date
    discharge_date: Optional[date] = None
    claimed_amount: float
    approved_amount: Optional[float] = None
    status: str
    is_accident: bool
    declared_pre_existing: bool
    created_at: datetime
    decided_at: Optional[datetime] = None
    documents: list[ClaimDocumentOut] = []
    document_requests: list[dict[str, Any]] = []
    bill_items: list[dict[str, Any]] = []
    timeline: list[dict[str, Any]] = []


# ================================================================ agents
AgentName = Literal[
    "claims_intake_agent", "eligibility_agent", "renewal_agent", "service_agent",
    "claims_operations_agent", "knowledge_management_agent",
]


class AgentRunRequest(Strict):
    message: str = Field(min_length=1, max_length=2000)
    agent: Optional[AgentName] = Field(default=None, description="Leave empty to let the orchestrator route the request")
    claim_number: Optional[str] = Field(default=None, pattern=r"^CL-\d{2}-\d{4}$")
    policy_number: Optional[str] = Field(default=None, pattern=r"^POL-[A-Z]{2}-\d{2}-\d{6}$")
    session_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f-]{36}$", description="Continue an existing chat (memory + shared agent state). Empty starts a new chat.")


class GuardrailEvent(BaseModel):
    ref: str
    message: str
    tool: Optional[str] = None


class ApprovalRef(BaseModel):
    id: int
    status: str
    required_authority: str
    proposed_action: str
    proposed_amount: Optional[float] = None


class AgentRunResponse(BaseModel):
    """Structured JSON response returned by every agent run."""

    execution_id: int
    agent: str
    status: Literal["COMPLETED", "AWAITING_APPROVAL", "BLOCKED", "FAILED", "TIMEOUT", "PAUSED"]
    message: str
    result: dict[str, Any] = {}
    sources: list[dict[str, Any]] = []
    confidence: Optional[float] = None
    approvals: list[ApprovalRef] = []
    guardrails: list[GuardrailEvent] = []
    steps_used: int = 0
    routing: dict[str, Any] = {}
    session_id: Optional[str] = None


class AgentInfo(BaseModel):
    name: str
    title: str
    description: str
    audience: Literal["CUSTOMER", "ADMIN"]
    tools: list[str]
    never: list[str]
    requires_human_approval: bool
    system_prompt: Optional[str] = None  # admins only


class ToolLogOut(ORM):
    id: int
    step_no: int
    agent_name: str
    tool_name: str
    input: dict[str, Any]
    output: Optional[dict[str, Any]] = None
    status: str
    guardrail_ref: Optional[str] = None
    reason: Optional[str] = None
    duration_ms: int
    created_at: datetime


class ExecutionOut(ORM):
    id: int
    agent_name: str
    user_id: int
    role: str
    request_text: str
    session_id: Optional[str] = None
    routing: dict[str, Any]
    status: str
    steps_used: int
    tool_calls_used: int
    output: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    started_at: datetime
    finished_at: Optional[datetime] = None
    duration_ms: Optional[int] = None


class ExecutionDetailOut(ExecutionOut):
    tool_logs: list[ToolLogOut] = []


# ---- structured results produced by agents (validated before they leave the backend)
class DocumentCheckResult(BaseModel):
    claim_number: str
    required: list[str]
    present: list[str]
    missing: list[str]
    documents_complete: bool
    document_request_id: Optional[int] = None
    flagged_documents: int = 0


class EligibilityCustomerResult(BaseModel):
    """What a customer sees: facts only. The proposed decision stays with the staff review queue."""

    claim_number: str
    policy_status: str
    waiting_period_status: str
    sum_insured_available: float
    submitted_for_review: bool = True
    note: str


class RenewalResult(BaseModel):
    expiring_policies: list[dict[str, Any]] = []
    upcoming_policies: list[dict[str, Any]] = []
    reminder_ids: list[int] = []
    renewal_conditions: Optional[str] = None


class ServiceResult(BaseModel):
    question: str
    draft_response: str
    grounded: bool
    follow_up_required: bool
    output_id: Optional[int] = None


class ClaimsOpsResult(BaseModel):
    open_claims: int
    incomplete_claims: list[dict[str, Any]] = []
    flagged_claims: list[dict[str, Any]] = []
    pending_proposals: list[dict[str, Any]] = []
    recommendations: list[dict[str, Any]] = []
    blocked_attempts: list[dict[str, Any]] = []


class KnowledgeReviewResult(BaseModel):
    documents_reviewed: int
    metadata_issues: list[dict[str, Any]] = []
    version_findings: list[dict[str, Any]] = []
    indexing_findings: list[dict[str, Any]] = []
    reindexed: list[str] = []
    recommendations: list[str] = []
    report_id: Optional[int] = None


class ReviewRecommendation(BaseModel):
    """Claims Operations output. `action` can never be an approval or rejection (G4)."""

    claim_number: str
    action: Literal["STANDARD_REVIEW", "REQUEST_DOCUMENTS", "MEDICAL_REVIEW", "ESCALATE_SENIOR"]
    priority: Literal["LOW", "NORMAL", "HIGH"] = "NORMAL"
    reasons: list[str] = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)


class EligibilityProposal(BaseModel):
    claim_number: str
    recommended_action: Literal["PAY", "REJECT", "REFER_MANUAL_REVIEW"]
    recommended_amount: Optional[float] = None
    reasons: list[str] = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    required_authority: Literal["CLAIMS_OFFICER", "SENIOR_CLAIMS_MANAGER"]
    checks: dict[str, Any] = {}
    sources: list[dict[str, Any]] = []

    @model_validator(mode="after")
    def _amount(self) -> "EligibilityProposal":
        if self.recommended_action == "PAY" and not self.recommended_amount:
            raise ValueError("PAY proposals need an amount")
        return self


class PlannerCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str = Field(max_length=80)
    args: dict[str, Any] = {}


class PlannerDecision(BaseModel):
    """What an LLM planner must return each turn. Anything else is rejected (G9)."""

    model_config = ConfigDict(extra="forbid")
    thought: Optional[str] = Field(default=None, max_length=500)
    calls: list[PlannerCall] = Field(default_factory=list, max_length=6)
    done: bool = False


# ================================================================ approvals
class ApprovalOut(ORM):
    id: int
    execution_id: int
    kind: str
    claim_id: int
    claim_number: Optional[str] = None
    customer_name: Optional[str] = None
    claimed_amount: Optional[float] = None
    proposed_action: str
    proposed_amount: Optional[float] = None
    confidence: float
    required_authority: str
    proposal: dict[str, Any]
    status: str
    decided_by: Optional[int] = None
    decided_at: Optional[datetime] = None
    decision_note: Optional[str] = None
    created_at: datetime


class ApprovalDecisionIn(Strict):
    note: Optional[str] = Field(default=None, max_length=1000)


# ================================================================ RAG
class RagSource(BaseModel):
    document: str
    section: str
    version: str


class RagAnswer(BaseModel):
    """Exactly the contract from the brief."""

    answer: str
    confidence: Literal["HIGH", "MEDIUM", "LOW"]
    sources: list[RagSource] = []
    followUpRequired: bool = False


class RagQueryRequest(Strict):
    question: str = Field(min_length=2, max_length=1000)
    policy_number: Optional[str] = Field(default=None, pattern=r"^POL-[A-Z]{2}-\d{2}-\d{6}$", description="Existing policy: wording in force on its start date is used")
    plan_name: Optional[str] = Field(default=None, max_length=100, description="New purchase: wording currently in force is used")
    document_types: Optional[list[str]] = None
    audience_filter: Optional[Literal["CUSTOMER", "STAFF"]] = Field(default=None, description="Admin only: narrow (never widen) the audience")


DocumentType = Literal["POLICY_WORDING", "GUIDE", "PROCEDURE", "POLICY", "FAQ", "OTHER"]


class DocumentMetaIn(Strict):
    title: str = Field(min_length=3, max_length=200)
    document_type: DocumentType
    product_line: str = Field(default="HEALTH", max_length=30)
    plan_name: Optional[str] = Field(default=None, max_length=100)
    version: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,19}$")
    effective_date: date
    superseded_date: Optional[date] = None
    audience: Literal["CUSTOMER", "STAFF"] = "CUSTOMER"
    document_id: Optional[str] = Field(default=None, pattern=r"^[a-z0-9][a-z0-9._-]{2,119}$")
    language: str = Field(default="en", pattern=r"^[a-z]{2,3}$", description="ISO 639 code of the document text (en, hi, ta...)")

    @model_validator(mode="after")
    def _dates(self) -> "DocumentMetaIn":
        if self.superseded_date and self.superseded_date < self.effective_date:
            raise ValueError("superseded_date must not be before effective_date")
        return self


class DocumentOut(ORM):
    id: int
    document_id: str
    title: str
    document_type: str
    product_line: str
    plan_name: Optional[str] = None
    version: str
    effective_date: date
    superseded_date: Optional[date] = None
    audience: str
    language: str = "en"
    approval_status: str
    uploaded_by: Optional[int] = None
    uploaded_at: datetime
    filename: str
    file_type: str
    indexing_status: str
    chunk_count: int


class DocumentDetailOut(DocumentOut):
    approved_by: Optional[int] = None
    approved_at: Optional[datetime] = None
    indexed_at: Optional[datetime] = None
    indexing_error: Optional[str] = None
    sections: list[str] = []
    metadata: dict[str, Any] = {}


class DocumentStatusOut(BaseModel):
    id: int
    document_id: str
    approval_status: str
    indexing_status: str
    chunk_count: int
    indexed_at: Optional[datetime] = None
    indexing_error: Optional[str] = None
    embedding_provider: Optional[str] = None


# ================================================================ admin
class PauseRequest(Strict):
    reason: Optional[str] = Field(default=None, max_length=300)
    agent: Optional[AgentName] = Field(default=None, description="Empty = all agents")


class PauseStateOut(BaseModel):
    all_paused: bool
    paused_agents: list[str]
    reason: Optional[str] = None
    updated_at: Optional[str] = None


class AuditLogOut(ORM):
    id: int
    event_type: str
    actor_user_id: Optional[int] = None
    actor_role: Optional[str] = None
    agent_name: Optional[str] = None
    execution_id: Optional[int] = None
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    guardrail_ref: Optional[str] = None
    details: dict[str, Any]
    created_at: datetime


# ================================================================ BYOK
LLMProvider = Literal["anthropic", "openai", "groq", "openrouter", "custom"]


class LLMKeyIn(Strict):
    provider: LLMProvider
    model: str = Field(min_length=2, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
    api_key: str = Field(min_length=8, max_length=300, repr=False)
    base_url: Optional[str] = Field(default=None, max_length=300, description="Only for provider=custom (any OpenAI-compatible HTTPS endpoint)")


class LLMKeyOut(BaseModel):
    configured: bool
    provider: Optional[str] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
    key_hint: Optional[str] = None
    last_tested_at: Optional[datetime] = None
    last_test_ok: Optional[bool] = None
    effective_mode: Literal["byok", "server", "none"] = "none"  # what agents will use for YOUR requests


class LLMTestOut(BaseModel):
    ok: bool
    detail: str


# ================================================================ chat and memory
class MemoryFactIn(Strict):
    key: str = Field(min_length=2, max_length=60, pattern=r"^[a-z][a-z0-9_]*$")
    value: str = Field(min_length=1, max_length=500)


class MemoryFactOut(ORM):
    key: str
    value: str
    source: str
    updated_at: datetime


class ChatSessionOut(ORM):
    id: str
    title: str
    created_at: datetime
    last_active_at: datetime


class ChatMessageOut(ORM):
    id: int
    role: str
    agent_name: Optional[str] = None
    content: str
    execution_id: Optional[int] = None
    created_at: datetime


class AgentMemoryOut(ORM):
    agent_name: str
    summary: str
    recent_turns: list[Any]
    turn_count: int


class ChatSessionDetail(ChatSessionOut):
    shared_state: dict[str, Any]
    agent_memories: list[AgentMemoryOut] = []
    messages: list[ChatMessageOut] = []


class RagTraceItem(BaseModel):
    document: str
    section: str
    version: str
    score: float
    cosine: float
    bm25: float
    bm25_rank: Optional[int] = None
    vector_rank: Optional[int] = None
    rrf: float
    rerank: Optional[float] = None


class RagTrace(BaseModel):
    answer: RagAnswer
    language: str
    embedder: str
    reranker: Optional[str] = None
    candidates: list[RagTraceItem]

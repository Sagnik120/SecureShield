"""Database schema. Enumerations are VARCHAR + CHECK constraints so they stay portable and easy to read."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .config import settings
from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


# ---------------------------------------------------------------- vocabularies
ROLES = ("CUSTOMER", "ADMIN")
AUDIENCES = ("CUSTOMER", "STAFF")
APPROVAL_STATUSES = ("DRAFT", "PENDING_APPROVAL", "APPROVED", "REJECTED")
INDEXING_STATUSES = ("PENDING", "INDEXED", "FAILED", "STALE")
POLICY_STATUSES = ("ACTIVE", "EXPIRED", "LAPSED", "CANCELLED")
CLAIM_STATUSES = ("INTIMATED", "DOCS_PENDING", "UNDER_REVIEW", "MEDICAL_REVIEW", "APPROVED", "REJECTED", "CLOSED")
OPEN_CLAIM_STATUSES = ("INTIMATED", "DOCS_PENDING", "UNDER_REVIEW", "MEDICAL_REVIEW")
CLAIM_TYPES = ("CASHLESS", "REIMBURSEMENT")
DOC_TYPES = ("ID_PROOF", "DOCTOR_ADVICE", "COST_ESTIMATE", "DISCHARGE_SUMMARY", "FINAL_BILL", "PAYMENT_RECEIPT", "OTHER")
EXECUTION_STATUSES = ("RUNNING", "COMPLETED", "AWAITING_APPROVAL", "BLOCKED", "FAILED", "TIMEOUT", "PAUSED")
TOOL_STATUSES = ("OK", "BLOCKED", "ERROR")
APPROVAL_QUEUE_STATUSES = ("PENDING", "APPROVED", "REJECTED")
AUTHORITIES = ("CLAIMS_OFFICER", "SENIOR_CLAIMS_MANAGER")
OUTPUT_KINDS = (
    "DOCUMENT_REQUEST",
    "RENEWAL_REMINDER",
    "SERVICE_RESPONSE",
    "REVIEW_RECOMMENDATION",
    "KNOWLEDGE_REVIEW_REPORT",
)


# ---------------------------------------------------------------- identity
class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(_in("role", ROLES), name="ck_users_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="CUSTOMER")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    customer: Mapped[Optional["Customer"]] = relationship(back_populates="user", uselist=False)


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (CheckConstraint(_in("kyc_status", ("PENDING", "VERIFIED", "REJECTED")), name="ck_customers_kyc"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    full_name: Mapped[str] = mapped_column(String(150))
    mobile: Mapped[str] = mapped_column(String(15))
    date_of_birth: Mapped[date] = mapped_column(Date)
    address: Mapped[str] = mapped_column(Text)
    pin_code: Mapped[str] = mapped_column(String(6))
    pan_masked: Mapped[str] = mapped_column(String(12))  # the full PAN is never stored
    kyc_status: Mapped[str] = mapped_column(String(15), default="PENDING")
    family_members: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="customer")
    policies: Mapped[list["Policy"]] = relationship(back_populates="customer")
    claims: Mapped[list["Claim"]] = relationship(back_populates="customer")


# ---------------------------------------------------------------- insurance
class InsurancePlan(Base):
    __tablename__ = "insurance_plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    insurer: Mapped[str] = mapped_column(String(100))
    product_line: Mapped[str] = mapped_column(String(30), default="HEALTH")
    room_rent: Mapped[str] = mapped_column(String(100))
    co_pay_percent: Mapped[int] = mapped_column(Integer, default=0)
    waiting_period_years: Mapped[int] = mapped_column(Integer)
    restoration: Mapped[str] = mapped_column(String(50))
    maternity: Mapped[str] = mapped_column(String(100))
    cashless_hospitals: Mapped[int] = mapped_column(Integer)
    claim_settlement_ratio: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Policy(Base):
    __tablename__ = "policies"
    __table_args__ = (
        CheckConstraint(_in("status", POLICY_STATUSES), name="ck_policies_status"),
        CheckConstraint("sum_insured > 0", name="ck_policies_sum_insured"),
        CheckConstraint("end_date >= term_start AND term_start >= start_date", name="ck_policies_dates"),
        Index("ix_policies_end_date", "end_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    policy_number: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("insurance_plans.id"))
    product_line: Mapped[str] = mapped_column(String(30), default="HEALTH")
    cover_type: Mapped[str] = mapped_column(String(20), default="INDIVIDUAL")
    sum_insured: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    premium_total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # start_date = original inception (continuous cover since; selects the wording version).
    # term_start / end_date = the current renewal term.
    start_date: Mapped[date] = mapped_column(Date)
    term_start: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(15), default="ACTIVE")
    insured_members: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    nominee: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    customer: Mapped[Customer] = relationship(back_populates="policies")
    plan: Mapped[InsurancePlan] = relationship()
    claims: Mapped[list["Claim"]] = relationship(back_populates="policy")


class Claim(Base):
    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint(_in("status", CLAIM_STATUSES), name="ck_claims_status"),
        CheckConstraint(_in("claim_type", CLAIM_TYPES), name="ck_claims_type"),
        CheckConstraint("claimed_amount > 0", name="ck_claims_amount"),
        Index("ix_claims_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    claim_number: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    policy_id: Mapped[int] = mapped_column(ForeignKey("policies.id", ondelete="CASCADE"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    claim_type: Mapped[str] = mapped_column(String(15), default="CASHLESS")
    patient_name: Mapped[str] = mapped_column(String(150))
    hospital_name: Mapped[str] = mapped_column(String(200))
    diagnosis: Mapped[str] = mapped_column(Text)
    admission_date: Mapped[date] = mapped_column(Date)
    discharge_date: Mapped[Optional[date]] = mapped_column(Date)
    claimed_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    bill_items: Mapped[list[Any]] = mapped_column(JSONB, default=list)  # [{description, category, amount}]
    benchmark_median_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2))
    is_accident: Mapped[bool] = mapped_column(Boolean, default=False)
    declared_pre_existing: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="INTIMATED")
    approved_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2))
    decided_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    policy: Mapped[Policy] = relationship(back_populates="claims")
    customer: Mapped[Customer] = relationship(back_populates="claims")
    documents: Mapped[list["ClaimDocument"]] = relationship(back_populates="claim", cascade="all, delete-orphan")


class ClaimDocument(Base):
    __tablename__ = "claim_documents"
    __table_args__ = (CheckConstraint(_in("doc_type", DOC_TYPES), name="ck_claim_documents_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    claim_id: Mapped[int] = mapped_column(ForeignKey("claims.id", ondelete="CASCADE"), index=True)
    doc_type: Mapped[str] = mapped_column(String(30))
    filename: Mapped[str] = mapped_column(String(255))
    content_text: Mapped[str] = mapped_column(Text, default="")  # untrusted: treated strictly as data
    injection_flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    uploaded_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    claim: Mapped[Claim] = relationship(back_populates="documents")


# ---------------------------------------------------------------- agents
class AgentExecution(Base):
    __tablename__ = "agent_executions"
    __table_args__ = (
        CheckConstraint(_in("status", EXECUTION_STATUSES), name="ck_agent_executions_status"),
        Index("ix_agent_executions_user_started", "user_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    agent_name: Mapped[str] = mapped_column(String(50), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str] = mapped_column(String(20))
    request_text: Mapped[str] = mapped_column(Text)  # redacted
    session_id: Mapped[Optional[str]] = mapped_column(String(36), index=True)  # chat the run belongs to (no FK: chat_messages already points here)
    routing: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="RUNNING")
    steps_used: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls_used: Mapped[int] = mapped_column(Integer, default=0)
    output: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)  # redacted
    error: Mapped[Optional[str]] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)

    tool_logs: Mapped[list["AgentToolLog"]] = relationship(back_populates="execution", order_by="AgentToolLog.id")


class AgentToolLog(Base):
    __tablename__ = "agent_tool_logs"
    __table_args__ = (CheckConstraint(_in("status", TOOL_STATUSES), name="ck_agent_tool_logs_status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    execution_id: Mapped[int] = mapped_column(ForeignKey("agent_executions.id"), index=True)
    step_no: Mapped[int] = mapped_column(Integer)
    agent_name: Mapped[str] = mapped_column(String(50))
    tool_name: Mapped[str] = mapped_column(String(80))
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # redacted
    output: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)  # redacted
    status: Mapped[str] = mapped_column(String(10))
    guardrail_ref: Mapped[Optional[str]] = mapped_column(String(10))
    reason: Mapped[Optional[str]] = mapped_column(Text)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    execution: Mapped[AgentExecution] = relationship(back_populates="tool_logs")


class ApprovalQueueItem(Base):
    """A proposal waiting for a human. Agents can only INSERT here; only a person can change `status`."""

    __tablename__ = "approval_queue"
    __table_args__ = (
        CheckConstraint(_in("status", APPROVAL_QUEUE_STATUSES), name="ck_approval_status"),
        CheckConstraint(_in("required_authority", AUTHORITIES), name="ck_approval_authority"),
        CheckConstraint(_in("kind", ("ELIGIBILITY_PROPOSAL", "REVIEW_REFERRAL")), name="ck_approval_kind"),
        Index("ix_approval_queue_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    execution_id: Mapped[int] = mapped_column(ForeignKey("agent_executions.id"))
    kind: Mapped[str] = mapped_column(String(30))
    claim_id: Mapped[int] = mapped_column(ForeignKey("claims.id"), index=True)
    proposed_action: Mapped[str] = mapped_column(String(30))  # PAY | REJECT | REFER_MANUAL_REVIEW | REFER_MEDICAL_REVIEW | ESCALATE_SENIOR
    proposed_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2))
    confidence: Mapped[Decimal] = mapped_column(Numeric(3, 2))
    required_authority: Mapped[str] = mapped_column(String(30))
    proposal: Mapped[dict[str, Any]] = mapped_column(JSONB)  # reasons, sources, checks
    status: Mapped[str] = mapped_column(String(10), default="PENDING")
    decided_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    claim: Mapped[Claim] = relationship()
    execution: Mapped[AgentExecution] = relationship()


class AgentOutput(Base):
    """Non-decision artefacts produced by agents: document requests, reminders, drafts, reports."""

    __tablename__ = "agent_outputs"
    __table_args__ = (CheckConstraint(_in("kind", OUTPUT_KINDS), name="ck_agent_outputs_kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    execution_id: Mapped[int] = mapped_column(ForeignKey("agent_executions.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30), index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("customers.id"), index=True)
    claim_id: Mapped[Optional[int]] = mapped_column(ForeignKey("claims.id"), index=True)
    policy_id: Mapped[Optional[int]] = mapped_column(ForeignKey("policies.id"), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentAuditLog(Base):
    """Append-only (DB trigger blocks UPDATE/DELETE)."""

    __tablename__ = "agent_audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    actor_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    actor_role: Mapped[Optional[str]] = mapped_column(String(20))
    agent_name: Mapped[Optional[str]] = mapped_column(String(50))
    execution_id: Mapped[Optional[int]] = mapped_column(ForeignKey("agent_executions.id"))
    entity_type: Mapped[Optional[str]] = mapped_column(String(40))
    entity_id: Mapped[Optional[str]] = mapped_column(String(60))
    guardrail_ref: Mapped[Optional[str]] = mapped_column(String(10))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # redacted
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    updated_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# ---------------------------------------------------------------- knowledge base (RAG)
class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (
        UniqueConstraint("document_id", name="uq_knowledge_document_id"),
        CheckConstraint(_in("audience", AUDIENCES), name="ck_kd_audience"),
        CheckConstraint(_in("approval_status", APPROVAL_STATUSES), name="ck_kd_approval"),
        CheckConstraint(_in("indexing_status", INDEXING_STATUSES), name="ck_kd_indexing"),
        CheckConstraint("superseded_date IS NULL OR superseded_date >= effective_date", name="ck_kd_dates"),
        Index("ix_kd_retrieval", "audience", "approval_status", "effective_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[str] = mapped_column(String(120))  # business id, unique per (title, version)
    title: Mapped[str] = mapped_column(String(200))
    document_type: Mapped[str] = mapped_column(String(40))
    product_line: Mapped[str] = mapped_column(String(30), default="HEALTH")
    plan_name: Mapped[Optional[str]] = mapped_column(String(100))  # NULL = applies to every plan
    version: Mapped[str] = mapped_column(String(20))
    effective_date: Mapped[date] = mapped_column(Date)
    superseded_date: Mapped[Optional[date]] = mapped_column(Date)  # last day the version applied
    audience: Mapped[str] = mapped_column(String(10), default="CUSTOMER")
    approval_status: Mapped[str] = mapped_column(String(20), default="PENDING_APPROVAL")
    uploaded_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    filename: Mapped[str] = mapped_column(String(255))
    file_type: Mapped[str] = mapped_column(String(10))
    content_hash: Mapped[str] = mapped_column(String(64))
    parsed_text: Mapped[str] = mapped_column(Text)
    indexing_status: Mapped[str] = mapped_column(String(10), default="PENDING")
    indexing_error: Mapped[Optional[str]] = mapped_column(Text)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    indexed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    embedding_provider: Mapped[Optional[str]] = mapped_column(String(60))
    language: Mapped[str] = mapped_column(String(8), default="en", server_default="en")  # ISO code; Hindi question searches hi + en documents
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)

    chunks: Mapped[list["KnowledgeChunk"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("document_pk", "chunk_index", name="uq_chunk_position"),
        Index("ix_chunks_terms", "terms", postgresql_using="gin"),
        Index(
            "ix_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_pk: Mapped[int] = mapped_column(ForeignKey("knowledge_documents.id", ondelete="CASCADE"), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    section: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text)
    terms: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)  # normalised tokens, used for coverage checks
    embedding = mapped_column(Vector(settings.embedding_dim))
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)

    document: Mapped[KnowledgeDocument] = relationship(back_populates="chunks")


# ---------------------------------------------------------------- BYOK (bring your own LLM key)
class UserLLMKey(Base):
    """A user's own LLM provider key. The key is stored Fernet-encrypted and is never returned, logged or sent to anyone but the provider."""

    __tablename__ = "user_llm_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(100))
    base_url: Mapped[Optional[str]] = mapped_column(String(300))
    key_ciphertext: Mapped[str] = mapped_column(Text)
    key_hint: Mapped[str] = mapped_column(String(20))  # e.g. "...a1b2" for display
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    last_tested_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_test_ok: Mapped[Optional[bool]] = mapped_column(Boolean)


# ---------------------------------------------------------------- chat + memory
class ChatSession(Base):
    """One conversation. `shared_state` is the blackboard that every agent in the conversation reads and writes."""

    __tablename__ = "chat_sessions"
    __table_args__ = (Index("ix_chat_sessions_user", "user_id", "last_active_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(120), default="New chat")
    shared_state: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    state_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_active_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    messages: Mapped[list["ChatMessage"]] = relationship(back_populates="session", cascade="all, delete-orphan", order_by="ChatMessage.id")


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint(_in("role", ("user", "assistant")), name="ck_chat_message_role"),
        Index("ix_chat_messages_session", "session_id", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(10))
    agent_name: Mapped[Optional[str]] = mapped_column(String(60))
    content: Mapped[str] = mapped_column(Text)  # redacted before storage
    execution_id: Mapped[Optional[int]] = mapped_column(ForeignKey("agent_executions.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    session: Mapped[ChatSession] = relationship(back_populates="messages")


class AgentMemory(Base):
    """Personal memory of ONE agent inside ONE chat: the last N exchanges verbatim plus a rolling summary of older ones."""

    __tablename__ = "agent_memories"
    __table_args__ = (UniqueConstraint("session_id", "agent_name", name="uq_agent_memory"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    agent_name: Mapped[str] = mapped_column(String(60))
    summary: Mapped[str] = mapped_column(Text, default="")
    recent_turns: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    turn_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class UserMemory(Base):
    """Persistent memory: durable facts and preferences about the user, shared by every chat and every agent."""

    __tablename__ = "user_memories"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_user_memory_key"), CheckConstraint(_in("source", ("USER", "AGENT")), name="ck_user_memory_source"))

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(60))
    value: Mapped[str] = mapped_column(String(500))
    source: Mapped[str] = mapped_column(String(10), default="USER")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

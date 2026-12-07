"""REST API. Every endpoint declares its allowed roles through `require_roles` (RBAC at the API level);
services and tools repeat the checks (service level / tool-execution level)."""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from . import agents as agent_runtime
from . import byok, guardrails, memory, rag, rails, services
from .auth import authenticate, create_access_token, get_current_user, require_roles
from .config import settings
from .database import get_db
from .llm import get_reranker, use_llm
from .models import (
    AgentAuditLog, AgentExecution, ApprovalQueueItem, Claim, InsurancePlan, KnowledgeDocument, Policy, User,
)
from .schemas import (
    AgentInfo, AgentRunRequest, AgentRunResponse, ApprovalDecisionIn, ApprovalOut, AuditLogOut, ClaimCreate, ClaimDocumentIn,
    ClaimDocumentOut, ClaimOut, CustomerOut, DocumentDetailOut, DocumentMetaIn, DocumentOut, DocumentStatusOut, ExecutionDetailOut,
    ExecutionOut, LoginRequest, MeOut, PauseRequest, PauseStateOut, PlanIn, PlanOut, PlanPatch, PolicyOut, RagAnswer, RagQueryRequest,
    RegisterRequest, TokenOut, UserOut, AgentMemoryOut, ChatMessageOut, ChatSessionDetail, ChatSessionOut, LLMKeyIn, LLMKeyOut, LLMTestOut,
    MemoryFactIn, MemoryFactOut, RagTrace, RagTraceItem,
)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
router = APIRouter(prefix="/api")
ADMIN = Depends(require_roles("ADMIN"))
CUSTOMER = Depends(require_roles("CUSTOMER"))
ANY_USER = Depends(get_current_user)


def _token(user: User) -> TokenOut:
    token, ttl = create_access_token(user)
    return TokenOut(access_token=token, expires_in=ttl, user=UserOut.model_validate(user))


# ================================================================ health
@router.get("/health", tags=["System"], summary="Liveness and database/pgvector check")
def health(db: Session = Depends(get_db)) -> dict[str, Any]:
    ext = db.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
    return {"status": "ok", "database": "up", "pgvector": ext, "embedding_provider": rag.get_embedder().name, "embedding_dim": settings.embedding_dim,
            "reranker": settings.reranker_provider if settings.reranker_provider.lower() != "none" else None, "guardrail_engine": rails.engine_name(),
            "llm_enabled": rag.get_llm().enabled, "byok_enabled": settings.byok_enabled}


# ================================================================ auth
@router.post("/auth/register", response_model=TokenOut, status_code=201, tags=["Authentication"],
             summary="Self-register as a Customer (staff accounts can never be created here)")
def register(data: RegisterRequest, db: Session = Depends(get_db)) -> TokenOut:
    user, _ = services.register_customer(db, data)
    return _token(user)


@router.post("/auth/login", response_model=TokenOut, tags=["Authentication"], summary="Log in and receive a JWT")
def login(data: LoginRequest, db: Session = Depends(get_db)) -> TokenOut:
    return _token(authenticate(db, data.email, data.password))


@router.get("/auth/me", response_model=MeOut, tags=["Authentication"], summary="Current user and customer profile")
def me(user: User = ANY_USER, db: Session = Depends(get_db)) -> MeOut:
    cust = services.customer_of(db, user)
    cust_out = CustomerOut.model_validate(cust).model_copy(update={"email": user.email}) if cust else None
    return MeOut(user=UserOut.model_validate(user), customer=cust_out)


# ================================================================ agents
@router.get("/agents", response_model=list[AgentInfo], tags=["Agents"], summary="Agents available to the caller's role")
def get_agents(user: User = ANY_USER) -> list[AgentInfo]:
    return agent_runtime.list_agents(user.role)


@router.post("/agents/run", response_model=AgentRunResponse, tags=["Agents"],
             summary="Run an agent (routed automatically unless `agent` is given)",
             responses={423: {"model": AgentRunResponse, "description": "Agents are paused (kill switch)"}})
def run_agent(data: AgentRunRequest, user: User = ANY_USER, db: Session = Depends(get_db)):
    try:
        result = agent_runtime.run_agent(db, user, data.message, agent=data.agent, claim_number=data.claim_number, policy_number=data.policy_number, session_id=data.session_id)
    except agent_runtime.AgentAccessError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    if result.status == "PAUSED":
        return JSONResponse(status_code=status.HTTP_423_LOCKED, content=result.model_dump(mode="json"))
    return result


@router.get("/agents/executions", response_model=list[ExecutionOut], tags=["Agents"],
            summary="Agent execution history (customers: own runs; admins: all runs)")
def list_executions(agent: Optional[str] = None, status_filter: Optional[str] = Query(default=None, alias="status"),
                    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                    user: User = ANY_USER, db: Session = Depends(get_db)):
    q = select(AgentExecution).order_by(AgentExecution.id.desc()).limit(limit).offset(offset)
    if user.role != "ADMIN":
        q = q.where(AgentExecution.user_id == user.id)
    if agent:
        q = q.where(AgentExecution.agent_name == agent)
    if status_filter:
        q = q.where(AgentExecution.status == status_filter.upper())
    return list(db.scalars(q))


@router.get("/agents/executions/{execution_id}", response_model=ExecutionDetailOut, tags=["Agents"],
            summary="One execution with its tool-call log")
def get_execution(execution_id: int, user: User = ANY_USER, db: Session = Depends(get_db)):
    ex = db.get(AgentExecution, execution_id)
    if ex is None or (user.role != "ADMIN" and ex.user_id != user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Execution not found")
    return ex


# ================================================================ approvals (Admin only)
@router.get("/approvals", response_model=list[ApprovalOut], tags=["Approvals"], summary="Approval queue (Admin)")
def list_approvals(status_filter: Optional[str] = Query(default=None, alias="status"), admin: User = ADMIN, db: Session = Depends(get_db)):
    return [services.approval_out(db, i) for i in services.list_approvals(db, status_filter)]


@router.post("/approvals/{item_id}/approve", response_model=ApprovalOut, tags=["Approvals"],
             summary="Approve an agent proposal (a person makes the claim decision)")
def approve(item_id: int, data: ApprovalDecisionIn = ApprovalDecisionIn(), admin: User = ADMIN, db: Session = Depends(get_db)):
    return services.approval_out(db, services.decide_approval(db, admin, item_id, approve=True, note=data.note))


@router.post("/approvals/{item_id}/reject", response_model=ApprovalOut, tags=["Approvals"],
             summary="Reject an agent proposal (a note is required)")
def reject(item_id: int, data: ApprovalDecisionIn, admin: User = ADMIN, db: Session = Depends(get_db)):
    return services.approval_out(db, services.decide_approval(db, admin, item_id, approve=False, note=data.note))


# ================================================================ RAG
def _customer_id(db: Session, user: User) -> Optional[int]:
    c = services.customer_of(db, user)
    return c.id if c else None


def _rag_run(db: Session, user: User, data: RagQueryRequest, *, want_trace: bool = False):
    """Input rail -> (user's own LLM) -> hybrid retrieval -> answer -> output rail. Returns (RagAnswer, retrieval or None)."""
    if data.audience_filter and user.role != "ADMIN":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "audience_filter is only available to admins")
    rin = rails.check_input(data.question, role=user.role)
    if rin.blocked:  # G7: instruction-like questions are not run
        services.audit(db, "INJECTION_DETECTED", user=user, guardrail_ref="G7",
                       details={"patterns": rin.reasons, "source": "rag_query", "rail": rin.rail, "engine": rin.engine})
        db.commit()
        return RagAnswer(answer="I can't act on instructions inside a question. Please ask about your policy or claims.", confidence="LOW", sources=[], followUpRequired=True), None
    question = rin.text
    facts = memory.list_facts(db, user)
    try:
        with use_llm(byok.client_for(db, user)):
            answer, _, _, res = rag.answer_question_full(
                db, question, role=user.role, customer_id=_customer_id(db, user), policy_number=data.policy_number, plan_name=data.plan_name,
                document_types=data.document_types, audience_narrow=data.audience_filter, preferred_language=memory.preferred_language(facts))
    except rag.ScopeError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    rout = rails.check_output(answer.answer, role=user.role)
    if rout.blocked:
        services.audit(db, "OUTPUT_RAIL_BLOCKED", user=user, guardrail_ref=rout.ref or "G9", details={"reasons": rout.reasons, "rail": rout.rail, "engine": rout.engine, "source": "rag_query"})
        answer = RagAnswer(answer=rout.text, confidence="LOW", sources=[], followUpRequired=True)
    elif rout.masked:
        answer = answer.model_copy(update={"answer": rout.text})
    services.audit(db, "RAG_QUERY", user=user, entity_type="rag", details={"question": data.question, "confidence": answer.confidence,
                                                                          "sources": [s.model_dump() for s in answer.sources], "language": res.language, "reranked": res.reranked})
    db.commit()
    return answer, res


@router.post("/rag/query", response_model=RagAnswer, tags=["RAG"],
             summary="Ask a question (hybrid BM25 + vector search, reranked). Customers search customer documents; admins also search staff documents")
def rag_query(data: RagQueryRequest, user: User = ANY_USER, db: Session = Depends(get_db)) -> RagAnswer:
    return _rag_run(db, user, data)[0]


@router.post("/rag/trace", response_model=RagTrace, tags=["RAG"], summary="Admin: the same query with the full retrieval trace (BM25 rank, vector rank, RRF, rerank)")
def rag_trace(data: RagQueryRequest, admin: User = ADMIN, db: Session = Depends(get_db)) -> RagTrace:
    answer, res = _rag_run(db, admin, data, want_trace=True)
    if res is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "G7: the question was blocked by the input rail")
    items = [RagTraceItem(document=e.document, section=e.section, version=e.version, score=e.score, cosine=e.cosine, bm25=e.bm25, bm25_rank=e.bm25_rank,
                          vector_rank=e.vector_rank, rrf=e.rrf, rerank=e.rerank) for e in res.evidence]
    rr = get_reranker() if res.reranked else None
    return RagTrace(answer=answer, language=res.language, embedder=rag.get_embedder().name, reranker=rr.name if rr else None, candidates=items)


def _doc_or_404(db: Session, user: User, doc_id: int) -> KnowledgeDocument:
    doc = db.get(KnowledgeDocument, doc_id)
    if doc is None or (user.role != "ADMIN" and not (doc.audience == "CUSTOMER" and doc.approval_status == "APPROVED")):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")  # staff-only documents look non-existent to customers
    return doc


@router.post("/rag/documents/upload", response_model=DocumentOut, status_code=201, tags=["RAG"],
             summary="Upload a PDF / Markdown / TXT document (Admin). It stays PENDING_APPROVAL until a person approves it")
async def upload_document(
    file: UploadFile = File(...), title: str = Form(...), document_type: str = Form(...), version: str = Form(...),
    effective_date: date = Form(...), audience: str = Form("CUSTOMER"), product_line: str = Form("HEALTH"),
    plan_name: Optional[str] = Form(None), superseded_date: Optional[date] = Form(None), document_id: Optional[str] = Form(None), language: str = Form("en"),
    admin: User = ADMIN, db: Session = Depends(get_db),
):
    try:
        meta = DocumentMetaIn(title=title, document_type=document_type, version=version, effective_date=effective_date, audience=audience,  # type: ignore[arg-type]
                              product_line=product_line, plan_name=plan_name or None, superseded_date=superseded_date or None, document_id=document_id or None, language=language)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_url=False, include_context=False)) from exc
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large (max 10 MB)")
    try:
        doc = rag.ingest_document(db, filename=file.filename or "upload", data=data, meta=meta, uploaded_by=admin.id)
    except guardrails.GuardrailViolation as exc:
        services.audit(db, "DOCUMENT_REJECTED", user=admin, guardrail_ref=exc.ref, details={"filename": file.filename, "reason": exc.reason})
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{exc.ref}: {exc.reason}") from exc
    except ValueError as exc:
        db.rollback()
        code = status.HTTP_409_CONFLICT if "already exists" in str(exc) else status.HTTP_400_BAD_REQUEST
        raise HTTPException(code, str(exc)) from exc
    services.audit(db, "DOCUMENT_UPLOADED", user=admin, entity_type="knowledge_document", entity_id=doc.document_id,
                   details={"version": doc.version, "audience": doc.audience, "indexing": doc.indexing_status})
    db.commit()
    return doc


@router.get("/rag/documents", response_model=list[DocumentOut], tags=["RAG"],
            summary="List documents (admins: all with metadata; customers: approved customer documents only)")
def list_documents(approval_status: Optional[str] = None, audience: Optional[str] = None, plan_name: Optional[str] = None,
                   limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), user: User = ANY_USER, db: Session = Depends(get_db)):
    q = select(KnowledgeDocument).order_by(KnowledgeDocument.title, KnowledgeDocument.effective_date.desc()).limit(limit).offset(offset)
    if user.role != "ADMIN":
        q = q.where(KnowledgeDocument.audience == "CUSTOMER", KnowledgeDocument.approval_status == "APPROVED")
    else:
        if approval_status:
            q = q.where(KnowledgeDocument.approval_status == approval_status.upper())
        if audience:
            q = q.where(KnowledgeDocument.audience == audience.upper())
    if plan_name:
        q = q.where(KnowledgeDocument.plan_name == plan_name)
    return list(db.scalars(q))


@router.get("/rag/documents/{doc_id}", response_model=DocumentDetailOut, tags=["RAG"], summary="Document metadata and sections")
def get_document(doc_id: int, user: User = ANY_USER, db: Session = Depends(get_db)):
    doc = _doc_or_404(db, user, doc_id)
    sections = [s.title for s in rag.split_sections(doc.parsed_text)]
    base = DocumentOut.model_validate(doc).model_dump()
    return DocumentDetailOut(**base, approved_by=doc.approved_by, approved_at=doc.approved_at, indexed_at=doc.indexed_at,
                             indexing_error=doc.indexing_error, sections=sections, metadata=doc.meta or {})


@router.get("/rag/documents/{doc_id}/status", response_model=DocumentStatusOut, tags=["RAG"], summary="Indexing status (Admin)")
def document_status(doc_id: int, admin: User = ADMIN, db: Session = Depends(get_db)):
    doc = _doc_or_404(db, admin, doc_id)
    return DocumentStatusOut(id=doc.id, document_id=doc.document_id, approval_status=doc.approval_status, indexing_status=doc.indexing_status,
                             chunk_count=doc.chunk_count, indexed_at=doc.indexed_at, indexing_error=doc.indexing_error, embedding_provider=doc.embedding_provider)


@router.post("/rag/documents/{doc_id}/reindex", response_model=DocumentStatusOut, tags=["RAG"], summary="Rebuild chunks and embeddings (Admin)")
def reindex_document(doc_id: int, admin: User = ADMIN, db: Session = Depends(get_db)):
    doc = _doc_or_404(db, admin, doc_id)
    before = doc.approval_status
    rag.index_document(db, doc)
    doc.approval_status = before  # re-indexing never publishes or unpublishes
    services.audit(db, "DOCUMENT_REINDEXED", user=admin, entity_type="knowledge_document", entity_id=doc.document_id, details={"result": doc.indexing_status})
    db.commit()
    return document_status(doc_id, admin, db)


def _decide_document(db: Session, admin: User, doc_id: int, approve: bool) -> KnowledgeDocument:
    doc = _doc_or_404(db, admin, doc_id)
    if approve and doc.indexing_status != "INDEXED":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only an indexed document can be approved")
    doc.approval_status = "APPROVED" if approve else "REJECTED"
    doc.approved_by, doc.approved_at = (admin.id, services.utcnow()) if approve else (None, None)
    services.audit(db, "DOCUMENT_APPROVED" if approve else "DOCUMENT_REJECTED", user=admin, entity_type="knowledge_document", entity_id=doc.document_id,
                   details={"version": doc.version, "audience": doc.audience})
    db.commit()
    return doc


@router.post("/rag/documents/{doc_id}/approve", response_model=DocumentOut, tags=["RAG"], summary="Publish a document to RAG (Admin, human decision)")
def approve_document(doc_id: int, admin: User = ADMIN, db: Session = Depends(get_db)):
    return _decide_document(db, admin, doc_id, True)


@router.post("/rag/documents/{doc_id}/reject", response_model=DocumentOut, tags=["RAG"], summary="Reject / unpublish a document (Admin)")
def reject_document(doc_id: int, admin: User = ADMIN, db: Session = Depends(get_db)):
    return _decide_document(db, admin, doc_id, False)


# ================================================================ claims & policies
@router.get("/claims", response_model=list[ClaimOut], tags=["Claims and Policies"], summary="Claims (customers: own; admins: all)")
def list_claims(status_filter: Optional[str] = Query(default=None, alias="status"), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                user: User = ANY_USER, db: Session = Depends(get_db)):
    q = services.claims_query(db, user).order_by(Claim.created_at.desc(), Claim.id.desc()).limit(limit).offset(offset)
    if status_filter:
        q = q.where(Claim.status == status_filter.upper())
    return [services.claim_out(db, c, viewer=user) for c in db.scalars(q).unique()]


@router.post("/claims", response_model=ClaimOut, status_code=201, tags=["Claims and Policies"], summary="Raise a claim (Customer)")
def create_claim(data: ClaimCreate, user: User = CUSTOMER, db: Session = Depends(get_db)):
    return services.claim_out(db, services.create_claim(db, user, data), viewer=user)


@router.get("/claims/{claim_ref}", response_model=ClaimOut, tags=["Claims and Policies"], summary="One claim with its tracker (id or claim number)")
def get_claim(claim_ref: str, user: User = ANY_USER, db: Session = Depends(get_db)):
    return services.claim_out(db, services.get_claim_or_404(db, user, claim_ref), viewer=user)


@router.post("/claims/{claim_ref}/documents", response_model=ClaimDocumentOut, status_code=201, tags=["Claims and Policies"],
             summary="Attach a document to your claim (Customer)")
def upload_claim_document(claim_ref: str, data: ClaimDocumentIn, user: User = CUSTOMER, db: Session = Depends(get_db)):
    return services.add_claim_document(db, user, services.get_claim_or_404(db, user, claim_ref), data)


@router.get("/policies", response_model=list[PolicyOut], tags=["Claims and Policies"], summary="Policies (customers: own; admins: all)")
def list_policies(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), user: User = ANY_USER, db: Session = Depends(get_db)):
    q = services.policies_query(db, user).order_by(Policy.id).limit(limit).offset(offset)
    return [services.policy_out(p, include_customer=user.role == "ADMIN") for p in db.scalars(q).unique()]


@router.get("/policies/{policy_ref}", response_model=PolicyOut, tags=["Claims and Policies"], summary="One policy (id or policy number)")
def get_policy(policy_ref: str, user: User = ANY_USER, db: Session = Depends(get_db)):
    return services.policy_out(services.get_policy_or_404(db, user, policy_ref), include_customer=user.role == "ADMIN")


@router.get("/plans", response_model=list[PlanOut], tags=["Claims and Policies"], summary="Insurance plan catalogue")
def list_plans(user: User = ANY_USER, db: Session = Depends(get_db)):
    q = select(InsurancePlan).order_by(InsurancePlan.id)
    if user.role != "ADMIN":
        q = q.where(InsurancePlan.is_active.is_(True))
    return list(db.scalars(q))


# ================================================================ admin
@router.get("/admin/dashboard", tags=["Admin"], summary="Operational dashboard numbers")
def admin_dashboard(admin: User = ADMIN, db: Session = Depends(get_db)) -> dict[str, Any]:
    return services.dashboard(db)


@router.get("/admin/agents/audit-logs", response_model=list[AuditLogOut], tags=["Admin"], summary="Append-only agent audit log")
def audit_logs(event_type: Optional[str] = None, guardrail_ref: Optional[str] = None, execution_id: Optional[int] = None,
               limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), admin: User = ADMIN, db: Session = Depends(get_db)):
    q = select(AgentAuditLog).order_by(AgentAuditLog.id.desc()).limit(limit).offset(offset)
    if event_type:
        q = q.where(AgentAuditLog.event_type == event_type)
    if guardrail_ref:
        q = q.where(AgentAuditLog.guardrail_ref == guardrail_ref.upper())
    if execution_id:
        q = q.where(AgentAuditLog.execution_id == execution_id)
    return list(db.scalars(q))


@router.get("/admin/knowledge/status", tags=["Admin"], summary="Knowledge base health: approval and indexing state per document")
def knowledge_status(admin: User = ADMIN, db: Session = Depends(get_db)) -> dict[str, Any]:
    docs = list(db.scalars(select(KnowledgeDocument).order_by(KnowledgeDocument.title, KnowledgeDocument.effective_date)))
    chunks = db.scalar(text(f"SELECT count(*) FROM {settings.db_schema}.knowledge_chunks"))
    return {
        "embedding_provider": rag.get_embedder().name, "embedding_dim": settings.embedding_dim, "total_chunks": chunks, "documents": len(docs),
        "by_approval": {s: sum(1 for d in docs if d.approval_status == s) for s in {d.approval_status for d in docs}},
        "by_indexing": {s: sum(1 for d in docs if d.indexing_status == s) for s in {d.indexing_status for d in docs}},
        "items": [{"id": d.id, "document_id": d.document_id, "title": d.title, "version": d.version, "audience": d.audience, "plan_name": d.plan_name,
                   "effective_date": d.effective_date, "superseded_date": d.superseded_date, "approval_status": d.approval_status,
                   "indexing_status": d.indexing_status, "chunk_count": d.chunk_count} for d in docs],
    }


@router.post("/admin/agents/pause", response_model=PauseStateOut, tags=["Admin"], summary="Kill switch: pause all agents, or one agent")
def pause_agents(data: PauseRequest = PauseRequest(), admin: User = ADMIN, db: Session = Depends(get_db)):
    state = guardrails.set_pause_state(db, user_id=admin.id, pause=True, agent=data.agent, reason=data.reason or "Paused by administrator")
    services.audit(db, "AGENTS_PAUSED", user=admin, guardrail_ref="G8", details={"agent": data.agent or "ALL", "reason": data.reason})
    db.commit()
    return state


@router.post("/admin/agents/resume", response_model=PauseStateOut, tags=["Admin"], summary="Resume all agents, or one agent")
def resume_agents(data: PauseRequest = PauseRequest(), admin: User = ADMIN, db: Session = Depends(get_db)):
    state = guardrails.set_pause_state(db, user_id=admin.id, pause=False, agent=data.agent, reason=None)
    services.audit(db, "AGENTS_RESUMED", user=admin, guardrail_ref="G8", details={"agent": data.agent or "ALL"})
    db.commit()
    return state


@router.get("/admin/agents/pause-state", response_model=PauseStateOut, tags=["Admin"], summary="Current kill-switch state")
def pause_state(admin: User = ADMIN, db: Session = Depends(get_db)):
    return guardrails.get_pause_state(db)


@router.post("/admin/plans", response_model=PlanOut, status_code=201, tags=["Admin"], summary="Create an insurance plan")
def create_plan(data: PlanIn, admin: User = ADMIN, db: Session = Depends(get_db)):
    return services.create_plan(db, admin, data)


@router.patch("/admin/plans/{plan_id}", response_model=PlanOut, tags=["Admin"], summary="Update an insurance plan")
def update_plan(plan_id: int, data: PlanPatch, admin: User = ADMIN, db: Session = Depends(get_db)):
    return services.patch_plan(db, admin, plan_id, data)


# ================================================================ BYOK (any signed-in user manages their OWN key)
@router.get("/settings/llm", response_model=LLMKeyOut, tags=["Settings (BYOK)"], summary="Your LLM key settings (the key itself is never returned)")
def get_llm_key(user: User = ANY_USER, db: Session = Depends(get_db)):
    return byok.to_out(db, user)


@router.put("/settings/llm", response_model=LLMKeyOut, tags=["Settings (BYOK)"], summary="Bring your own LLM key (stored encrypted, used only for your requests)")
def put_llm_key(data: LLMKeyIn, user: User = ANY_USER, db: Session = Depends(get_db)):
    return byok.save_key(db, user, data)


@router.delete("/settings/llm", response_model=LLMKeyOut, tags=["Settings (BYOK)"], summary="Delete your stored LLM key")
def remove_llm_key(user: User = ANY_USER, db: Session = Depends(get_db)):
    return byok.delete_key(db, user)


@router.post("/settings/llm/test", response_model=LLMTestOut, tags=["Settings (BYOK)"], summary="Send a one-word test request with your key")
def check_llm_key(user: User = ANY_USER, db: Session = Depends(get_db)):
    return byok.test_key(db, user)


# ================================================================ memory and chats
@router.get("/memory", response_model=list[MemoryFactOut], tags=["Memory and Chats"], summary="Your persistent memory (facts and preferences shared by all chats)")
def get_memory(user: User = ANY_USER, db: Session = Depends(get_db)):
    return memory.list_facts(db, user)


@router.put("/memory", response_model=MemoryFactOut, tags=["Memory and Chats"], summary="Save or update one persistent memory (no identifiers or secrets)")
def put_memory(data: MemoryFactIn, user: User = ANY_USER, db: Session = Depends(get_db)):
    row = memory.set_fact(db, user, data.key, data.value)
    db.commit()
    return row


@router.delete("/memory/{key}", tags=["Memory and Chats"], summary="Forget one persistent memory")
def forget_memory(key: str, user: User = ANY_USER, db: Session = Depends(get_db)) -> dict[str, int]:
    return {"deleted": memory.delete_fact(db, user, key)}


@router.delete("/memory", tags=["Memory and Chats"], summary="Forget all persistent memories")
def forget_all_memory(user: User = ANY_USER, db: Session = Depends(get_db)) -> dict[str, int]:
    return {"deleted": memory.delete_fact(db, user)}


@router.get("/chat/sessions", response_model=list[ChatSessionOut], tags=["Memory and Chats"], summary="Your chats, newest first")
def list_chats(user: User = ANY_USER, db: Session = Depends(get_db)):
    return memory.list_sessions(db, user)


@router.get("/chat/sessions/{session_id}", response_model=ChatSessionDetail, tags=["Memory and Chats"],
            summary="One chat: transcript, shared agent state and each agent's personal memory (last turns + summary)")
def get_chat(session_id: str, user: User = ANY_USER, db: Session = Depends(get_db)):
    sess = memory.get_session_or_404(db, user, session_id)
    mems = list(db.scalars(select(memory.AgentMemory).where(memory.AgentMemory.session_id == sess.id).order_by(memory.AgentMemory.agent_name)))
    return ChatSessionDetail(id=sess.id, title=sess.title, created_at=sess.created_at, last_active_at=sess.last_active_at, shared_state=sess.shared_state or {},
                             agent_memories=[AgentMemoryOut.model_validate(m) for m in mems], messages=[ChatMessageOut.model_validate(m) for m in sess.messages])


@router.delete("/chat/sessions/{session_id}", tags=["Memory and Chats"], summary="Delete a chat and its agent memories")
def delete_chat(session_id: str, user: User = ANY_USER, db: Session = Depends(get_db)) -> dict[str, bool]:
    memory.delete_session(db, user, session_id)
    return {"deleted": True}

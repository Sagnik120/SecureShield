"""FastAPI application entry point:  uvicorn app.main:app --reload"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from starlette.exceptions import HTTPException

from . import guardrails
from .api import router
from .config import settings
from .database import SessionLocal, engine, init_db


class RedactingFilter(logging.Filter):
    """G10: nothing sensitive reaches the application logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = guardrails.redact_text(str(record.msg))
        if record.args:
            record.args = tuple(guardrails.redact_text(a) if isinstance(a, str) else a for a in record.args) if isinstance(record.args, tuple) else record.args
        return True


logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
log = logging.getLogger("secureshield")


def seed_if_empty() -> None:
    """Demo data for the "ai" schema on an empty database. An advisory lock stops two new instances seeding at once."""
    import seed  # agent/seed.py
    from .models import User

    with engine.connect() as lock:
        lock.execute(text("SELECT pg_advisory_lock(424243)"))
        try:
            with SessionLocal() as db:
                if db.scalar(select(User.id).limit(1)):
                    return
                users = seed.seed_base(db)
                seed.seed_knowledge(db, users["admin"])
                seed.run_demo_scenarios(db)
                log.info("Seeded the ai schema with demo data")
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(424243)"))


@asynccontextmanager
async def lifespan(_: FastAPI):
    from . import rails
    from .llm import get_embedder, get_reranker

    try:
        init_db()  # idempotent: "ai" schema, extension, tables, indexes, immutability triggers
        if settings.seed_on_start:
            seed_if_empty()
    except Exception as e:  # keep serving /health so the cause is visible in the logs, as the api does
        log.error("Startup database tasks failed: %s", type(e).__name__)
    log.info("embedder=%s reranker=%s guardrails=%s llm=%s", get_embedder().name, getattr(get_reranker(), "name", None),
             rails.engine_name(), settings.llm_provider)
    yield


DESCRIPTION = """
Backend for **Use Case 2: SecureShield Insurance Marketplace** - AI agents, RAG, RBAC and guardrails.

* **Authenticate** with `POST /api/auth/login`, then click **Authorize** and paste the `access_token`.
* **Roles:** `CUSTOMER` (4 customer agents, customer RAG, own policies/claims) and `ADMIN` (2 admin agents, admin RAG,
  approvals, audit log, kill switch).
* Agents never approve or reject claims. Their proposals wait in `/api/approvals` for a person.
* Guardrail codes (G1-G12) appear in responses and logs; see the README.
"""

app = FastAPI(title="SecureShield AI Backend", version="1.0.0", description=DESCRIPTION, lifespan=lifespan,
              openapi_tags=[{"name": n} for n in ("Authentication", "Agents", "Approvals", "RAG", "Claims and Policies", "Memory and Chats", "Settings (BYOK)", "Admin", "System")])
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"])
app.include_router(router)


# ---- platform endpoints required by DEPLOYMENT_CONTRACT.md (Cloud Build smoke test checks these)
@app.get("/health", include_in_schema=False)
def platform_health():
    return {"status": "ok", "ready": True}


@app.get("/version", include_in_schema=False)
@app.get("/api/v1/version", include_in_schema=False)
def version():
    return {"service": os.getenv("K_SERVICE") or "local", "revision": os.getenv("K_REVISION") or "local", "commit": os.getenv("GIT_SHA") or "dev"}


# ---- errors are always JSON {"error": ...}, like the api
@app.exception_handler(HTTPException)
async def http_error(_: Request, e: HTTPException):
    body = e.detail if isinstance(e.detail, dict) else {"error": str(e.detail)}
    return JSONResponse(status_code=e.status_code, content=body, headers=getattr(e, "headers", None))


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, e: RequestValidationError):
    fields = {".".join(str(x) for x in err["loc"] if x not in ("body", "query", "path", "form")) or "request": err["msg"] for err in e.errors()}
    return JSONResponse(status_code=400, content={"error": "Validation failed", "fields": fields})


@app.exception_handler(Exception)
async def unexpected(_: Request, e: Exception):
    log.error("Unhandled error: %s", type(e).__name__)
    return JSONResponse(status_code=500, content={"error": "Something went wrong. Please try again"})
logging.getLogger().addFilter(RedactingFilter())
for _h in logging.getLogger().handlers:
    _h.addFilter(RedactingFilter())

"""Ask SecureShield: forwards policy questions to the private agent service (RAG with cited sources)."""
import logging

import httpx
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from app.core import config
from app.core.db import connect, one_row
from app.core.utils import ApiError
from app.gateway.auth import User, any_user

router = APIRouter(prefix="/api/ai", tags=["ai"])
log = logging.getLogger("app.ai")

METADATA_TOKEN_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    plan_id: str | None = None


def agent_url():
    url = config.AGENT_URL.strip().rstrip("/")
    return "" if url.lower() in ("", "none") else url


def id_token(audience):
    """On Cloud Run the agent is private: get a Google ID token for it from the metadata server."""
    if not config.ON_CLOUD_RUN:
        return None
    r = httpx.get(METADATA_TOKEN_URL, params={"audience": audience}, headers={"Metadata-Flavor": "Google"}, timeout=5)
    r.raise_for_status()
    return r.text


def plan_name(plan_id):
    if not plan_id:
        return None
    try:
        with connect() as conn:
            row = one_row(conn, "SELECT name FROM plans WHERE id::text = %s OR code = %s", (plan_id, plan_id))
        return row["name"] if row else None
    except Exception:
        return None


def call_agent(base, headers, body):
    with httpx.Client(timeout=60) as client:
        return client.post(base + "/api/rag/query", json=body, headers=headers)


@router.post("/knowledge/ask")
def ask(data: AskIn, user: User = Depends(any_user), authorization: str | None = Header(default=None)):
    base = agent_url()
    if not base:
        raise ApiError(404, "The knowledge assistant is not configured on this server")
    headers = {"Authorization": authorization}  # the agent accepts SecureShield login tokens
    try:
        token = id_token(base)
        if token:  # Cloud Run IAM reads this header and leaves Authorization for the agent
            headers["X-Serverless-Authorization"] = f"Bearer {token}"
        body = {"question": data.question}
        name = plan_name(data.plan_id)
        res = call_agent(base, headers, {**body, "plan_name": name} if name else body)
        if res.status_code == 404 and name:  # plan not known to the knowledge base: search all approved documents
            res = call_agent(base, headers, body)
    except httpx.HTTPError as e:
        log.error("Agent call failed: %s", type(e).__name__)
        return {"answer": "The assistant is temporarily unavailable. Please try again shortly.", "fallback": True, "sources": []}

    if res.status_code in (401, 403):  # agent refused the service-to-service call: a config problem, not the user's session
        log.error("Agent refused the request (%s): check JWT_SECRET is the same on api and agent, and api-sa has run.invoker", res.status_code)
        return {"answer": "The assistant is temporarily unavailable. Please try again shortly.", "fallback": True, "sources": []}
    if res.status_code == 422:
        raise ApiError(400, "Please rephrase your question")
    if res.status_code >= 400:
        log.error("Agent answered %s", res.status_code)
        return {"answer": "The assistant is temporarily unavailable. Please try again shortly.", "fallback": True, "sources": []}

    out = res.json()
    sources = [{"title": s.get("document"), "section": s.get("section"), "version": s.get("version")} for s in out.get("sources") or []]
    return {"answer": out.get("answer", ""), "confidence": out.get("confidence"), "sources": sources,
            "notFound": not sources, "followUpRequired": out.get("followUpRequired", False)}

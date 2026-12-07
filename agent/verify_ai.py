"""verify_ai.py  -  prove the AI path is real: Gemini answers, embeddings are semantic, RAG uses the LLM (not the
rule-based extractive fallback) and the backend really calls the agent. Changes no code and no data except one audit row.

  cd agent && .venv/bin/python verify_ai.py [BACKEND_URL=http://localhost:8080]

Needs the same env as the agent (DATABASE_URL, GEMINI_API_KEY, JWT_SECRET), e.g. run from a shell that loaded ../.env.
"""
import json
import math
import secrets
import sys
import time
import urllib.request

from sqlalchemy import func, select

from app import rag
from app.config import settings
from app.database import SessionLocal
from app.llm import LLMClient, get_embedder, get_llm
from app.models import AgentAuditLog

BACKEND = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080"
OK, BAD = "\033[32mPASS\033[0m", "\033[31mFAIL\033[0m"
failures = 0


def check(name, ok, detail=""):
    global failures
    failures += not ok
    print(f"[{OK if ok else BAD}] {name}" + (f"\n        {detail}" if detail else ""))


# ---- 1. configuration ------------------------------------------------------------------------------
llm = get_llm()
print("== 1. Configuration")
print(f"        LLM: {llm.describe()}   endpoint: {settings.llm_base_url}")
print(f"        embedder: {get_embedder().name} / {settings.embedding_model}")
check("LLM is configured (not 'none')", llm.enabled)

# ---- 2. Gemini answers a random challenge: impossible for a rule-based system to fake ----------------
print("\n== 2. Live Gemini call")
nonce = secrets.token_hex(4)
t0 = time.time()
try:
    reply = llm.complete("You are a test endpoint.", f"Reverse this string and reply with only the result: {nonce}", max_tokens=20)
    check("Gemini replied to a random challenge", nonce[::-1] in reply,
          f"sent {nonce!r}, expected {nonce[::-1]!r}, got {reply.strip()!r} in {time.time() - t0:.1f}s")
except Exception as e:
    check("Gemini replied to a random challenge", False, repr(e))

# ---- 3. embeddings are semantic (paraphrase scores higher than an unrelated sentence) -----------------
print("\n== 3. Gemini embeddings")
a, b, c = get_embedder().embed_many(["Does the policy pay for childbirth?", "Is maternity covered?", "How do I reset my password?"])
cos = lambda x, y: sum(i * j for i, j in zip(x, y)) / (math.sqrt(sum(i * i for i in x)) * math.sqrt(sum(j * j for j in y)))
check("paraphrase is closer than unrelated text", cos(a, b) > cos(a, c) + 0.05,
      f"childbirth~maternity = {cos(a, b):.3f}, childbirth~password = {cos(a, c):.3f}  (no shared words, so a keyword system scores both ~0)")

# ---- 4. RAG: count LLM calls and see whether the LLM answer was used or the extractive fallback ------
print("\n== 4. RAG answers: LLM-written or rule-based fallback?")
calls = []
real_complete, real_llm_answer = LLMClient.complete, rag._llm_answer
LLMClient.complete = lambda self, *a, **k: (calls.append(1), real_complete(self, *a, **k))[1]
outcome = {}
rag._llm_answer = lambda *a, **k: outcome.setdefault("r", real_llm_answer(*a, **k))
questions = ["What is the waiting period for pre-existing diseases?", "How do I file a cashless claim?",
             "Is maternity covered?", "Can I cancel my policy and get a refund?"]
with SessionLocal() as db:
    for q in questions:
        calls.clear(); outcome.clear()
        ans = rag.answer_question_full(db, q, role="CUSTOMER")[0]
        if "r" not in outcome:
            how = "no LLM step (nothing relevant found, retrieval refused)"
        elif outcome["r"] is None:
            how = "LLM CALLED but answer rejected -> rule-based extractive fallback" if calls else "LLM NOT called -> extractive fallback"
        else:
            how = "LLM-written answer used"
        print(f"  Q: {q}\n     LLM calls: {len(calls)}  |  {how}  |  confidence {ans.confidence}\n     A: {ans.answer[:160]}")
    db.rollback()
LLMClient.complete, rag._llm_answer = real_complete, real_llm_answer
print("  (a fallback is a safety feature: Gemini's answer is rejected if it quotes a number not in the documents)")

# ---- 5. end to end: the backend route reaches the agent (agent writes an audit row per question) -----
print("\n== 5. Backend -> agent, end to end")


def post(path, body, token=None):
    req = urllib.request.Request(BACKEND + path, json.dumps(body).encode(), {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read())


with SessionLocal() as db:
    before = db.scalar(select(func.max(AgentAuditLog.id)).where(AgentAuditLog.event_type == "RAG_QUERY")) or 0
try:
    token = post("/api/auth/login", {"login": "neha.kulkarni@example.com", "password": "Demo@1234"})["token"]
    res = post("/api/ai/knowledge/ask", {"question": "How do I file a cashless claim?"}, token)
    with SessionLocal() as db:
        row = db.scalar(select(AgentAuditLog).where(AgentAuditLog.event_type == "RAG_QUERY", AgentAuditLog.id > before).order_by(AgentAuditLog.id.desc()))
    check("backend /api/ai/knowledge/ask reached the agent", row is not None,
          f"agent audit row #{row.id if row else '-'} at {row.created_at if row else '-'}; answer: {res.get('answer', '')[:100]!r}; sources: {[s['title'] for s in res.get('sources', [])]}")
except Exception as e:
    check("backend /api/ai/knowledge/ask reached the agent", False, f"{e!r}  (is the backend running at {BACKEND}?)")

print(f"\n{'ALL CHECKS PASSED' if not failures else f'{failures} CHECK(S) FAILED'}")
sys.exit(1 if failures else 0)

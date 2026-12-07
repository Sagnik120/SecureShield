"""Central configuration. Every value can be overridden with an environment variable or .env file."""
import os
import re
from datetime import date
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-secret-change-me-dev-only-secret-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    # Same Neon DATABASE_URL as the api service. The agent keeps its own tables in the "ai" schema (db_schema),
    # so they never collide with the api's tables in "public".
    database_url: str = "postgresql+psycopg://secureshield:secureshield@localhost:5432/secureshield"
    db_schema: str = "ai"
    seed_on_start: bool = True
    # SecureShield names (contract): when GEMINI_API_KEY is set, chat and embeddings go to Gemini's OpenAI-compatible endpoint
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_embed_model: str = "gemini-embedding-001"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    cors_origins: str = "http://localhost:3000,http://localhost:5173"

    # --- Auth -------------------------------------------------------------
    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60
    bcrypt_rounds: int = 12  # tests lower this for speed
    max_failed_logins: int = 5
    lockout_minutes: int = 15

    # --- Embeddings -------------------------------------------------------
    # bge-m3                : BAAI/bge-m3, multilingual (100+ languages incl. Hindi), 1024-dim (default; ~2.3 GB download on first use)
    # hash                  : deterministic offline fallback, lexical only (tests, no-download demos)
    # sentence-transformers : any other local model (set EMBEDDING_MODEL and EMBEDDING_DIM)
    # openai                : OpenAI-compatible /embeddings endpoint
    embedding_provider: str = ""  # empty = openai (Gemini) when GEMINI_API_KEY is set, else hash
    embedding_model: str = ""
    embedding_dim: int = 768  # must match the model; changing it needs `python seed.py --reset`
    embedding_device: str = ""  # "", "cpu", "cuda", "mps"
    embedding_batch_size: int = 16
    embedding_api_key: str = ""
    embedding_base_url: str = "https://api.openai.com/v1"

    # --- Reranker ---------------------------------------------------------
    # bge  : BAAI/bge-reranker-v2-m3 cross-encoder (multilingual), re-scores the fused candidates
    # none : skip reranking (hybrid score only)
    reranker_provider: str = "none"
    reranker_model: str = ""
    reranker_max_length: int = 512

    # --- LLM (optional) ---------------------------------------------------
    # none      : fully deterministic playbooks + extractive answers (default)
    # anthropic : Claude via the Messages API
    # openai    : any OpenAI-compatible chat endpoint (OpenAI, Groq, ...)
    llm_provider: str = "none"
    llm_model: str = ""
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_timeout_seconds: int = 20
    # llm           : the LLM is the orchestrator. It chooses WHICH AGENT handles a request and WHICH TOOLS each agent calls (turn by turn).
    #                 Code still validates every choice (role allow-list, tool allow-list, argument schemas, step/tool/time caps, kill switch,
    #                 approval queue). If no LLM is available (no key) or its output is invalid, the keyword router and the deterministic
    #                 playbooks take over, so the system still works offline.
    # deterministic : never call an LLM for routing or planning (keyword router + playbooks only)
    orchestration_mode: str = "llm"
    llm_planner_enabled: bool = True  # in llm mode: let the LLM choose the tool calls (false = LLM routes, playbooks plan)
    llm_safety_net: bool = True  # in llm mode: when the LLM stops early, the playbook completes any required deliverable that is still missing

    # --- Agent hard limits (guardrail G3) ---------------------------------
    agent_max_steps: int = 6
    agent_max_tool_calls: int = 12
    agent_timeout_seconds: int = 30
    max_message_chars: int = 2000

    # --- Business rules ---------------------------------------------------
    claims_officer_limit_inr: int = 100_000  # above this a senior claims manager must decide
    renewal_window_days: int = 30
    unusual_bill_ratio: float = 2.0  # bill / benchmark median that triggers a human-review flag
    demo_today: str = ""  # YYYY-MM-DD; lets demos/tests pin "today"

    # --- RAG --------------------------------------------------------------
    rag_top_k: int = 6
    rag_chunk_chars: int = 900  # maximum characters per chunk
    rag_chunk_overlap: int = 120  # characters of context repeated between neighbouring chunks of a long section (recursive splitter)
    rag_high_threshold: float = 0.80
    rag_medium_threshold: float = 0.65
    rag_min_coverage: float = 0.60  # share of (idf-weighted) question terms the evidence must contain
    rag_candidates: int = 20  # fused BM25 + vector candidates passed to the reranker
    rag_rerank_high: float = 0.75  # reranker score (0-1) for HIGH confidence. Defaults are NOT calibrated, tune on your own eval set
    rag_rerank_min: float = 0.30  # below this the answer is "not found"
    bm25_k1: float = 1.5
    bm25_b: float = 0.75
    rrf_k: int = 60  # reciprocal-rank-fusion constant

    # --- Guardrail engine -------------------------------------------------
    rails_engine: str = "builtin"  # nemo = NVIDIA NeMo Guardrails (input + output rails); builtin = plain Python checks (same rules)

    # --- Memory -----------------------------------------------------------
    memory_recent_turns: int = 5  # personal agent memory keeps the last N exchanges verbatim, older ones are summarised
    memory_summary_chars: int = 1500
    memory_max_facts: int = 50  # persistent facts per user
    memory_fact_chars: int = 300

    # --- BYOK (bring your own LLM key) -----------------------------------
    byok_enabled: bool = False
    byok_required: bool = False  # true: the server's own LLM key is never used; users without a key get deterministic mode
    encryption_key: str = ""  # Fernet key for stored user keys. Required outside development. Generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


def _sqlalchemy_url(raw: str) -> str:
    """Accept the plain Neon string (postgresql://...?sslmode=require, possibly pasted with psql quotes) the api uses."""
    m = re.search(r"postgres(?:ql)?(?:\+psycopg)?://[^\s'\"]+", raw or "")
    url = m.group() if m else raw
    return re.sub(r"^postgres(?:ql)?://", "postgresql+psycopg://", url)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.database_url = _sqlalchemy_url(s.database_url)
    if s.gemini_api_key:
        if s.llm_provider.lower() == "none" and not s.llm_api_key:
            s.llm_provider, s.llm_model, s.llm_api_key, s.llm_base_url = "openai", s.gemini_model, s.gemini_api_key, s.gemini_base_url
        if not s.embedding_provider:
            s.embedding_provider, s.embedding_model, s.embedding_api_key, s.embedding_base_url = "openai", s.gemini_embed_model, s.gemini_api_key, s.gemini_base_url
    if not s.demo_today:
        s.demo_today = os.getenv("APP_TODAY", "")  # the api's name for the pinned demo date
    if not s.embedding_provider:
        s.embedding_provider = "hash"  # offline: no key (CI, local without Gemini)
    if s.environment.lower() not in ("development", "dev", "test") and s.jwt_secret == DEV_JWT_SECRET:
        raise RuntimeError("JWT_SECRET must be set to a strong random value outside development.")
    if s.byok_enabled and s.environment.lower() not in ("development", "dev", "test") and not s.encryption_key:
        raise RuntimeError("ENCRYPTION_KEY must be set outside development when BYOK is enabled (python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\").")
    if len(s.jwt_secret) < 32:  # must equal the api's JWT_SECRET: the agent accepts SecureShield login tokens
        raise RuntimeError("JWT_SECRET must be at least 32 characters.")
    return s


settings = get_settings()


def today() -> date:
    """"Today" for business rules. Set DEMO_TODAY=YYYY-MM-DD to pin it in demos and tests."""
    return date.fromisoformat(settings.demo_today) if settings.demo_today else date.today()

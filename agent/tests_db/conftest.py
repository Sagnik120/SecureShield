"""DB tests (not run by CI unit job): cd agent && python -m pytest tests_db
Test harness: a separate PostgreSQL database (pgvector enabled), rebuilt per test from the real seed data.

Set TEST_DATABASE_URL to use another server. The database user needs CREATEDB (or the database must already exist).
"""
import os

os.environ["DATABASE_URL"] = os.environ.setdefault(
    "TEST_DATABASE_URL", "postgresql+psycopg://secureshield:secureshield@localhost:5432/secureshield_test")
os.environ.update(
    DEMO_TODAY="2026-11-26", LLM_PROVIDER="none", EMBEDDING_PROVIDER="hash", RERANKER_PROVIDER="none", RAILS_ENGINE="builtin", GEMINI_API_KEY="", ENVIRONMENT="test", BCRYPT_ROUNDS="4",
    JWT_SECRET="test-secret-test-secret-test-secret-123456", MAX_FAILED_LOGINS="5")

import psycopg  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

DEMO_PW = "Demo@1234"
NEHA, PRIYA, ANANYA, ADMIN = ("neha.kulkarni@example.com", "priya.nair@example.com", "ananya.reddy@example.com", "admin@secureshield.example")


def _ensure_database() -> None:
    url = make_url(os.environ["DATABASE_URL"])
    conninfo = f"host={url.host} port={url.port or 5432} user={url.username} password={url.password} dbname=postgres"
    with psycopg.connect(conninfo, autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (url.database,)).fetchone():
            conn.execute(f'CREATE DATABASE "{url.database}"')


@pytest.fixture(scope="session", autouse=True)
def _database_exists():
    _ensure_database()


@pytest.fixture()
def fresh():
    """Reset and re-seed (data + knowledge base; agent scenarios are run by the tests themselves)."""
    import seed
    from app.database import SessionLocal, reset_db
    from app.llm import set_llm

    set_llm(None)
    reset_db()
    with SessionLocal() as db:
        users = seed.seed_base(db)
        seed.seed_knowledge(db, users["admin"])
    yield


@pytest.fixture()
def db(fresh):
    from app.database import SessionLocal

    with SessionLocal() as session:
        yield session


@pytest.fixture()
def client(fresh):
    from app.main import app

    with TestClient(app) as c:
        yield c


class Auth:
    def __init__(self, client):
        self.client, self._h = client, {}

    def __call__(self, email: str) -> dict:
        if email not in self._h:
            r = self.client.post("/api/auth/login", json={"email": email, "password": DEMO_PW})
            assert r.status_code == 200, r.text
            self._h[email] = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return self._h[email]


@pytest.fixture()
def auth(client):
    return Auth(client)


@pytest.fixture()
def run(client, auth):
    """run(email, message, **kw) -> response of POST /api/agents/run"""
    def _run(email, message, **kw):
        return client.post("/api/agents/run", headers=auth(email), json={"message": message, **kw})
    return _run


@pytest.fixture(autouse=True)
def _reset_model_overrides():
    """Tests may install stand-in rerankers / LLMs; always restore the defaults."""
    yield
    from app.llm import reset_reranker_override, set_llm

    reset_reranker_override()
    set_llm(None)

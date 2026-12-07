import logging
import re
from contextlib import contextmanager
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.core import config

log = logging.getLogger("db")
MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"
pool = None


def neon_url(raw):
    match = re.search(r"postgres(?:ql)?://[^\s'\"]+", raw or "")
    if not match:
        raise RuntimeError("DATABASE_URL is missing. Set it to your Neon connection string (postgresql://...)")
    return match.group()


def open_pool():
    global pool
    pool = ConnectionPool(neon_url(config.DATABASE_URL), min_size=1, max_size=5, timeout=10,
                          kwargs={"row_factory": dict_row}, open=False)
    pool.open(wait=False)


def close_pool():
    if pool:
        pool.close()


@contextmanager
def connect():
    with pool.connection() as conn:
        yield conn


def all_rows(conn, sql, params=None):
    return conn.execute(sql, params).fetchall()


def one_row(conn, sql, params=None):
    return conn.execute(sql, params).fetchone()


def run_migrations():
    files = sorted(MIGRATIONS.glob("V*__*.sql"), key=lambda f: int(f.name[1:].split("__")[0]))
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(424242)")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())")
        applied = {r["version"] for r in all_rows(conn, "SELECT version FROM schema_migrations")}
        for f in files:
            if f.name not in applied:
                log.info("Applying migration %s", f.name)
                conn.execute(f.read_text())
                conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (f.name,))

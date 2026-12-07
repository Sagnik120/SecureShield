"""SQLAlchemy engine/session, pgvector registration and schema bootstrap."""
from __future__ import annotations

import logging

from sqlalchemy import MetaData, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

log = logging.getLogger("secureshield.db")


SCHEMA = settings.db_schema  # "ai": every agent table lives here, apart from the api's tables in "public"


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA)


engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@event.listens_for(engine, "connect")
def _register_vector(dbapi_connection, _record):
    """Teach psycopg to send/receive pgvector values. Harmless if the extension is not created yet."""
    try:
        from pgvector.psycopg import register_vector

        register_vector(dbapi_connection)
    except Exception:  # extension not installed yet during first bootstrap
        dbapi_connection.rollback()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Append-only protection for the audit trail (guardrail G6: "the log cannot be edited").
_IMMUTABLE_SQL = """
CREATE OR REPLACE FUNCTION {schema}.ss_block_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;
"""


def init_db() -> None:
    """Create the vector extension, all tables, the HNSW index and immutability triggers."""
    from . import models  # noqa: F401  (register tables)

    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"'))
    engine.dispose()  # new connections will now register the vector type

    Base.metadata.create_all(engine)

    with engine.begin() as conn:
        conn.execute(text(_IMMUTABLE_SQL.replace("{schema}", SCHEMA)))
        for name in ("agent_audit_logs", "agent_tool_logs"):
            table = f"{SCHEMA}.{name}"
            conn.execute(text(f"DROP TRIGGER IF EXISTS {name}_immutable ON {table}"))
            conn.execute(
                text(
                    f"CREATE TRIGGER {name}_immutable BEFORE UPDATE OR DELETE ON {table} "
                    f"FOR EACH ROW EXECUTE FUNCTION {SCHEMA}.ss_block_mutation()"
                )
            )
            conn.execute(text(f"DROP TRIGGER IF EXISTS {name}_no_truncate ON {table}"))
            conn.execute(
                text(
                    f"CREATE TRIGGER {name}_no_truncate BEFORE TRUNCATE ON {table} "
                    f"FOR EACH STATEMENT EXECUTE FUNCTION {SCHEMA}.ss_block_mutation()"
                )
            )


def reset_db() -> None:
    """Drop the agent's own schema and rebuild it. Never touches "public" (the api's tables)."""
    from . import models  # noqa: F401

    if SCHEMA == "public":
        raise RuntimeError("Refusing to reset: DB_SCHEMA is 'public', which holds the api's tables.")
    with engine.begin() as conn:
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
    engine.dispose()
    init_db()

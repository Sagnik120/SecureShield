"""Platform endpoints. Paths and JSON MUST stay exactly as in DEPLOYMENT_CONTRACT.md 4.2."""
import os

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core import db

router = APIRouter()


@router.get("/health")
@router.get("/api/health")
def health():
    return {"status": "ok"}


@router.get("/api/health/db")
def health_db():
    try:
        with db.connect() as conn:
            conn.execute("SELECT 1")
        return {"db": "ok"}
    except Exception as e:  # noqa: BLE001 - report the failure type only
        return JSONResponse(status_code=503, content={"db": f"error: {type(e).__name__}"})


@router.get("/api/v1/version")
def version():
    def env(k, d):
        return os.getenv(k) or d
    return {"service": env("K_SERVICE", "local"), "revision": env("K_REVISION", "local"), "commit": env("GIT_SHA", "dev")}

import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import config

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
log = logging.getLogger("agent")

app = FastAPI(title="SecureShield Agent", docs_url="/agent/docs", openapi_url="/agent/openapi.json", redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():  # Cloud Build smoke test checks "ready":true here
    return {"status": "ok", "ready": True}


@app.get("/api/health")
def api_health():
    return {"status": "ok"}


@app.get("/version")
@app.get("/api/v1/version")
def version():
    return {"service": os.getenv("K_SERVICE") or "local", "revision": os.getenv("K_REVISION") or "local",
            "commit": os.getenv("GIT_SHA") or "dev"}


@app.get("/agent/status")
def status():
    return {"ai": "ready" if config.GEMINI_API_KEY else "no-key", "model": config.GEMINI_MODEL}


@app.exception_handler(Exception)
async def unexpected(_, e: Exception):
    log.error("Unhandled error: %s", type(e).__name__)
    return JSONResponse(status_code=500, content={"error": "Something went wrong. Please try again"})

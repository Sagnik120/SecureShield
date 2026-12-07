import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app import seed
from app.core import config, db
from app.core.utils import ApiError
from app.routers import admin, ai, admin_reviews, auth, claims, health, payments, plans, policies, proposals, quotes

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_):
    db.open_pool()
    try:
        db.run_migrations()
        seed.run()
    except Exception as e:
        log.error("Startup database tasks failed: %s", type(e).__name__)
    yield
    db.close_pool()


app = FastAPI(title="SecureShield API", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])

for module in (health, auth, ai, plans, quotes, proposals, payments, policies, claims, admin, admin_reviews):
    app.include_router(module.router)


@app.exception_handler(ApiError)
async def api_error(_: Request, e: ApiError):
    body = {"error": e.message}
    if e.fields:
        body["fields"] = e.fields
    return JSONResponse(status_code=e.status, content=body)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, e: RequestValidationError):
    fields = {}
    for err in e.errors():
        name = ".".join(str(x) for x in err["loc"] if x not in ("body", "query", "path", "form"))
        fields[name or "request"] = err["msg"]
    return JSONResponse(status_code=400, content={"error": "Validation failed", "fields": fields})


@app.exception_handler(HTTPException)
async def http_error(_: Request, e: HTTPException):
    return JSONResponse(status_code=e.status_code, content={"error": "Not found" if e.status_code == 404 else str(e.detail)})


@app.exception_handler(Exception)
async def unexpected(_: Request, e: Exception):
    log.error("Unhandled error: %s", type(e).__name__)
    return JSONResponse(status_code=500, content={"error": "Something went wrong. Please try again"})

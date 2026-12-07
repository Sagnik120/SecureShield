import os
from datetime import date


def env(name, default=""):
    return os.getenv(name) or default


DATABASE_URL = env("DATABASE_URL")
JWT_SECRET = env("JWT_SECRET", "local-dev-only-secret-change-me-32bytes")
TOKEN_MINUTES = int(env("TOKEN_MINUTES", "120"))
CORS_ORIGINS = [o.strip() for o in env("CORS_ORIGINS", "http://localhost:5173,http://localhost:8081").split(",") if o.strip()]
APP_TODAY = env("APP_TODAY")
AGENT_URL = env("AGENT_URL", "http://localhost:8082")
ON_CLOUD_RUN = bool(env("K_SERVICE"))


def today():
    return date.fromisoformat(APP_TODAY) if APP_TODAY else date.today()

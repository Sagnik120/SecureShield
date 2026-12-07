# SecureShield — GCP Deployment Contract (for the coding agent)

Read this file before writing or changing any code. It describes the rules the code must follow so that every push to `main` builds, tests and deploys automatically to our existing Google Cloud setup. **MUST** = required for deployment to work. **MUST NOT** = will break the pipeline or the security model.

## 1. What already exists (do not rebuild it)

- Google Cloud project, Cloud Run services, Secret Manager secrets, Artifact Registry, Cloud Build triggers, an Application Load Balancer (IP `136.81.217.12`) and Cloud Armor already exist and are managed by the scripts in `infra/`.
- Pipeline per service, started by a merge to `main` that changes that service's folder: build Docker image → push → deploy a candidate revision with 0% traffic → smoke test → promote to 100%.
- Pull requests run GitHub Actions (`.github/workflows/ci.yml`). Branch protection on `main` requires the jobs `unit`, `web-build`, `integration`, `docker-build` to pass.
- Team decision: **the backend is Python 3.12 + FastAPI** (replaces the Java/Spring Boot rule). AI orchestration (AI-A advisor, AI-B RAG) lives inside the backend. So we deploy **two** services. Roles in scope: **Customer and Admin** (officer, manager, underwriter and AI-C are out of scope).

| Cloud Run service | Repo folder | Tech | Public |
|---|---|---|---|
| `web` | `frontend/` | React 19 + Vite, served by nginx | yes |
| `api` | `backend/` | Python 3.12 + FastAPI (uvicorn), Neon Postgres; AI-A and AI-B added later | yes |

| `agent` | `agent/` | Python 3.12 + FastAPI boilerplate for the AI assistant and RAG (filled in later) | internal |

The `agent` service is enabled: the cloud owner sets `AGENT_DIR=agent` (section 14).

## 2. Repository layout (MUST)

```
repo-root/
  frontend/                  React app (one Dockerfile at frontend/Dockerfile)
    Dockerfile  nginx/default.conf.template  index.html  package.json  package-lock.json
    public/config.js  src/api.js  src/...
  backend/                   FastAPI app (one Dockerfile at backend/Dockerfile)
    Dockerfile  requirements.txt
    app/main.py                              app, error handlers, startup (migrations + seed)
    app/routers/...                          one router per module (see section 5)
    app/migrations/V1__schema.sql, V2__seed_reference.sql, ...
    app/knowledge/*.md                       approved documents for AI-B (with front matter)
    tests/                                   pytest unit tests (no DB, no network)
  tests/integration/test_flow.py            HTTP tests run by CI against the running backend
  infra/                     PROVIDED. Do not edit (except as noted in section 11)
  .github/workflows/ci.yml   CI (section 9)
  docs/                      submission documents (architecture, AI evidence, safety, AI usage log, demo script)
  docker-compose.yml  README.md  .gitignore  .env.example
```

- MUST: exactly one top-level folder per deployable service, each with its own `Dockerfile` at the folder root. The folder is the Docker build context.
- MUST NOT: put shared code outside these folders that the Dockerfiles need (the build context is only the folder).
- MUST NOT: commit `__pycache__/`, `.venv/`, `node_modules/`, `dist/`, `.env`, keys or real data.

## 3. Universal container rules (both services)

- MUST listen on the port in the `PORT` environment variable (Cloud Run sets `8080`). Default to 8080 locally.
- MUST be stateless: no files written to local disk that must survive (Cloud Run disk is temporary and per instance). Uploaded documents go into PostgreSQL (bytes or text) — not the filesystem.
- MUST log to stdout/stderr only (Cloud Logging picks it up). Never log passwords, tokens, full PAN, full mobile, full email or API keys.
- MUST read every setting from environment variables. Nothing environment-specific is hard-coded (no URLs, keys, IPs).
- MUST start within 60 seconds and keep memory within 512 MiB (backend) / 256 MiB (frontend).
- MUST accept the build argument `GIT_SHA` and expose it as an env var (already in the Dockerfiles below).

## 4. Backend contract (`backend/`, service `api`)

### 4.1 Environment variables the backend MUST read

| Variable | Source on Cloud Run | Format / default |
|---|---|---|
| `PORT` | Cloud Run | `8080` |
| `DATABASE_URL` | Secret `database-url` | `postgresql://user:pass@host/db?sslmode=require` (Neon pooled). **Not** a JDBC URL: convert it (section 4.4) |
| `JWT_SECRET` | Secret `jwt-secret` | 64 hex chars. Sign/verify auth tokens with it |
| `GEMINI_API_KEY` | Secret `gemini-api-key` | Google AI Studio key. Send as header `x-goog-api-key` |
| `GEMINI_MODEL` | Env var | `gemini-3.5-flash-lite` |
| `GEMINI_EMBED_MODEL` | Env var (optional) | default `gemini-embedding-001`, 768 dimensions |
| `CORS_ORIGINS` | Env var | comma-separated origins, e.g. `https://web-...run.app,http://136.81.217.12` |
| `GIT_SHA` | Docker build arg | commit, shown by the version endpoint |
| `K_SERVICE`, `K_REVISION` | Cloud Run | shown by the version endpoint |
| `APP_TODAY` | Env var (optional) | e.g. `2026-11-25` to reproduce the document's demo dates; empty = real date |

### 4.2 Endpoints the platform depends on (MUST, exact JSON)

The smoke test and the load balancer call these. Keep the paths and the JSON exactly as shown (compact JSON, no extra spaces).

| Method + path | Response |
|---|---|
| `GET /health` | `200 {"status":"ok"}` (no DB call) |
| `GET /api/health` | `200 {"status":"ok"}` (no DB call) |
| `GET /api/health/db` | `200 {"db":"ok"}` after `SELECT 1`; on failure `503 {"db":"error: <ExceptionName>"}` |
| `GET /api/v1/version` | `200 {"service":"<K_SERVICE>","revision":"<K_REVISION>","commit":"<GIT_SHA>"}` |

- MUST: every business endpoint starts with `/api/` (the load balancer routes `/api/*` to this service; anything else goes to the frontend).
- SHOULD: follow the API surface in the problem statement (section 3.8), e.g. `/api/auth/register`, `/api/plans`, `/api/quotes/preview`, `/api/ai/advisor`, `/api/ai/knowledge/ask`.
- MUST: errors as JSON `{"error":"message"}` (validation: `400` with `{"error":"Validation failed","fields":{...}}`); never an HTML error page, never a stack trace.
- MUST: auth with header `Authorization: Bearer <token>`. Another customer's record returns `404` (or `403`), checked on the server.

### 4.3 Dockerfile (MUST use this shape)

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
ARG GIT_SHA=dev
ENV GIT_SHA=$GIT_SHA PYTHONUNBUFFERED=1 PORT=8080
EXPOSE 8080
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips="*"
```

Required packages (pinned in `requirements.txt`): `fastapi`, `uvicorn[standard]`, `psycopg[binary]`, `psycopg-pool`, `pyjwt`, `bcrypt`, `cryptography`, `httpx`, `python-multipart`, `pypdf`, `pytest`.

### 4.4 Database connection (MUST)

`DATABASE_URL` is used as-is by psycopg 3 (it understands `postgresql://...?sslmode=require&channel_binding=require`). `app/db.py` also accepts a pasted `psql '...'` wrapper. Pool: `psycopg_pool.ConnectionPool(max_size=5)` (Neon's pooler is shared by all instances).

- MUST: schema via SQL migrations in `app/migrations` (`V1__schema.sql`, `V2__seed_reference.sql`, ...), applied once each at startup by `db.run_migrations()` (tracked in `schema_migrations`, guarded by an advisory lock). Never edit an applied migration; add a new one.
- MUST: first migration runs `CREATE EXTENSION IF NOT EXISTS vector;`. Embedding column: `vector(768)`.
- MUST: money as `NUMERIC(12,2)` in SQL and `Decimal` in Python (never float). Rounding half up to the rupee. JSON returns whole rupees as integers.
- MUST: parameterized queries only (`%s` placeholders). No string-concatenated SQL with user input.
- MUST: reference data in a migration; demo users/policies created by the idempotent seeder `app/seed.py` at startup. Seeding twice must not duplicate.
- MUST: the app starts against an empty database (migrations + seed create everything).

### 4.5 Settings (MUST)

All settings are read in `app/config.py` from environment variables with these defaults:

| Variable | Default |
|---|---|
| `PORT` | `8080` |
| `DATABASE_URL` | `postgresql://postgres:postgres@localhost:5432/secureshield` |
| `JWT_SECRET` | `local-dev-only-secret-change-me-32bytes` |
| `CORS_ORIGINS` | `http://localhost:5173,http://localhost:8081` |
| `APP_TODAY` | empty (real date) |
| `GEMINI_API_KEY` / `GEMINI_MODEL` / `GEMINI_EMBED_MODEL` / `GEMINI_TIMEOUT_MS` | empty / `gemini-3.5-flash-lite` / `gemini-embedding-001` / `20000` |
| `RAG_HIGH` / `RAG_MIN` | `0.80` / `0.65` |

### 4.6 Required platform endpoints

Implemented in `app/routers/health.py`; CORS for the `CORS_ORIGINS` list is set in `app/main.py`. Errors are JSON from the handlers in `app/main.py`.

### 4.7 AI calls (MUST)

- Gemini REST: `POST https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent` with header `x-goog-api-key`, body `{"systemInstruction":{"parts":[{"text":...}]},"contents":[{"role":"user","parts":[{"text":...}]}],"generationConfig":{"responseMimeType":"application/json","temperature":0.1}}`. Answer text: `candidates[0].content.parts[0].text`.
- Embeddings: `POST .../models/{GEMINI_EMBED_MODEL}:embedContent` body `{"content":{"parts":[{"text":...}]},"outputDimensionality":768}` → `embedding.values`. 
- MUST: timeout ≤ 20 s per model call, at most one retry; the whole request finishes in < 90 s (Cloud Run timeout 120 s). Otherwise the browser sees "Failed to fetch".
- MUST: the app starts and the core journey works with **no** `GEMINI_API_KEY` (CI runs that way). AI endpoints then return a friendly fallback (HTTP 200 with `"fallback": true`), never a 500.
- MUST: validate model JSON against the response contract (problem statement 3.9) in code; premiums only from the rating engine; never send unmasked PAN, mobile or email to the model; log every AI call to `ai_interaction` (masked input, sources, confidence, latency).
- MUST: knowledge ingestion must not block startup: it runs in a background thread and via the admin reindex endpoint; documents already `INDEXED` are skipped.

## 5. Backend package layout (SHOULD)

```
app/
  main.py         FastAPI app, CORS, JSON error handlers, startup (migrations + seed)
  core/           config.py (env vars), db.py (Neon pool + migrations), security.py (bcrypt, JWT, PAN), utils.py
  gateway/        auth.py: Bearer token -> role check (customer_only, admin_only, any_user)
  services/       rating.py: loads rating tables, calls the premium engine
  rules/          premium.py, underwriting.py, claims.py, dates.py   (pure Python, no DB)
  routers/        health, auth, plans, quotes, proposals, payments, policies, claims, admin
  migrations/     V1__schema.sql, V2__seed_reference.sql
  knowledge/      approved Markdown documents (used by the RAG step later)
  seed.py         demo users and policies, safe to run on every start
```

Rules live in code: the premium engine, underwriting, claim eligibility and the refund are plain Python functions with pytest tests, independent of FastAPI and of the AI.

## 6. Frontend contract (`frontend/`, service `web`)

- MUST: React 19 + Vite; `npm run build` outputs to `dist/`; commit `package-lock.json` (the Dockerfile runs `npm ci`).
- MUST: keep `frontend/Dockerfile` and `frontend/nginx/default.conf.template` as provided (nginx listens on 8080, serves `/config.js` from the env var `API_URL`, sends unknown paths to `index.html` for React Router, caches `/assets/`).
- MUST: `index.html` loads `<script src="/config.js"></script>` **before** the app script; `public/config.js` contains `window.APP_CONFIG = {};` for local dev.
- MUST: every API call goes through `src/api.js`, which builds the URL from `window.APP_CONFIG.apiUrl` (Cloud Run) or `import.meta.env.VITE_API_URL` (local), and adds `Authorization: Bearer <token>`. Paths start with `/api/...`. No hard-coded hosts or IPs.
- MUST NOT: put secrets or API keys in the frontend. All AI calls go through the backend.
- SHOULD: show the commit from `window.APP_CONFIG.commit` in the footer (proves which deploy is live).
- MUST: amounts formatted in INR with Indian grouping (`new Intl.NumberFormat('en-IN')`); AI screens show a loading state and the disclaimer.

## 7. Secrets and data (MUST)

- Secrets come only from env vars (Secret Manager in the cloud, `.env` locally, which is git-ignored). `.env.example` lists variable names without values.
- Synthetic data only. PAN stored encrypted (AES-GCM, key derived from `JWT_SECRET` or a separate secret) and shown masked `ABCDE****F`. Passwords with BCrypt.
- Self-registration creates only `CUSTOMER`. Staff accounts are seeded, never created through the public form.

## 8. Tests (MUST)

- `backend/tests`: pytest unit tests that need **no database and no network**: premium engine (must reproduce 14,883 / 19,239 / 21,417 / 27,951; 29,948 for 20 lakh; total 23,296), underwriting (Accepted / Referred / Declined), claim eligibility, and the AI JSON schema.
- `tests/integration/test_flow.py` (pytest + httpx), run by CI against the running backend at `BASE_URL`, with a real Postgres (pgvector) and **no Gemini key**. Must at least check: `/api/health`, `/api/health/db`, `/api/v1/version`, and one business flow (e.g. plan premiums for the Kulkarni family). Add one test per finished feature.

## 9. CI workflow (MUST use these job names)

```yaml
name: ci
on:
  pull_request:
  push:
    branches: [main]
env:
  WEB_DIR: frontend
  API_DIR: backend
jobs:
  unit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12", cache: pip, cache-dependency-path: backend/requirements.txt }
      - run: cd "$API_DIR" && pip install -q -r requirements.txt && python -m pytest -q tests
  web-build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with: { node-version: "22" }
      - run: cd "$WEB_DIR" && npm ci && npm run build
  integration:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: pgvector/pgvector:pg16
        env: { POSTGRES_PASSWORD: postgres, POSTGRES_DB: secureshield }
        ports: ["5432:5432"]
        options: >-
          --health-cmd pg_isready --health-interval 5s --health-timeout 5s --health-retries 10
    env:
      DATABASE_URL: postgresql://postgres:postgres@localhost:5432/secureshield
      JWT_SECRET: ci-only-secret-0123456789abcdef0123456789abcdef
      CORS_ORIGINS: http://localhost:5173
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12", cache: pip, cache-dependency-path: backend/requirements.txt }
      - run: pip install -q -r "$API_DIR/requirements.txt" httpx pytest
      - run: cd "$API_DIR" && nohup uvicorn app.main:app --port 8080 > /tmp/api.log 2>&1 &
      - name: Wait for the backend
        run: |
          for i in $(seq 1 60); do curl -fs localhost:8080/api/health >/dev/null && exit 0; sleep 2; done
          cat /tmp/api.log; exit 1
      - run: BASE_URL=http://localhost:8080 python -m pytest -q tests/integration
      - if: failure()
        run: cat /tmp/api.log
  docker-build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -q -t ci-web "$WEB_DIR" && docker build -q -t ci-api "$API_DIR"
```

## 10. What happens after a merge (do not change)

`infra/cloudbuild.yaml` runs, per changed folder: `docker build` (build arg `GIT_SHA`) → push to Artifact Registry → `gcloud run deploy --no-traffic --tag=candidate` → smoke test → promote. The smoke test checks:

| Service | Check |
|---|---|
| web | `GET /` contains `<div id="root">`; `GET /config.js` contains `APP_CONFIG` |
| api | `/api/health` contains `"ok"`; `/api/health/db` contains `"db":"ok"`; `/api/v1/version` contains the commit |

If any check fails, the new version never gets traffic. Settings (env vars, secrets, memory, scaling) are set once on the service and are not changed by deploys.

## 11. MUST NOT change

- `infra/*.sh`, `infra/cloudbuild.yaml`, `infra/smoke_test.sh` (owned by the cloud owner).
- The health and version endpoints, their paths and JSON.
- The Dockerfile structure, the `PORT` handling, the `/config.js` mechanism.
- CI job names (`unit`, `web-build`, `integration`, `docker-build`): branch protection requires them.
- Never push straight to `main`: branch → pull request → green checks → merge.

## 12. Local development

```bash
cp .env.example .env                       # fill DATABASE_URL (local or Neon) and GEMINI_API_KEY
docker compose up --build                  # postgres (pgvector) + backend :8080 + frontend :8081
# or:  cd backend && uvicorn app.main:app --reload --port 8080   and   cd frontend && npm run dev (VITE_API_URL=http://localhost:8080)
BASE_URL=http://localhost:8080 pytest -q tests/integration
```

docker-compose MUST use image `pgvector/pgvector:pg16` for Postgres and pass `DATABASE_URL=postgresql://postgres:postgres@db:5432/secureshield` to the backend.

## 13. Definition of done (deployable)

- [ ] `python -m pytest backend/tests` and `npm run build` pass locally.
- [ ] Backend starts with an empty database and no `GEMINI_API_KEY`; the 4 platform endpoints answer as in 4.2.
- [ ] `docker build` works for `frontend/` and `backend/`; containers listen on `$PORT`.
- [ ] No hard-coded URLs, keys or IPs; all config from env vars; nothing secret in Git.
- [ ] Integration tests pass against the local backend.
- [ ] Pull request shows 4 green checks before merge.

## 14. One-time steps for the cloud owner (human, not the agent)

```bash
bash infra/00_init_env.sh            # GitHub repo = new repo; folders: frontend / backend / agent; model gemini-3.5-flash-lite
bash infra/07_new_repo.sh switch     # new triggers; keep the agent service (AGENT_DIR=agent); give agent the Gemini key
bash infra/07_new_repo.sh db         # new Neon database URL (pooled)
gcloud run services update api --region=asia-southeast1 --memory=512Mi   # FastAPI needs less than Java
bash infra/run_deploys.sh            # after the first skeleton is on main
bash infra/urls.sh                   # addresses for testing
```

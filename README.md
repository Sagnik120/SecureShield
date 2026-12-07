# SecureShield: Insurance Marketplace

An online health insurance marketplace with quote, comparison, transparent premium, proposal with underwriting, sandbox payment, policy issue and claim tracking. The AI plan advisor and the RAG knowledge assistant are the next phase.

| Folder | Cloud Run service | Tech |
|---|---|---|
| `backend/` | `api` | Python 3.12, FastAPI, Neon Postgres |
| `frontend/` | `web` | React 19 + Vite, nginx |

Roles: **Customer** and **Admin**. Deployment rules: [DEPLOYMENT_CONTRACT.md](DEPLOYMENT_CONTRACT.md). API guide for the frontend: [docs/API.md](docs/API.md).

## Run locally

```bash
cp .env.example .env          # put your Neon DATABASE_URL and a JWT_SECRET in .env
docker compose up --build     # backend :8080, frontend :8081
```

Or run them directly:

```bash
cd backend && python3.12 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
set -a && . ../.env && set +a && uvicorn app.main:app --reload --port 8080

cd frontend && npm ci && VITE_API_URL=http://localhost:8080 npm run dev
```

On start the backend applies the SQL migrations to Neon and seeds the demo data (safe to repeat). API reference: http://localhost:8080/api/docs. Set `APP_TODAY=2026-11-25` to reproduce the dates in the problem statement.

## Flow

```
React (frontend/)  →  GCP load balancer + Cloud Armor (rate limit)  →  FastAPI (backend/)
                                                                         gateway/auth.py  role check: CUSTOMER / ADMIN
                                                                         routers/         features
                                                                         rules/           premium, underwriting, claims
                                                                       →  Neon Postgres
```

## Tests

```bash
cd backend && python -m pytest -q tests                                # unit: no DB, no network
BASE_URL=http://localhost:8080 python -m pytest -q tests/integration   # from the repo root, backend running
```

## Demo accounts (synthetic)

| Role | Login | Password |
|---|---|---|
| Customer | neha.kulkarni@example.com | Demo@1234 |
| Customer | priya.nair@example.com | Demo@1234 |
| Admin | admin@secureshield.example | Demo@1234 |

## Rules in code

- **Premium:** `backend/app/rules/premium.py` is the only place a premium is calculated.
- **Underwriting:** `backend/app/rules/underwriting.py`.
- **Claim eligibility and the free-look refund:** `backend/app/rules/claims.py`.
- **Privacy:** the PAN is stored encrypted (AES-GCM) and shown masked. Passwords are hashed with bcrypt.

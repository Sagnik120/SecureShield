# SecureShield API: how the frontend and backend work together

The interactive reference (every field, try-it-out) is at **`/api/docs`** on the running backend.

## Request path

```
Browser (React, service "web")
   │  every call goes through src/api.js → `${APP_CONFIG.apiUrl}/api/...` + "Authorization: Bearer <token>"
   ▼
GCP Load Balancer + Cloud Armor   (rate limiting, load balancing; /api/* → api, rest → web)
   ▼
FastAPI (service "api")
   ├─ gateway/auth.py: Bearer token → role check (CUSTOMER or ADMIN)
   ├─ ownership check: a customer only ever reads their own rows (another customer's id → 404)
   ├─ rules in code: premium engine, underwriting, claim eligibility, refund
   ▼
Neon Postgres (pgvector enabled for the RAG step later)
```

## Conventions

| Topic | Rule |
|---|---|
| Auth | `POST /api/auth/login` returns `token` (valid 120 minutes). Send `Authorization: Bearer <token>`. On `401`, send the user to sign in. |
| Errors | Always JSON `{"error": "..."}`. Validation: `400 {"error":"Validation failed","fields":{"pan":"..."}}`. Show `fields` next to inputs. |
| Money | Whole rupees as integers (`21417`). Format with `new Intl.NumberFormat('en-IN')`. Never compute a premium in the browser. |
| Dates | ISO `YYYY-MM-DD`. |
| Members | `relationship` is `self`, `spouse` or `child`. In query strings: `members=self:35,spouse:33,child:6`. |
| Cover | `500000`, `1000000` or `2000000`. |

## Endpoints

| Method | Path | Role | Purpose (ps.pdf id) |
|---|---|---|---|
| GET | `/health`, `/api/health`, `/api/health/db`, `/api/v1/version` | Public | Platform checks (do not change) |
| POST | `/api/auth/otp/send` | Public | Simulated OTP; returns `demoCode` (SS-A5) |
| POST | `/api/auth/otp/verify` | Public | Marks the mobile verified |
| POST | `/api/auth/register` | Public | Registration with KYC; always creates a CUSTOMER with KYC `PENDING` (SS-A1, A2) |
| POST | `/api/auth/login` | Public | Email or mobile + password (SS-A3) |
| GET | `/api/me` | Signed in | Profile, PAN masked, KYC status and `kycNote` |
| PUT | `/api/me/kyc` | Customer | Correct name, DOB, PAN, PIN after a KYC rejection; status goes back to `PENDING` |
| GET | `/api/plans?members=&cover=&pin=&sort=&no_copay=&maternity=` | Public | Plans with engine premiums, filter and sort (SS-B1, B2, B4) |
| GET | `/api/plans/compare?ids=A,B,C[&members=&cover=]` | Public | Side by side, up to 3 (SS-B3) |
| GET | `/api/quotes/addons` | Public | Add-on list and prices |
| POST | `/api/quotes/preview` | Public | Full premium breakdown (SS-C2, C3) |
| POST | `/api/quotes` | Customer | Save quote, returns `quoteRef`, valid 7 days (SS-C5) |
| GET | `/api/quotes`, `/api/quotes/{ref}` | Customer | My saved quotes |
| POST | `/api/proposals` | Customer | Health declaration + nominee; runs underwriting (SS-D1–D4) |
| GET | `/api/proposals/{id}` | Customer | Proposal with result, `canPay` |
| POST | `/api/payments` | Customer | Sandbox pay; header `Idempotency-Key`; issues the policy (SS-E1–E3) |
| GET | `/api/payments/{id}/receipt` | Customer | Receipt (SS-E5) |
| GET | `/api/policies`, `/api/policies/{id}` | Customer | My policies, status, renewal (SS-F1, F3) |
| POST | `/api/policies/{id}/cancel` | Customer | Free-look cancellation with refund (SS-F2) |
| POST | `/api/claims` | Customer | Raise a claim on an active policy (SS-G1) |
| GET | `/api/claims`, `/api/claims/{id}` | Customer | Claim tracker (SS-G2) |
| POST | `/api/claims/{id}/documents` | Customer | Multipart `doc_type` + `file` (PDF/JPG/PNG ≤ 5 MB) (SS-G3) |
| GET/POST/PATCH | `/api/admin/plans[/{id}]` | Admin | Manage plans |
| PUT | `/api/admin/plans/{id}/rates` | Admin | Base premium per cover |
| GET/PUT | `/api/admin/rating-factors[/{type}/{key}]` | Admin | Family and age-band factors |
| GET | `/api/admin/audit-log` | Admin | Audit log (paginated) |
| GET | `/api/admin/kyc?status=PENDING` | Admin | KYC review queue (PAN shown masked) |
| POST | `/api/admin/kyc/{user_id}` | Admin | `{decision: VERIFIED or REJECTED, note}`; a note is required to reject |
| GET | `/api/admin/proposals?status=REFERRED` | Admin | Referred proposals with reasons and health declarations |
| POST | `/api/admin/proposals/{id}/decision` | Admin | `{decision: ACCEPTED or DECLINED, note}` (underwriter role) |
| GET | `/api/admin/claims?status=ELIGIBILITY_CHECK` | Admin | Claims ready for a decision, with the eligibility check |
| POST | `/api/admin/claims/{id}/decision` | Admin | `{decision: APPROVED or REJECTED, amount, note}`; amount needed to approve, note to reject |

## The customer journey, screen by screen

1. **Home, quick quote** → `GET /api/plans?members=self:35,spouse:33,child:6&cover=1000000&pin=411013`
2. **Register** → `POST /api/auth/otp/send` → `POST /api/auth/otp/verify` → `POST /api/auth/register` (store `token`)
3. **Compare** → `GET /api/plans/compare?ids=OI-CP,BG-FS,HL-PH&members=...&cover=...`
4. **Premium breakdown** → `POST /api/quotes/preview` on every change; **Continue** → `POST /api/quotes` (keep `quoteRef`)
5. **Proposal** → `POST /api/proposals` → show `status`, `reasons`, `checks`; enable **Go to payment** only if `canPay`
6. **Payment** (needs KYC `VERIFIED` by an admin, otherwise `409`) → create one `Idempotency-Key` (`crypto.randomUUID()`) when the page opens and reuse it for every click → `POST /api/payments`. `status: FAILED` → show `message`, make a new key to retry.
7. **My policies** → `GET /api/policies` (status, `freeLookEnd`, `canCancel`, `renewal.daysUntilRenewal`)
8. **Claim** → `POST /api/claims` → upload with `POST /api/claims/{id}/documents` → tracker from `GET /api/claims/{id}`
9. **AI assistant and RAG**: added in the next phase.

## Sandbox payment test values

| Method | Succeeds | Fails |
|---|---|---|
| UPI | `neha.kulkarni@okbank` | any UPI ID starting with `fail`, e.g. `fail@okbank` |
| Card | any 12–19 digit number | `4000 0000 0000 0002` |
| Net banking | any bank | bank `FAIL` |

## Demo accounts (synthetic)

| Role | Login | Password |
|---|---|---|
| Customer | neha.kulkarni@example.com | Demo@1234 |
| Customer | priya.nair@example.com | Demo@1234 |
| Admin | admin@secureshield.example | Demo@1234 |

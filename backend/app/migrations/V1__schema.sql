CREATE EXTENSION IF NOT EXISTS vector;

-- Identity ---------------------------------------------------------------
CREATE TABLE users (
  id              BIGSERIAL PRIMARY KEY,
  role            TEXT NOT NULL CHECK (role IN ('CUSTOMER', 'ADMIN')),
  email           TEXT NOT NULL UNIQUE,
  mobile          TEXT UNIQUE,
  password_hash   TEXT NOT NULL,
  status          TEXT NOT NULL DEFAULT 'ACTIVE',
  mobile_verified BOOLEAN NOT NULL DEFAULT FALSE,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE customer_profiles (
  user_id           BIGINT PRIMARY KEY REFERENCES users(id),
  full_name         TEXT NOT NULL,
  dob               DATE NOT NULL,
  pan_encrypted     TEXT NOT NULL,
  pan_masked        TEXT NOT NULL,
  pan_hash          TEXT NOT NULL UNIQUE,
  pin_code          TEXT NOT NULL,
  city              TEXT,
  kyc_status        TEXT NOT NULL DEFAULT 'PENDING' CHECK (kyc_status IN ('PENDING', 'VERIFIED')),
  consent_at        TIMESTAMPTZ NOT NULL,
  renewal_reminders BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE otp_codes (
  mobile     TEXT PRIMARY KEY,
  code       TEXT NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL,
  verified   BOOLEAN NOT NULL DEFAULT FALSE
);

-- Catalogue and rating -----------------------------------------------------
CREATE TABLE insurers (id TEXT PRIMARY KEY, name TEXT NOT NULL);

CREATE TABLE plans (
  id                     TEXT PRIMARY KEY,
  code                   TEXT NOT NULL UNIQUE,
  insurer_id             TEXT NOT NULL REFERENCES insurers(id),
  product_line           TEXT NOT NULL DEFAULT 'health',
  name                   TEXT NOT NULL,
  room_rent_rule         TEXT NOT NULL,
  copay_pct              NUMERIC(5,2) NOT NULL DEFAULT 0,
  ped_waiting_months     INT NOT NULL,
  restoration            TEXT NOT NULL,
  maternity_cover        TEXT NOT NULL,
  has_maternity          BOOLEAN NOT NULL DEFAULT FALSE,
  cashless_hospitals     INT NOT NULL,
  claim_settlement_ratio NUMERIC(5,2) NOT NULL,
  popular                BOOLEAN NOT NULL DEFAULT FALSE,
  status                 TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'INACTIVE'))
);

CREATE TABLE rating_base (
  plan_id      TEXT NOT NULL REFERENCES plans(id),
  sum_insured  BIGINT NOT NULL,
  base_premium NUMERIC(12,2) NOT NULL,
  PRIMARY KEY (plan_id, sum_insured)
);

-- family keys: 1A0C, 2A0C, 2A1C, 2A2C. age_band rows use min_age / max_age.
CREATE TABLE rating_factors (
  factor_type TEXT NOT NULL CHECK (factor_type IN ('family', 'age_band')),
  key         TEXT NOT NULL,
  min_age     INT,
  max_age     INT,
  value       NUMERIC(6,3) NOT NULL,
  version     TEXT NOT NULL,
  PRIMARY KEY (factor_type, key, version)
);

CREATE TABLE addons (code TEXT PRIMARY KEY, name TEXT NOT NULL, price NUMERIC(12,2) NOT NULL);

CREATE TABLE app_config (key TEXT PRIMARY KEY, value TEXT NOT NULL);

-- Waiting periods per wording version, used by claim eligibility (rules in config, not in a prompt).
CREATE TABLE wording_rules (
  plan_id              TEXT NOT NULL REFERENCES plans(id),
  version              TEXT NOT NULL,
  effective_date       DATE NOT NULL,
  superseded_on        DATE,
  ped_waiting_months   INT NOT NULL,
  initial_waiting_days INT NOT NULL DEFAULT 30,
  PRIMARY KEY (plan_id, version)
);

-- Journey -------------------------------------------------------------------
CREATE SEQUENCE quote_ref_seq START 1125;
CREATE SEQUENCE policy_no_seq START 4581;
CREATE SEQUENCE claim_no_seq START 388;

CREATE TABLE quotes (
  id            BIGSERIAL PRIMARY KEY,
  quote_ref     TEXT NOT NULL UNIQUE,
  customer_id   BIGINT NOT NULL REFERENCES users(id),
  plan_id       TEXT NOT NULL REFERENCES plans(id),
  sum_insured   BIGINT NOT NULL,
  members       JSONB NOT NULL,
  base          NUMERIC(12,2) NOT NULL,
  family_factor NUMERIC(6,3) NOT NULL,
  age_factor    NUMERIC(6,3) NOT NULL,
  plan_premium  NUMERIC(12,2) NOT NULL,
  discount      NUMERIC(12,2) NOT NULL,
  addons        JSONB NOT NULL,
  addons_total  NUMERIC(12,2) NOT NULL,
  taxes         NUMERIC(12,2) NOT NULL,
  total         NUMERIC(12,2) NOT NULL,
  monthly       NUMERIC(12,2) NOT NULL,
  valid_till    DATE NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE proposals (
  id                    BIGSERIAL PRIMARY KEY,
  quote_id              BIGINT NOT NULL REFERENCES quotes(id),
  customer_id           BIGINT NOT NULL REFERENCES users(id),
  status                TEXT NOT NULL CHECK (status IN ('ACCEPTED', 'REFERRED', 'DECLINED')),
  reasons               JSONB NOT NULL,
  checks                JSONB NOT NULL,
  nominee_name          TEXT NOT NULL,
  nominee_relationship  TEXT NOT NULL,
  nominee_share         INT NOT NULL,
  address               TEXT NOT NULL,
  pin_code              TEXT NOT NULL,
  created_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE proposal_members (
  id                BIGSERIAL PRIMARY KEY,
  proposal_id       BIGINT NOT NULL REFERENCES proposals(id),
  name              TEXT NOT NULL,
  dob               DATE NOT NULL,
  relationship      TEXT NOT NULL,
  has_condition     BOOLEAN NOT NULL DEFAULT FALSE,
  condition_details TEXT,
  condition_since   DATE
);

CREATE TABLE policies (
  id              BIGSERIAL PRIMARY KEY,
  policy_no       TEXT NOT NULL UNIQUE,
  plan_id         TEXT NOT NULL REFERENCES plans(id),
  customer_id     BIGINT NOT NULL REFERENCES users(id),
  proposal_id     BIGINT UNIQUE REFERENCES proposals(id),
  sum_insured     BIGINT NOT NULL,
  start_date      DATE NOT NULL,
  end_date        DATE NOT NULL,
  premium_paid    NUMERIC(12,2) NOT NULL,
  status          TEXT NOT NULL DEFAULT 'ISSUED' CHECK (status IN ('ISSUED', 'CANCELLED')),
  free_look_end   DATE NOT NULL,
  wording_version TEXT NOT NULL,
  nominee         JSONB,
  refund_amount   NUMERIC(12,2),
  cancelled_at    TIMESTAMPTZ,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE policy_members (
  id           BIGSERIAL PRIMARY KEY,
  policy_id    BIGINT NOT NULL REFERENCES policies(id),
  name         TEXT NOT NULL,
  dob          DATE NOT NULL,
  relationship TEXT NOT NULL,
  declared_condition TEXT
);

CREATE TABLE payments (
  id              BIGSERIAL PRIMARY KEY,
  proposal_id     BIGINT NOT NULL REFERENCES proposals(id),
  customer_id     BIGINT NOT NULL REFERENCES users(id),
  method          TEXT NOT NULL CHECK (method IN ('UPI', 'CARD', 'NETBANKING')),
  amount          NUMERIC(12,2) NOT NULL,
  status          TEXT NOT NULL CHECK (status IN ('SUCCESS', 'FAILED')),
  failure_reason  TEXT,
  idempotency_key TEXT NOT NULL UNIQUE,
  policy_id       BIGINT REFERENCES policies(id),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- At most one successful payment per proposal: a second click can never charge twice.
CREATE UNIQUE INDEX one_success_per_proposal ON payments (proposal_id) WHERE status = 'SUCCESS';

CREATE TABLE claims (
  id                 BIGSERIAL PRIMARY KEY,
  claim_no           TEXT NOT NULL UNIQUE,
  policy_id          BIGINT NOT NULL REFERENCES policies(id),
  member_id          BIGINT NOT NULL REFERENCES policy_members(id),
  customer_id        BIGINT NOT NULL REFERENCES users(id),
  hospital           TEXT NOT NULL,
  admission_date     DATE NOT NULL,
  mode               TEXT NOT NULL CHECK (mode IN ('CASHLESS', 'REIMBURSEMENT')),
  cause              TEXT NOT NULL CHECK (cause IN ('ILLNESS', 'ACCIDENT')),
  related_to_declared_condition BOOLEAN NOT NULL DEFAULT FALSE,
  estimate           NUMERIC(12,2) NOT NULL,
  consumables        NUMERIC(12,2) NOT NULL DEFAULT 0,
  status             TEXT NOT NULL DEFAULT 'INTIMATED'
                     CHECK (status IN ('INTIMATED', 'DOCUMENTS_COMPLETE', 'ELIGIBILITY_CHECK', 'DECIDED')),
  eligibility        JSONB,
  decision           TEXT,
  decided_by         BIGINT REFERENCES users(id),
  intimated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  docs_complete_at   TIMESTAMPTZ,
  eligibility_at     TIMESTAMPTZ,
  decided_at         TIMESTAMPTZ
);

CREATE TABLE claim_documents (
  id           BIGSERIAL PRIMARY KEY,
  claim_id     BIGINT NOT NULL REFERENCES claims(id),
  doc_type     TEXT NOT NULL CHECK (doc_type IN ('ID_CARD', 'DOCTORS_ADVICE', 'COST_ESTIMATE', 'DISCHARGE_SUMMARY')),
  status       TEXT NOT NULL DEFAULT 'DUE' CHECK (status IN ('DUE', 'RECEIVED')),
  file_name    TEXT,
  content_type TEXT,
  content      BYTEA,
  uploaded_at  TIMESTAMPTZ,
  UNIQUE (claim_id, doc_type)
);

CREATE TABLE audit_log (
  id        BIGSERIAL PRIMARY KEY,
  actor_id  BIGINT,
  action    TEXT NOT NULL,
  entity    TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  detail    JSONB,
  at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

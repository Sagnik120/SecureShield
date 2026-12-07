ALTER TABLE proposals
  ADD COLUMN reviewed_by BIGINT REFERENCES users(id),
  ADD COLUMN reviewed_at TIMESTAMPTZ,
  ADD COLUMN review_note TEXT;

ALTER TABLE claims
  ADD COLUMN approved_amount NUMERIC(12,2),
  ADD COLUMN decision_note   TEXT,
  ADD CONSTRAINT claims_decision_check CHECK (decision IS NULL OR decision IN ('APPROVED', 'REJECTED'));

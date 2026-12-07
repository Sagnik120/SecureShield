ALTER TABLE customer_profiles DROP CONSTRAINT customer_profiles_kyc_status_check;
ALTER TABLE customer_profiles ADD CONSTRAINT customer_profiles_kyc_status_check
  CHECK (kyc_status IN ('PENDING', 'VERIFIED', 'REJECTED'));
ALTER TABLE customer_profiles
  ADD COLUMN kyc_reviewed_by BIGINT REFERENCES users(id),
  ADD COLUMN kyc_reviewed_at TIMESTAMPTZ,
  ADD COLUMN kyc_note        TEXT;

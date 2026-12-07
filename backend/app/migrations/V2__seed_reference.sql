-- Reference data from ps.pdf section 3.12 (all invented).
INSERT INTO insurers (id, name) VALUES
  ('ORION', 'Orion Insurance'),
  ('BLUECREST', 'Bluecrest General'),
  ('HARBOR', 'Harbor Life');

INSERT INTO plans (id, code, insurer_id, name, room_rent_rule, copay_pct, ped_waiting_months, restoration,
                   maternity_cover, has_maternity, cashless_hospitals, claim_settlement_ratio, popular) VALUES
  ('OI-CB', 'CB', 'ORION',     'Care Basic',     'Up to INR 5,000 a day', 10, 36, 'None',        'Not covered',                    FALSE, 6200,  94, FALSE),
  ('OI-CP', 'CP', 'ORION',     'Care Plus',      'Single private room',    0, 36, 'Once a year', 'Not covered',                    FALSE, 6200,  94, FALSE),
  ('BG-FS', 'FS', 'BLUECREST', 'Family Shield',  'Any room',               0, 24, 'Once a year', 'Not covered',                    FALSE, 9800,  96, TRUE),
  ('HL-PH', 'PH', 'HARBOR',    'Premier Health', 'Any room',               0, 12, 'Unlimited',   'After 2 years, up to INR 50,000', TRUE, 11500, 97, FALSE);

INSERT INTO rating_base (plan_id, sum_insured, base_premium) VALUES
  ('OI-CB', 500000, 5600), ('OI-CB', 1000000, 8200),  ('OI-CB', 2000000, 11400),
  ('OI-CP', 500000, 7400), ('OI-CP', 1000000, 10600), ('OI-CP', 2000000, 14800),
  ('BG-FS', 500000, 8300), ('BG-FS', 1000000, 11800), ('BG-FS', 2000000, 16500),
                           ('HL-PH', 1000000, 15400), ('HL-PH', 2000000, 21600);

INSERT INTO rating_factors (factor_type, key, min_age, max_age, value, version) VALUES
  ('family',   '1A0C', NULL, NULL, 1.00, '2026.1'),
  ('family',   '2A0C', NULL, NULL, 1.55, '2026.1'),
  ('family',   '2A1C', NULL, NULL, 1.65, '2026.1'),
  ('family',   '2A2C', NULL, NULL, 1.75, '2026.1'),
  ('age_band', '0-30',  0,  30, 1.00, '2026.1'),
  ('age_band', '31-35', 31, 35, 1.10, '2026.1'),
  ('age_band', '36-40', 36, 40, 1.25, '2026.1'),
  ('age_band', '41-45', 41, 45, 1.45, '2026.1'),
  ('age_band', '46-50', 46, 50, 1.75, '2026.1');

INSERT INTO addons (code, name, price) VALUES
  ('CRITICAL_ILLNESS',  'Critical illness cover',  2300),
  ('PERSONAL_ACCIDENT', 'Personal accident cover',  650),
  ('OPD',               'Outpatient (OPD) cover',  1400);

INSERT INTO app_config (key, value) VALUES
  ('rating_version', '2026.1'),
  ('online_discount_pct', '5'),
  ('tax_pct', '0'),
  ('free_look_days', '30'),
  ('quote_valid_days', '7'),
  ('grace_days', '30');

INSERT INTO wording_rules (plan_id, version, effective_date, superseded_on, ped_waiting_months, initial_waiting_days) VALUES
  ('BG-FS', '2025.2', '2025-01-01', '2026-03-31', 36, 30),
  ('BG-FS', '2026.1', '2026-04-01', NULL,         24, 30),
  ('OI-CP', '2025.1', '2025-01-01', NULL,         36, 30),
  ('OI-CB', '2025.1', '2025-01-01', NULL,         36, 30),
  ('HL-PH', '2025.1', '2025-01-01', NULL,         12, 30);

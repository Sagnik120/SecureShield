"""Demo users and policies from ps.pdf 3.12. Safe to run on every start."""
import json
import logging
from datetime import date

from app.core import security
from app.core.db import connect, one_row
from app.services.rating import premium_for
from app.rules.dates import age_on

log = logging.getLogger("seed")
PASSWORD = "Demo@1234"

USERS = [
    {"email": "neha.kulkarni@example.com", "mobile": "9876543210", "role": "CUSTOMER",
     "profile": {"full_name": "Neha Kulkarni", "dob": date(1991, 3, 14), "pan": "ABCDE1234F", "pin": "411013", "city": "Pune"}},
    {"email": "priya.nair@example.com", "mobile": "9876501234", "role": "CUSTOMER",
     "profile": {"full_name": "Priya Nair", "dob": date(1988, 5, 10), "pan": "PQRSN5678K", "pin": "560001", "city": "Bengaluru"}},
    {"email": "admin@secureshield.example", "mobile": None, "role": "ADMIN", "profile": None},
]

POLICIES = [
    {"policy_no": "POL-HF-25-001207", "email": "neha.kulkarni@example.com", "plan_id": "OI-CP", "sum_insured": 1_000_000,
     "start": date(2026, 1, 14), "end": date(2027, 1, 13), "wording": "2025.1",
     "member": ("Neha Kulkarni", date(1991, 3, 14)), "nominee": {"name": "Aditya Kulkarni", "relationship": "spouse", "share": 100}},
    {"policy_no": "POL-HF-25-003108", "email": "priya.nair@example.com", "plan_id": "BG-FS", "sum_insured": 1_000_000,
     "start": date(2025, 10, 22), "end": date(2027, 10, 21), "wording": "2025.2",
     "member": ("Priya Nair", date(1988, 5, 10)), "declared": "Knee condition",
     "nominee": {"name": "Arjun Nair", "relationship": "spouse", "share": 100}},
]


def run() -> None:
    with connect() as conn:
        for u in USERS:
            row = one_row(conn, "INSERT INTO users (role, email, mobile, password_hash, mobile_verified) VALUES (%s,%s,%s,%s,%s) "
                                "ON CONFLICT (email) DO NOTHING RETURNING id",
                          (u["role"], u["email"], u["mobile"], security.hash_password(PASSWORD), u["mobile"] is not None))
            if row and u["profile"]:
                p = u["profile"]
                conn.execute("INSERT INTO customer_profiles (user_id, full_name, dob, pan_encrypted, pan_masked, pan_hash, pin_code, "
                             "city, kyc_status, consent_at, renewal_reminders) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'VERIFIED',now(),TRUE)",
                             (row["id"], p["full_name"], p["dob"], security.encrypt_pan(p["pan"]), security.mask_pan(p["pan"]),
                              security.pan_hash(p["pan"]), p["pin"], p["city"]))

        for pol in POLICIES:
            if one_row(conn, "SELECT 1 FROM policies WHERE policy_no = %s", (pol["policy_no"],)):
                continue
            user = one_row(conn, "SELECT id FROM users WHERE email = %s", (pol["email"],))
            name, dob = pol["member"]
            q = premium_for(conn, pol["plan_id"], pol["sum_insured"], [{"relationship": "self", "age": age_on(dob, pol["start"])}])
            row = one_row(conn, "INSERT INTO policies (policy_no, plan_id, customer_id, sum_insured, start_date, end_date, premium_paid, "
                                "free_look_end, wording_version, nominee) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                          (pol["policy_no"], pol["plan_id"], user["id"], pol["sum_insured"], pol["start"], pol["end"], q["total"],
                           date.fromordinal(pol["start"].toordinal() + 29), pol["wording"], json.dumps(pol["nominee"])))
            conn.execute("INSERT INTO policy_members (policy_id, name, dob, relationship, declared_condition) VALUES (%s,%s,%s,'self',%s)",
                         (row["id"], name, dob, pol.get("declared")))
    log.info("Demo seed checked")

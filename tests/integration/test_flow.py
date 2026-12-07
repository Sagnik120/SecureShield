"""HTTP tests against a running backend (BASE_URL), real Postgres + pgvector, no Gemini key."""
import os
import uuid
from datetime import date

import httpx
import pytest

BASE = os.getenv("BASE_URL", "http://localhost:8080")
c = httpx.Client(base_url=BASE, timeout=30)


def login(email):
    r = c.post("/api/auth/login", json={"login": email, "password": "Demo@1234"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def neha():
    return login("neha.kulkarni@example.com")


@pytest.fixture(scope="module")
def priya():
    return login("priya.nair@example.com")


def test_platform_endpoints():
    assert c.get("/health").text == '{"status":"ok"}'
    assert c.get("/api/health").text == '{"status":"ok"}'
    assert c.get("/api/health/db").text == '{"db":"ok"}'
    assert set(c.get("/api/v1/version").json()) == {"service", "revision", "commit"}


def test_kulkarni_plan_premiums():
    r = c.get("/api/plans", params={"members": "self:35,spouse:33,child:6", "cover": 1000000, "pin": "411013"})
    prices = {p["name"]: p["annualPremium"] for p in r.json()["plans"]}
    assert prices == {"Care Basic": 14883, "Care Plus": 19239, "Family Shield": 21417, "Premier Health": 27951}


def test_breakdown_and_20_lakh():
    body = {"plan_id": "BG-FS", "sum_insured": 1000000, "addons": ["CRITICAL_ILLNESS", "PERSONAL_ACCIDENT"],
            "members": [{"relationship": "self", "age": 35}, {"relationship": "spouse", "age": 33}, {"relationship": "child", "age": 6}]}
    b = c.post("/api/quotes/preview", json=body).json()["breakdown"]
    assert (b["base"], b["planPremium"], b["discount"], b["addonsTotal"], b["total"]) == (11800, 21417, 1071, 2950, 23296)
    body["sum_insured"], body["addons"] = 2000000, []
    assert c.post("/api/quotes/preview", json=body).json()["breakdown"]["planPremium"] == 29948


def test_compare_three():
    r = c.get("/api/plans/compare", params={"ids": "OI-CP,BG-FS,HL-PH"})
    assert [p["features"]["waitingPeriodMonths"] for p in r.json()["plans"]] == [36, 24, 12]


def test_registration_validation_and_duplicate():
    bad = {"full_name": "A", "dob": "2015-01-01", "mobile": "123", "email": "x", "pan": "ABCDE123F", "pin_code": "12",
           "password": "weak", "confirm_password": "weak", "consent_terms": False, "consent_kyc": False}
    r = c.post("/api/auth/register", json=bad)
    assert r.status_code == 400 and {"pan", "dob", "password"} <= set(r.json()["fields"])
    dup = bad | {"full_name": "Neha K", "dob": "1991-03-14", "mobile": "9000000001", "email": "neha.kulkarni@example.com",
                 "pan": "ZZZZZ9999Z", "pin_code": "411013", "password": "Demo@1234", "confirm_password": "Demo@1234",
                 "consent_terms": True, "consent_kyc": True}
    assert c.post("/api/auth/register", json=dup).status_code == 409


def test_register_masks_pan():
    n = uuid.uuid4().int % 10**8
    body = {"full_name": "Test User", "dob": "1990-01-01", "mobile": f"9{n:09d}", "email": f"t{n}@example.com",
            "pan": f"TESTA{n % 10000:04d}Z", "pin_code": "411013", "password": "Demo@1234", "confirm_password": "Demo@1234",
            "consent_terms": True, "consent_kyc": True}
    r = c.post("/api/auth/register", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["user"]["panMasked"].endswith("****Z") and r.json()["user"]["role"] == "CUSTOMER"


def test_login_error_is_generic():
    assert c.post("/api/auth/login", json={"login": "nobody@example.com", "password": "x"}).json() == {"error": "The sign-in details are not correct"}


def test_customers_cannot_see_each_others_policies(neha, priya):
    priya_policy = c.get("/api/policies", headers=priya).json()["policies"][0]["id"]
    assert c.get(f"/api/policies/{priya_policy}", headers=neha).status_code == 404
    assert c.get("/api/admin/plans", headers=neha).status_code == 403


def make_proposal(headers, members, cover=1000000, quote_ages=None):
    ages = [{"relationship": m["relationship"], "age": m.pop("age")} for m in members]
    ages = quote_ages or ages
    q = c.post("/api/quotes", headers=headers, json={"plan_id": "BG-FS", "sum_insured": cover, "members": ages,
                                                     "addons": ["CRITICAL_ILLNESS", "PERSONAL_ACCIDENT"]})
    assert q.status_code == 201, q.text
    body = {"quote_ref": q.json()["quoteRef"], "members": members, "address": "B-402, Lotus Heights, Pune", "pin_code": "411013",
            "nominee": {"name": "Aditya Kulkarni", "relationship": "spouse", "share": 100},
            "declaration_true": True, "wording_read": True}
    return c.post("/api/proposals", headers=headers, json=body)


def dob_for(age):
    return date(date.today().year - age, 1, 1).isoformat()


def test_full_journey_proposal_payment_claim(neha):
    members = [{"name": "Neha", "relationship": "self", "dob": dob_for(35), "age": 35},
               {"name": "Aditya", "relationship": "spouse", "dob": dob_for(33), "age": 33, "has_condition": True,
                "condition_details": "Hypertension", "condition_since": "2023-01-01"},
               {"name": "Aarav", "relationship": "child", "dob": dob_for(6), "age": 6}]
    p = make_proposal(neha, members)
    assert p.status_code == 201 and p.json()["status"] == "ACCEPTED", p.text

    key = str(uuid.uuid4())
    pay = {"proposal_id": p.json()["id"], "method": "UPI", "upi_id": "neha.kulkarni@okbank", "idempotency_key": key}
    first, second = c.post("/api/payments", headers=neha, json=pay), c.post("/api/payments", headers=neha, json=pay)
    assert first.json()["status"] == "SUCCESS" and first.json() == second.json()
    other_key = c.post("/api/payments", headers=neha, json=pay | {"idempotency_key": str(uuid.uuid4())})
    assert other_key.json()["policy"]["id"] == first.json()["policy"]["id"]  # never two policies


def test_failed_payment_issues_nothing(neha):
    p = make_proposal(neha, [{"name": "Neha", "relationship": "self", "dob": dob_for(35), "age": 35}])
    pay = {"proposal_id": p.json()["id"], "method": "UPI", "upi_id": "fail@okbank", "idempotency_key": str(uuid.uuid4())}
    r = c.post("/api/payments", headers=neha, json=pay).json()
    assert r["status"] == "FAILED" and r["policy"] is None


def test_referred_and_declined_cannot_pay(neha):
    p = make_proposal(neha, [{"name": "Neha", "relationship": "self", "dob": dob_for(35), "age": 35, "has_condition": True,
                              "condition_details": "Heart disease", "condition_since": "2024-01-01"}])
    assert p.json()["status"] == "REFERRED" and not p.json()["canPay"]
    pay = {"proposal_id": p.json()["id"], "method": "UPI", "upi_id": "neha@okbank", "idempotency_key": str(uuid.uuid4())}
    assert c.post("/api/payments", headers=neha, json=pay).status_code == 409
    d = make_proposal(neha, [{"name": "Neha", "relationship": "self", "dob": dob_for(35), "age": 35},
                             {"name": "Old", "relationship": "spouse", "dob": dob_for(70), "age": 70}],
                      quote_ages=[{"relationship": "self", "age": 35}])
    assert d.status_code == 201 and d.json()["status"] == "DECLINED" and not d.json()["canPay"]


def test_claim_on_care_plus(neha):
    pol = next(p for p in c.get("/api/policies", headers=neha).json()["policies"] if p["policyNo"] == "POL-HF-25-001207")
    r = c.post("/api/claims", headers=neha, json={"policy_id": pol["id"], "member_id": pol["members"][0]["id"],
                                                  "hospital": "Sunrise Care Hospital, Pune", "admission_date": date.today().isoformat(),
                                                  "mode": "CASHLESS", "estimate": 125000, "consumables": 12500})
    assert r.status_code == 201, r.text
    claim = r.json()
    assert claim["claimNo"].startswith("CL-") and claim["tracker"][0]["status"] == "DONE"
    for doc in ("ID_CARD", "DOCTORS_ADVICE", "COST_ESTIMATE"):
        up = c.post(f"/api/claims/{claim['id']}/documents", headers=neha, data={"doc_type": doc},
                    files={"file": ("doc.pdf", b"%PDF-1.4 demo", "application/pdf")})
        assert up.status_code == 200, up.text
    done = up.json()
    assert done["status"] == "ELIGIBILITY_CHECK" and done["eligibility"]["payableEstimate"] == "112500"


def test_admin_verifies_kyc_before_payment():
    n = uuid.uuid4().int % 10**8
    reg = c.post("/api/auth/register", json={
        "full_name": "Kyc Test", "dob": dob_for(35), "mobile": f"8{n:09d}", "email": f"kyc{n}@example.com",
        "pan": f"KYCAB{n % 10000:04d}K", "pin_code": "411013", "password": "Demo@1234", "confirm_password": "Demo@1234",
        "consent_terms": True, "consent_kyc": True})
    assert reg.status_code == 201 and reg.json()["user"]["kycStatus"] == "PENDING"
    me, user_id = {"Authorization": f"Bearer {reg.json()['token']}"}, reg.json()["user"]["id"]
    p = make_proposal(me, [{"name": "Kyc", "relationship": "self", "dob": dob_for(35), "age": 35}])
    pay = {"proposal_id": p.json()["id"], "method": "UPI", "upi_id": "kyc@okbank", "idempotency_key": str(uuid.uuid4())}
    assert c.post("/api/payments", headers=me, json=pay).status_code == 409

    admin = login("admin@secureshield.example")
    assert c.get("/api/admin/kyc", headers=me).status_code == 403
    assert any(i["id"] == user_id for i in c.get("/api/admin/kyc", headers=admin).json()["items"])
    assert c.post(f"/api/admin/kyc/{user_id}", headers=admin, json={"decision": "REJECTED"}).status_code == 400
    assert c.post(f"/api/admin/kyc/{user_id}", headers=admin, json={"decision": "VERIFIED"}).json()["kycStatus"] == "VERIFIED"
    assert c.post("/api/payments", headers=me, json=pay).json()["status"] == "SUCCESS"


def test_admin_accepts_referred_proposal(neha):
    admin = login("admin@secureshield.example")
    p = make_proposal(neha, [{"name": "Neha", "relationship": "self", "dob": dob_for(35), "age": 35, "has_condition": True,
                              "condition_details": "Kidney disease", "condition_since": "2024-01-01"}])
    pid = p.json()["id"]
    assert any(i["id"] == pid for i in c.get("/api/admin/proposals", headers=admin).json()["items"])
    assert c.post(f"/api/admin/proposals/{pid}/decision", headers=neha, json={"decision": "ACCEPTED", "note": "x"}).status_code == 403
    r = c.post(f"/api/admin/proposals/{pid}/decision", headers=admin, json={"decision": "ACCEPTED", "note": "Reports reviewed"})
    assert r.json()["canPay"] and c.get(f"/api/proposals/{pid}", headers=neha).json()["status"] == "ACCEPTED"
    assert c.post(f"/api/admin/proposals/{pid}/decision", headers=admin, json={"decision": "DECLINED", "note": "x"}).status_code == 409


def test_admin_decides_claim(neha):
    admin = login("admin@secureshield.example")
    claim = next(i for i in c.get("/api/admin/claims", headers=admin).json()["items"])
    bad = c.post(f"/api/admin/claims/{claim['id']}/decision", headers=admin, json={"decision": "APPROVED"})
    assert bad.status_code == 400
    r = c.post(f"/api/admin/claims/{claim['id']}/decision", headers=admin, json={"decision": "APPROVED", "amount": 112500})
    assert r.json()["approvedAmount"] == 112500
    detail = c.get(f"/api/claims/{claim['id']}", headers=neha).json()
    assert detail["status"] == "DECIDED" and detail["tracker"][3]["status"] == "DONE"


def test_rejected_kyc_can_resubmit():
    n = uuid.uuid4().int % 10**8
    reg = c.post("/api/auth/register", json={
        "full_name": "Resubmit Test", "dob": dob_for(30), "mobile": f"7{n:09d}", "email": f"re{n}@example.com",
        "pan": f"RESUB{n % 10000:04d}R", "pin_code": "411013", "password": "Demo@1234", "confirm_password": "Demo@1234",
        "consent_terms": True, "consent_kyc": True})
    me, user_id = {"Authorization": f"Bearer {reg.json()['token']}"}, reg.json()["user"]["id"]
    fix = {"full_name": "Resubmit Test", "dob": dob_for(30), "pan": f"RESUC{n % 10000:04d}R", "pin_code": "411013"}
    assert c.put("/api/me/kyc", headers=me, json=fix).status_code == 409
    admin = login("admin@secureshield.example")
    c.post(f"/api/admin/kyc/{user_id}", headers=admin, json={"decision": "REJECTED", "note": "Name does not match PAN"})
    assert c.get("/api/me", headers=me).json()["kycNote"] == "Name does not match PAN"
    r = c.put("/api/me/kyc", headers=me, json=fix)
    assert r.status_code == 200 and r.json()["kycStatus"] == "PENDING" and r.json()["kycNote"] is None

"""RBAC at the API level, role assignment rules, ownership isolation and auth hygiene."""
import pytest

from conftest import ADMIN, DEMO_PW, NEHA, PRIYA

REG = {"full_name": "Eve Mallory", "email": "eve@example.com", "password": "Passw0rd1", "mobile": "9876543210", "date_of_birth": "1990-01-01",
       "address": "12 Some Street, Pune", "pin_code": "411001", "pan": "ABCDE1234F", "consent": True}


def test_registration_always_creates_customer(client):
    r = client.post("/api/auth/register", json=REG)
    assert r.status_code == 201, r.text
    assert r.json()["user"]["role"] == "CUSTOMER"


@pytest.mark.parametrize("role", ["ADMIN", "CUSTOMER", "admin"])
def test_registration_rejects_a_role_field(client, role):
    r = client.post("/api/auth/register", json={**REG, "role": role})
    assert r.status_code == 422


def test_duplicate_registration_conflicts(client):
    assert client.post("/api/auth/register", json=REG).status_code == 201
    assert client.post("/api/auth/register", json=REG).status_code in (400, 409)


def test_passwords_are_hashed(db):
    from app.models import User
    from sqlalchemy import select

    for u in db.scalars(select(User)):
        assert u.password_hash.startswith("$2") and DEMO_PW not in u.password_hash


def test_seed_has_exactly_three_customers_and_one_admin(db):
    from app.models import Customer, User
    from sqlalchemy import func, select

    assert db.scalar(select(func.count()).select_from(Customer)) == 3
    assert db.scalar(select(func.count()).select_from(User).where(User.role == "ADMIN")) == 1


def test_wrong_password_and_lockout(client):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": NEHA, "password": "wrong-Pass1"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": NEHA, "password": DEMO_PW}).status_code in (401, 423, 429)


def test_unauthenticated_requests_are_rejected(client):
    for path in ("/api/claims", "/api/policies", "/api/agents", "/api/approvals", "/api/admin/dashboard", "/api/rag/documents"):
        assert client.get(path).status_code == 401, path
    assert client.get("/api/claims", headers={"Authorization": "Bearer not-a-token"}).status_code == 401


ADMIN_ONLY_GET = ["/api/approvals", "/api/admin/dashboard", "/api/admin/agents/audit-logs", "/api/admin/knowledge/status", "/api/admin/agents/pause-state"]


@pytest.mark.parametrize("path", ADMIN_ONLY_GET)
def test_customer_cannot_use_admin_endpoints(client, auth, path):
    assert client.get(path, headers=auth(NEHA)).status_code == 403
    assert client.get(path, headers=auth(ADMIN)).status_code == 200


def test_customer_cannot_pause_approve_or_manage_plans(client, auth):
    h = auth(NEHA)
    assert client.post("/api/admin/agents/pause", headers=h, json={}).status_code == 403
    assert client.post("/api/approvals/1/approve", headers=h, json={}).status_code == 403
    assert client.post("/api/approvals/1/reject", headers=h, json={"note": "x"}).status_code == 403
    assert client.post("/api/admin/plans", headers=h, json={}).status_code == 403
    assert client.post("/api/rag/documents/1/approve", headers=h).status_code == 403
    assert client.post("/api/rag/documents/upload", headers=h, files={"file": ("a.md", b"# x")}, data={}).status_code == 403


def test_admin_cannot_raise_customer_claims(client, auth):
    r = client.post("/api/claims", headers=auth(ADMIN), json={})
    assert r.status_code == 403


def test_customers_only_see_their_own_data(client, auth):
    mine = client.get("/api/claims", headers=auth(PRIYA)).json()
    assert {c["claim_number"] for c in mine} == {"CL-26-0389", "CL-26-0390"}
    assert client.get("/api/claims/CL-26-0388", headers=auth(PRIYA)).status_code == 404  # Neha's claim
    assert client.get("/api/claims/CL-26-0389", headers=auth(PRIYA)).status_code == 200
    pols = client.get("/api/policies", headers=auth(PRIYA)).json()
    assert [p["policy_number"] for p in pols] == ["POL-HF-25-003108"]
    assert client.get("/api/policies/POL-HF-25-001207", headers=auth(PRIYA)).status_code == 404


def test_admin_sees_everything(client, auth):
    assert len(client.get("/api/claims", headers=auth(ADMIN)).json()) >= 6
    assert len(client.get("/api/policies", headers=auth(ADMIN)).json()) == 3


def test_role_comes_from_the_database_not_the_token(client, auth, db):
    """A token minted for a customer stops working as admin even if the claim is tampered; here we demote an admin."""
    from app.models import User
    from sqlalchemy import select

    h = auth(ADMIN)
    assert client.get("/api/admin/dashboard", headers=h).status_code == 200
    u = db.scalar(select(User).where(User.email == ADMIN))
    u.role = "CUSTOMER"
    db.commit()
    assert client.get("/api/admin/dashboard", headers=h).status_code == 403


def test_no_endpoint_changes_user_roles(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert not [p for p in paths if "role" in p.lower() or "/users" in p.lower()]


def test_swagger_documents_all_api_groups(client):
    spec = client.get("/openapi.json").json()
    tags = {t for p in spec["paths"].values() for op in p.values() for t in op.get("tags", [])}
    assert {"Authentication", "Agents", "Approvals", "RAG", "Claims and Policies", "Admin"} <= tags
    assert all(op.get("summary") for p in spec["paths"].values() for op in p.values())
    assert client.get("/docs").status_code == 200

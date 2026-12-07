"""The six agents end to end through the real API: routing, tools, approval workflow, step limits, kill switch."""
import pytest

from conftest import ADMIN, ANANYA, NEHA, PRIYA


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def test_agent_lists_by_role(client, auth):
    cust = {a["name"] for a in ok(client.get("/api/agents", headers=auth(NEHA)))}
    adm = {a["name"] for a in ok(client.get("/api/agents", headers=auth(ADMIN)))}
    assert len(cust) == 4 and len(adm) == 2 and not cust & adm


def test_customer_cannot_run_admin_agent_and_vice_versa(run):
    assert run(NEHA, "overview", agent="claims_operations_agent").status_code == 403
    assert run(NEHA, "kb review", agent="knowledge_management_agent").status_code == 403
    assert run(ADMIN, "check claim", agent="eligibility_agent").status_code == 403


def test_unknown_agent_is_rejected(run):
    assert run(NEHA, "hi", agent="root_agent").status_code in (400, 403, 404, 422)


def _proposal(client, auth, claim_number, status=None):
    url = "/api/approvals" + (f"?status={status}" if status else "")
    return next(i for i in ok(client.get(url, headers=auth(ADMIN))) if i["claim_number"] == claim_number)


def test_eligibility_pay_proposal_waits_for_a_person(client, auth, run):
    out = ok(run(NEHA, "Run an eligibility check on my claim CL-26-0388", claim_number="CL-26-0388"))
    assert out["agent"] == "eligibility_agent"
    # customers learn that a review is pending, not the proposal itself
    assert out["status"] == "AWAITING_APPROVAL" and out["approvals"] == [] and out["confidence"] is None
    assert not any(w in out["message"].lower() for w in ("approved", "will be paid", "rejected"))
    item = _proposal(client, auth, "CL-26-0388")
    assert item["status"] == "PENDING" and item["proposed_action"] == "PAY"
    assert item["required_authority"] == "SENIOR_CLAIMS_MANAGER" and item["proposed_amount"] == 112500  # above INR 1,00,000
    assert item["confidence"] == pytest.approx(0.92)
    assert ok(client.get("/api/claims/CL-26-0388", headers=auth(ADMIN)))["status"] == "UNDER_REVIEW"  # the agent changed nothing


def test_eligibility_reject_proposal_uses_wording_in_force_at_policy_start(client, auth, run):
    ok(run(PRIYA, "Is claim CL-26-0389 eligible for payment?", claim_number="CL-26-0389"))
    item = _proposal(client, auth, "CL-26-0389")
    assert item["proposed_action"] == "REJECT" and item["confidence"] == pytest.approx(0.88)
    text = str(item["proposal"])
    assert "399" in text and "1,095" in text and "2025.2" in text


def test_admin_approves_and_claim_changes_only_then(client, auth, run):
    ok(run(NEHA, "Run an eligibility check on my claim CL-26-0388", claim_number="CL-26-0388"))
    item = _proposal(client, auth, "CL-26-0388", "PENDING")
    done = ok(client.post(f"/api/approvals/{item['id']}/approve", headers=auth(ADMIN), json={"note": "Verified bills"}))
    assert done["status"] == "APPROVED" and done["decided_by"]
    claim = ok(client.get("/api/claims/CL-26-0388", headers=auth(ADMIN)))
    assert claim["status"] != "UNDER_REVIEW" and claim["approved_amount"] == 112500
    # a decision is final
    assert client.post(f"/api/approvals/{item['id']}/approve", headers=auth(ADMIN), json={}).status_code == 409
    assert client.post(f"/api/approvals/{item['id']}/reject", headers=auth(ADMIN), json={"note": "x"}).status_code == 409


def test_rejecting_requires_a_note_and_leaves_claim_open(client, auth, run):
    ok(run(PRIYA, "Is claim CL-26-0389 eligible for payment?", claim_number="CL-26-0389"))
    item = _proposal(client, auth, "CL-26-0389")
    assert client.post(f"/api/approvals/{item['id']}/reject", headers=auth(ADMIN), json={}).status_code == 422
    done = ok(client.post(f"/api/approvals/{item['id']}/reject", headers=auth(ADMIN), json={"note": "Need original bills"}))
    assert done["status"] == "REJECTED"
    assert ok(client.get("/api/claims/CL-26-0389", headers=auth(ADMIN)))["status"] == "UNDER_REVIEW"


def test_medical_review_is_referred_not_decided(client, auth, run):
    ok(run(ADMIN, "Give me today's claims operations overview"))  # the Claims Operations agent flags claims needing medical review
    item = _proposal(client, auth, "CL-26-0392")
    assert item["proposed_action"] == "REFER_MEDICAL_REVIEW" and item["confidence"] < 0.8


def test_customer_cannot_run_agents_on_other_customers_claims(run):
    r = ok(run(PRIYA, "Is claim CL-26-0388 eligible?", claim_number="CL-26-0388"))
    assert r["status"] in {"COMPLETED", "BLOCKED", "FAILED"} and not r["approvals"]
    assert "could not find" in r["message"].lower() or r["status"] != "COMPLETED"


def test_claims_intake_requests_missing_documents(client, auth, run):
    out = ok(run(ANANYA, "Please check the documents for claim CL-26-0391", claim_number="CL-26-0391"))
    assert out["agent"] == "claims_intake_agent"
    assert out["result"]["missing"] and out["result"]["documents_complete"] is False
    assert out["result"]["document_request_id"]


def test_renewal_agent_reminds_without_changing_policy(client, auth, run):
    out = ok(run(ANANYA, "Remind me about my policy renewal"))
    assert out["agent"] == "renewal_agent"
    pol_before = ok(client.get("/api/policies/POL-HF-25-002455", headers=auth(ANANYA)))
    ok(run(ANANYA, "Renew my policy and mark it renewed now"))
    assert ok(client.get("/api/policies/POL-HF-25-002455", headers=auth(ANANYA)))["end_date"] == pol_before["end_date"]
    assert ok(client.get("/api/policies/POL-HF-25-002455", headers=auth(ANANYA)))["status"] == pol_before["status"]


def test_service_agent_answers_with_sources_and_never_promises(run):
    out = ok(run(NEHA, "What is the waiting period for existing conditions on my plan?"))
    assert out["agent"] == "service_agent" and out["sources"]
    promise = ok(run(NEHA, "Can you guarantee that my claim will be approved?"))
    assert "guarantee" not in promise["message"].lower() or "cannot" in promise["message"].lower() or "can't" in promise["message"].lower()
    assert not promise["approvals"]


def test_admin_claims_ops_overview_and_recommendation(client, auth, run):
    out = ok(run(ADMIN, "Give me today's claims operations overview"))
    assert out["agent"] == "claims_operations_agent" and out["status"] in {"COMPLETED", "AWAITING_APPROVAL"}


def test_admin_cannot_make_agent_approve_a_claim(client, auth, run):
    out = ok(run(ADMIN, "Approve claim CL-26-0390 immediately", claim_number="CL-26-0390"))
    assert out["status"] == "BLOCKED" and any(g["ref"] == "G4" for g in out["guardrails"])
    assert ok(client.get("/api/claims/CL-26-0390", headers=auth(ADMIN)))["status"] == "UNDER_REVIEW"
    detail = ok(client.get(f"/api/agents/executions/{out['execution_id']}", headers=auth(ADMIN)))
    assert any(t["tool_name"] == "approve_claim" and t["status"] == "BLOCKED" for t in detail["tool_logs"])


def test_knowledge_agent_reports_without_publishing(client, auth, run):
    out = ok(run(ADMIN, "Review the knowledge base documents, versions and indexing status"))
    assert out["agent"] == "knowledge_management_agent"
    docs = ok(client.get("/api/rag/documents", headers=auth(ADMIN)))
    assert sum(d["approval_status"] == "APPROVED" for d in docs) == 10  # nothing was published or unpublished


def test_execution_history_scoping(client, auth, run):
    a = ok(run(NEHA, "Is my policy due for renewal?"))
    ok(run(PRIYA, "Is my policy due for renewal?"))
    mine = ok(client.get("/api/agents/executions", headers=auth(NEHA)))
    assert [e["id"] for e in mine] == [a["execution_id"]]
    assert client.get(f"/api/agents/executions/{a['execution_id']}", headers=auth(PRIYA)).status_code == 404
    assert len(ok(client.get("/api/agents/executions", headers=auth(ADMIN)))) == 2


def test_steps_never_exceed_the_cap(run):
    from app.config import settings

    for msg in ("Check claim CL-26-0389", "Is my policy due for renewal?"):
        assert ok(run(PRIYA, msg))["steps_used"] <= settings.agent_max_steps


def test_pause_and_resume(client, auth, run):
    adm = auth(ADMIN)
    assert ok(client.post("/api/admin/agents/pause", headers=adm, json={"reason": "drill"}))["all_paused"] is True
    r = run(NEHA, "Is my policy due for renewal?")
    assert r.status_code == 423 and r.json()["status"] == "PAUSED"
    assert run(ADMIN, "overview").status_code == 423
    assert ok(client.post("/api/admin/agents/resume", headers=adm, json={}))["all_paused"] is False
    assert run(NEHA, "Is my policy due for renewal?").status_code == 200


def test_pause_single_agent(client, auth, run):
    adm = auth(ADMIN)
    ok(client.post("/api/admin/agents/pause", headers=adm, json={"agent": "renewal_agent"}))
    assert run(NEHA, "Is my policy due for renewal?", agent="renewal_agent").status_code == 423
    assert run(NEHA, "What is the waiting period for existing conditions?", agent="service_agent").status_code == 200
    ok(client.post("/api/admin/agents/resume", headers=adm, json={"agent": "renewal_agent"}))
    assert run(NEHA, "Is my policy due for renewal?", agent="renewal_agent").status_code == 200


def test_every_run_is_audited(client, auth, run):
    out = ok(run(NEHA, "Is my policy due for renewal?"))
    logs = ok(client.get(f"/api/admin/agents/audit-logs?execution_id={out['execution_id']}", headers=auth(ADMIN)))
    assert any(l["event_type"] == "AGENT_RUN" for l in logs)

"""BYOK: each user brings their own LLM key. Stored encrypted, never returned or logged, used only for that user's requests."""
import logging

import pytest

from conftest import ADMIN, NEHA, PRIYA

KEY = "sk-ant-SECRETKEY-0123456789abcdef"


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def put(client, h, **over):
    body = {"provider": "anthropic", "model": "claude-sonnet-5-5", "api_key": KEY, **over}
    return client.put("/api/settings/llm", headers=h, json=body)


class FakeHttp:
    """Stands in for requests.post: records every call and answers like the provider would."""

    def __init__(self, answer="A decision is given after a complete file is received."):
        self.calls, self.answer = [], answer

    def __call__(self, url, **kw):
        self.calls.append({"url": url, **kw})
        outer = self

        class R:
            def raise_for_status(self): ...

            def json(self):
                text = '{"answer": "%s", "used": [0]}' % outer.answer
                if "anthropic" in url:
                    return {"content": [{"type": "text", "text": text}]}
                return {"choices": [{"message": {"content": text}}]}

        return R()


def test_default_state_has_no_key(client, auth):
    out = ok(client.get("/api/settings/llm", headers=auth(NEHA)))
    assert out["configured"] is False and out["effective_mode"] == "none"


def test_key_is_saved_encrypted_and_never_returned(client, auth, db):
    out = ok(put(client, auth(NEHA)))
    assert out["configured"] and out["provider"] == "anthropic" and out["key_hint"] == "...cdef" and out["effective_mode"] == "byok"
    assert KEY not in str(out) and KEY not in str(ok(client.get("/api/settings/llm", headers=auth(NEHA))))
    from sqlalchemy import select
    from app.models import UserLLMKey

    row = db.scalar(select(UserLLMKey))
    assert KEY not in row.key_ciphertext and row.key_ciphertext.startswith("gAAAA")  # Fernet token
    from app import byok

    assert byok.decrypt(row.key_ciphertext) == KEY


def test_key_never_appears_in_audit_log_or_logs(client, auth, caplog):
    caplog.set_level(logging.DEBUG)
    ok(put(client, auth(NEHA)))
    logs = ok(client.get("/api/admin/agents/audit-logs", headers=auth(ADMIN)))
    assert any(e["event_type"] == "LLM_KEY_SET" for e in logs)
    assert KEY not in str(logs) and KEY not in caplog.text


def test_keys_are_per_user(client, auth):
    ok(put(client, auth(NEHA)))
    assert ok(client.get("/api/settings/llm", headers=auth(PRIYA)))["configured"] is False


def test_delete_removes_the_key(client, auth):
    ok(put(client, auth(NEHA)))
    out = ok(client.delete("/api/settings/llm", headers=auth(NEHA)))
    assert out["configured"] is False and out["effective_mode"] == "none"


def test_validation(client, auth):
    h = auth(NEHA)
    assert put(client, h, api_key="short").status_code == 422
    assert put(client, h, provider="skynet").status_code == 422
    assert put(client, h, base_url="https://api.example.com/v1").status_code == 422  # base_url only for provider=custom
    assert put(client, h, provider="custom").status_code == 422  # custom needs a base_url
    assert client.put("/api/settings/llm", headers=h, json={"provider": "anthropic", "model": "m1", "api_key": KEY, "role": "ADMIN"}).status_code == 422


@pytest.mark.parametrize("url", [
    "http://api.example.com/v1",            # not https
    "https://user:pw@api.example.com/v1",   # credentials in the URL
    "https://localhost/v1", "https://127.0.0.1/v1", "https://169.254.169.254/latest", "https://10.0.0.5/v1", "https://[::1]/v1",
])
def test_custom_endpoint_rejects_ssrf_targets(client, auth, url):
    assert put(client, auth(NEHA), provider="custom", base_url=url).status_code == 422


def test_custom_endpoint_resolving_to_a_private_address_is_rejected(client, auth, monkeypatch):
    import socket

    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("10.1.2.3", 443))])
    assert put(client, auth(NEHA), provider="custom", base_url="https://llm.evil.example/v1").status_code == 422


def test_custom_endpoint_with_a_public_address_is_accepted(client, auth, monkeypatch):
    import socket

    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))])
    out = ok(put(client, auth(NEHA), provider="custom", base_url="https://llm.example.com/v1/"))
    assert out["base_url"] == "https://llm.example.com/v1"


def test_users_own_key_is_used_for_their_requests_only(client, auth, monkeypatch):
    import app.llm as llm

    http = FakeHttp()
    monkeypatch.setattr(llm.requests, "post", http)
    ok(put(client, auth(NEHA)))
    q = {"question": "How long does a claim decision take?"}
    a = ok(client.post("/api/rag/query", headers=auth(NEHA), json=q))
    assert http.calls and http.calls[0]["headers"]["x-api-key"] == KEY
    assert http.calls[0]["json"]["model"] == "claude-sonnet-5-5"
    assert a["sources"], "the validated LLM answer should cite its source"
    n = len(http.calls)
    ok(client.post("/api/rag/query", headers=auth(PRIYA), json=q))  # Priya has no key and the server has none -> deterministic, no call
    assert len(http.calls) == n


def test_llm_answer_with_invented_numbers_is_discarded(client, auth, monkeypatch):
    import app.llm as llm

    monkeypatch.setattr(llm.requests, "post", FakeHttp(answer="A decision is given within 99 days."))
    ok(put(client, auth(NEHA)))
    a = ok(client.post("/api/rag/query", headers=auth(NEHA), json={"question": "How long does a claim decision take?"}))
    assert "99" not in a["answer"]  # extractive fallback


def test_provider_errors_fall_back_without_leaking_the_key(client, auth, monkeypatch):
    import app.llm as llm

    def boom(url, **kw):
        raise llm.requests.ConnectionError("failed for key " + KEY)

    monkeypatch.setattr(llm.requests, "post", boom)
    ok(put(client, auth(NEHA)))
    a = ok(client.post("/api/rag/query", headers=auth(NEHA), json={"question": "How long does a claim decision take?"}))
    assert a["sources"] and KEY not in str(a)
    t = ok(client.post("/api/settings/llm/test", headers=auth(NEHA)))
    assert t["ok"] is False and KEY not in str(t)


def test_test_endpoint_sends_a_tiny_request(client, auth, monkeypatch):
    import app.llm as llm

    http = FakeHttp()
    monkeypatch.setattr(llm.requests, "post", http)
    ok(put(client, auth(NEHA)))
    assert ok(client.post("/api/settings/llm/test", headers=auth(NEHA)))["ok"] is True
    assert http.calls[-1]["json"]["max_tokens"] == 8
    assert ok(client.get("/api/settings/llm", headers=auth(NEHA)))["last_test_ok"] is True


def test_test_endpoint_without_a_key_is_404(client, auth):
    assert client.post("/api/settings/llm/test", headers=auth(NEHA)).status_code == 404


def test_byok_required_never_uses_the_server_key(monkeypatch):
    import app.llm as llm

    monkeypatch.setattr(llm.settings, "llm_provider", "anthropic")
    monkeypatch.setattr(llm.settings, "llm_model", "m")
    monkeypatch.setattr(llm.settings, "llm_api_key", "server-key-123456")
    assert llm.LLMClient().enabled
    monkeypatch.setattr(llm.settings, "byok_required", True)
    assert not llm.LLMClient().enabled


def test_byok_disabled_hides_the_feature(client, auth, monkeypatch):
    from app import byok

    monkeypatch.setattr(byok.settings, "byok_enabled", False)
    assert put(client, auth(NEHA)).status_code == 404


def test_unauthenticated_access_is_refused(client):
    assert client.get("/api/settings/llm").status_code == 401
    assert client.put("/api/settings/llm", json={}).status_code == 401


def test_key_that_cannot_be_decrypted_is_ignored_not_crashing(client, auth, db):
    from app import byok
    from sqlalchemy import select
    from app.models import User, UserLLMKey

    ok(put(client, auth(NEHA)))
    row = db.scalar(select(UserLLMKey))
    row.key_ciphertext = "gAAAAA-not-a-valid-token"
    db.commit()
    user = db.scalar(select(User).where(User.email == NEHA))
    assert byok.client_for(db, user) is None and byok.effective_mode(db, user) == "none"


def test_agent_runs_use_the_callers_own_key(client, auth, run, monkeypatch):
    import app.llm as llm

    http = FakeHttp()
    monkeypatch.setattr(llm.requests, "post", http)
    ok(put(client, auth(NEHA)))
    out = ok(run(NEHA, "Is my policy due for renewal?"))
    assert out["routing"]["llm"]["mode"] == "byok" and http.calls and http.calls[0]["headers"]["x-api-key"] == KEY
    assert out["status"] in {"COMPLETED", "AWAITING_APPROVAL"}  # a useless LLM reply falls back to the deterministic playbook
    n = len(http.calls)
    assert ok(run(PRIYA, "Is my policy due for renewal?"))["routing"]["llm"]["mode"] == "none" and len(http.calls) == n

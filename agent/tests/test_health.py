from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    assert client.get("/health").text == '{"status":"ok"}'
    assert client.get("/api/health").text == '{"status":"ok"}'


def test_version():
    assert set(client.get("/api/v1/version").json()) == {"service", "revision", "commit"}

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings


def test_health(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["time_wat"].endswith("+01:00")
    assert r.headers["x-request-id"]


def test_request_id_is_echoed(client: TestClient) -> None:
    r = client.get("/api/v1/health", headers={"x-request-id": "abc123"})
    assert r.headers["x-request-id"] == "abc123"


def test_not_found_uses_error_shape(client: TestClient) -> None:
    r = client.get("/api/v1/nope", headers={"x-request-id": "rid"})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    assert r.json()["error"]["request_id"] == "rid"


def test_tick_requires_secret(client: TestClient) -> None:
    assert client.post("/internal/tick").status_code == 401
    assert client.post("/internal/tick", headers={"x-tick-secret": "wrong"}).status_code == 401
    r = client.post("/internal/tick", headers={"x-tick-secret": "test-tick-secret"})
    assert r.status_code == 200 and r.json()["ok"] is True


def test_deployed_env_requires_secrets() -> None:
    with pytest.raises(ValueError, match="DATABASE_URL"):
        Settings(app_env="production", _env_file=None)  # type: ignore[call-arg]


def test_ai_cap_cannot_exceed_100() -> None:
    with pytest.raises(ValueError, match="cannot exceed 100"):
        Settings(ai_monthly_cap_usd=150, _env_file=None)  # type: ignore[call-arg]


def test_jwt_urls_derive_from_project_url() -> None:
    s = Settings(supabase_url="https://abc.supabase.co/", _env_file=None)  # type: ignore[call-arg]
    assert s.supabase_jwt_issuer == "https://abc.supabase.co/auth/v1"
    assert s.supabase_jwks_url == "https://abc.supabase.co/auth/v1/.well-known/jwks.json"

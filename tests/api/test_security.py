from __future__ import annotations

import stat

from fastapi.testclient import TestClient

from autoco_agent.api.security import SessionSigner
from autoco_agent.config import Settings
from autoco_agent.runtime.datadir import ensure_key, read_key
from tests.conftest import ORIGIN, login


def test_data_dir_and_key_are_private(client: TestClient, settings: Settings) -> None:
    assert stat.S_IMODE(settings.data_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(settings.runs_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(settings.key_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(settings.db_path.stat().st_mode) == 0o600


def test_key_is_stable_until_reset(settings: Settings) -> None:
    first = ensure_key(settings)
    assert ensure_key(settings) == first
    assert ensure_key(settings, reset=True) != first
    assert read_key(settings) != first


def test_wrong_host_is_rejected_everywhere(client: TestClient) -> None:
    for path in ("/", "/api/csrf", "/api/session"):
        response = client.get(path, headers={"Host": "evil.example:7357"})
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "FORBIDDEN_HOST"


def test_wrong_port_in_host_is_rejected(client: TestClient) -> None:
    response = client.get("/", headers={"Host": "127.0.0.1:9999"})
    assert response.status_code == 403


def test_localhost_host_is_allowed(client: TestClient) -> None:
    assert client.get("/", headers={"Host": "localhost:7357"}).status_code == 200


def test_api_requires_session(client: TestClient) -> None:
    response = client.get("/api/csrf")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


def test_session_needs_origin(client: TestClient, settings: Settings) -> None:
    key = read_key(settings)
    response = client.post("/api/session", json={"key": key})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN_ORIGIN"
    response = client.post("/api/session", json={"key": key}, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403


def test_wrong_key_is_rejected_without_echo(client: TestClient) -> None:
    response = client.post("/api/session", json={"key": "guess-123"}, headers={"Origin": ORIGIN})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_KEY"
    assert "guess-123" not in response.text
    assert "set-cookie" not in response.headers


def test_session_cookie_flags_and_csrf(client: TestClient, settings: Settings) -> None:
    key = read_key(settings)
    response = client.post("/api/session", json={"key": key}, headers={"Origin": ORIGIN})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "path=/" in cookie
    token = response.json()["csrfToken"]
    assert client.get("/api/csrf").json()["csrfToken"] == token


def test_write_requires_csrf_and_origin(client: TestClient, settings: Settings) -> None:
    token = login(client, settings)
    client.headers.pop("X-CSRF-Token")
    response = client.post("/api/flows/validate", json={"graph": {}})
    assert response.json()["error"]["code"] == "CSRF_INVALID"
    response = client.post("/api/flows/validate", json={"graph": {}}, headers={"X-CSRF-Token": "nope"})
    assert response.json()["error"]["code"] == "CSRF_INVALID"
    response = client.post(
        "/api/flows/validate",
        json={"graph": {}},
        headers={"X-CSRF-Token": token, "Origin": "http://localhost.evil.example:7357"},
    )
    assert response.json()["error"]["code"] == "FORBIDDEN_ORIGIN"


def test_too_many_wrong_keys_are_blocked(client: TestClient, settings: Settings) -> None:
    for _ in range(10):
        client.post("/api/session", json={"key": "wrong"}, headers={"Origin": ORIGIN})
    response = client.post("/api/session", json={"key": read_key(settings)}, headers={"Origin": ORIGIN})
    assert response.status_code == 429


def test_session_survives_restart_but_not_key_reset(settings: Settings) -> None:
    key = ensure_key(settings)
    signer = SessionSigner(key)
    cookie = signer.issue()
    assert SessionSigner(key).nonce_of(cookie) is not None
    assert SessionSigner("other-key").nonce_of(cookie) is None


def test_expired_or_forged_session_is_rejected() -> None:
    now = [1_000_000.0]
    signer = SessionSigner("k", clock=lambda: now[0])
    cookie = signer.issue()
    assert signer.nonce_of(cookie[:-2] + "xx") is None
    assert signer.nonce_of("a.b") is None
    now[0] += 31 * 24 * 3600
    assert signer.nonce_of(cookie) is None


def test_security_headers_and_unknown_api_path(authed: TestClient) -> None:
    response = authed.get("/api/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"


def test_invalid_json_body(client: TestClient) -> None:
    response = client.post(
        "/api/session", content=b"{not json", headers={"Origin": ORIGIN, "Content-Type": "application/json"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_JSON"

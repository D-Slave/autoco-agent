from __future__ import annotations

import json
import stat
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.api.security import SessionSigner, same_text
from autoco_agent.config import Settings
from autoco_agent.health import proof
from autoco_agent.runtime.datadir import ensure_key, read_key
from tests.conftest import BASE_URL, ORIGIN, login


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
    assert response.status_code in (401, 422)  # 500이 아니다
    assert response.json()["error"]["code"] in ("INVALID_KEY", "INVALID_REQUEST")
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


@pytest.mark.parametrize(
    "cookie",
    [
        "²³.nonce.sig",  # isdigit()는 참이지만 int()가 실패하는 숫자
        "١٢٣.nonce.sig",  # 아랍 숫자(isdecimal 참, ASCII 아님)
        "123.논스.서명",
        "9" * 40 + ".n.s",
        "a.b.c.d",
        "",
    ],
)
def test_malformed_session_cookie_is_rejected_not_crash(cookie: str) -> None:
    signer = SessionSigner("k")
    assert signer.nonce_of(cookie) is None


def test_non_ascii_key_and_csrf_compare_without_crash() -> None:
    signer = SessionSigner("k")
    assert signer.key_matches("열쇠") is False
    assert signer.key_matches("\ud800") is False  # JSON의 외톨이 서로게이트
    assert same_text("토큰", "token") is False
    assert same_text("abc", "abc") is True


def test_malformed_headers_get_401_or_403(client: TestClient, settings: Settings) -> None:
    raw_cookie = "²³.x.y".encode()
    response = client.get("/api/csrf", headers={"Cookie": b"autoco_session=" + raw_cookie})  # type: ignore[dict-item]
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
    login(client, settings)
    response = client.post(
        "/api/flows/validate",
        json={"graph": {}},
        headers={"X-CSRF-Token": "토큰".encode()},  # type: ignore[dict-item]
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CSRF_INVALID"
    response = client.post(
        "/api/session",
        content=b'{"key": "\\ud800\xec\x97\xb4"}',  # JSON의 외톨이 서로게이트 + 한글
        headers={"Origin": ORIGIN, "Content-Type": "application/json"},
    )
    assert response.status_code in (401, 422)  # 500이 아니다
    assert response.json()["error"]["code"] in ("INVALID_KEY", "INVALID_REQUEST")


def test_health_needs_no_session_and_hides_key(client: TestClient, settings: Settings) -> None:
    response = client.get("/api/health?challenge=" + "ab" * 16)
    assert response.status_code == 200
    assert response.json() == {"ok": True, "instance": None}  # nonce 없이 띄운 서버는 증명하지 않는다
    key = read_key(settings)
    assert key and key not in response.text
    assert client.get("/api/health", headers={"Host": "evil.example:7357"}).status_code == 403
    assert client.post("/api/health", headers={"Origin": ORIGIN}).status_code in (401, 403)


def test_health_proves_instance_nonce(settings: Settings) -> None:
    nonce = "c0" * 32
    with TestClient(create_app(replace(settings, instance_nonce=nonce)), base_url=BASE_URL) as client:
        challenge = "12" * 32
        body = client.get(f"/api/health?challenge={challenge}").json()
        assert body == {"ok": True, "instance": proof(nonce, challenge)}
        assert nonce not in json.dumps(body)
        assert client.get("/api/health?challenge=not-hex").json()["instance"] is None

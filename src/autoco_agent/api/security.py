"""로컬 보안(설계 4장, 계약 0.2).

- 모든 요청: `Host`가 `127.0.0.1:<포트>`·`localhost:<포트>`여야 한다(DNS 리바인딩 차단).
- `/api/*` 쓰기(POST·PUT·PATCH·DELETE): `Origin` 검사 → 세션 → `X-CSRF-Token`. `POST /api/session`은 `Origin`만.
- `/api/*` 읽기: 세션. 예외: `GET /api/health`(run.sh 준비 확인, 비밀값 없음).
- 세션 쿠키는 열쇠에서 나온 비밀로 서명한다(서버를 다시 띄워도 유지, 열쇠를 바꾸면 모두 무효).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from collections import deque
from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass, field
from typing import Any

from autoco_agent.api.errors import error_body
from autoco_agent.config import Settings

SESSION_COOKIE = "autoco_session"
SESSION_MAX_AGE = 30 * 24 * 3600
CSRF_HEADER = "x-csrf-token"
HEALTH_PATH = "/api/health"
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
SECURITY_HEADERS: list[tuple[bytes, bytes]] = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
]

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _bytes(text: str) -> bytes:
    # 헤더(latin-1)·JSON(외톨이 서로게이트 가능) 어느 글이든 예외 없이 바이트로
    return text.encode("utf-8", "surrogatepass")


def same_text(a: str, b: str) -> bool:
    """상수 시간 비교. ASCII 밖 글자가 섞여도 예외 없이 거짓."""
    return hmac.compare_digest(_bytes(a), _bytes(b))


class SessionSigner:
    def __init__(self, key: str, clock: Callable[[], float] = time.time) -> None:
        self._key = key
        self._secret = hmac.new(key.encode(), b"autoco-agent session v1", hashlib.sha256).digest()
        self._clock = clock

    def key_matches(self, candidate: str) -> bool:
        return same_text(candidate, self._key)

    def _sign(self, text: str) -> str:
        return _b64(hmac.new(self._secret, text.encode(), hashlib.sha256).digest())

    def issue(self) -> str:
        return self.issue_with_csrf()[0]

    def issue_with_csrf(self) -> tuple[str, str]:
        """(세션 쿠키 값, 그 세션의 CSRF 토큰)."""
        issued = str(int(self._clock()))
        nonce = secrets.token_urlsafe(24)
        payload = f"{issued}.{nonce}"
        return f"{payload}.{self._sign(payload)}", self.csrf_for(nonce)

    def nonce_of(self, cookie: str | None) -> str | None:
        """유효한 세션이면 그 nonce, 아니면 None."""
        if not cookie or len(cookie) > 256:
            return None
        if not cookie.isascii():
            return None
        parts = cookie.split(".")
        if len(parts) != 3 or not parts[0].isdecimal() or len(parts[0]) > 12:
            return None
        issued, nonce, signature = parts
        if not same_text(signature, self._sign(f"{issued}.{nonce}")):
            return None
        if self._clock() - int(issued) > SESSION_MAX_AGE:
            return None
        return nonce

    def csrf_for(self, nonce: str) -> str:
        return self._sign(f"csrf.{nonce}")


@dataclass
class AttemptLimiter:
    """틀린 열쇠 시도 제한(1분에 limit번)."""

    limit: int = 10
    window: float = 60.0
    clock: Callable[[], float] = time.monotonic
    _failures: deque[float] = field(default_factory=deque)

    def blocked(self) -> bool:
        now = self.clock()
        while self._failures and now - self._failures[0] > self.window:
            self._failures.popleft()
        return len(self._failures) >= self.limit

    def record_failure(self) -> None:
        self._failures.append(self.clock())


def _headers(scope: Scope) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw_name, raw_value in scope.get("headers", []):
        name = raw_name.decode("latin-1").lower()
        # 같은 이름이 여러 번 오면 검사를 통과하지 못하게 합쳐 둔다
        value = raw_value.decode("latin-1")
        result[name] = value if name not in result else result[name] + "," + value
    return result


def _cookie(header: str | None, name: str) -> str | None:
    if not header:
        return None
    for part in header.split(";"):
        key, _, value = part.strip().partition("=")
        if key == name:
            return value
    return None


class LocalSecurityMiddleware:
    def __init__(self, app: ASGIApp, settings: Settings, signer: SessionSigner) -> None:
        self.app = app
        self.settings = settings
        self.signer = signer

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rejection = self._check(scope)
        if rejection is not None:
            status, code = rejection
            await _send_json(send, status, error_body(code))
            return
        await self.app(scope, receive, _with_headers(send, scope["path"]))

    def _check(self, scope: Scope) -> tuple[int, str] | None:
        headers = _headers(scope)
        if headers.get("host") not in self.settings.allowed_hosts:
            return 403, "FORBIDDEN_HOST"
        path: str = scope["path"]
        if not (path == "/api" or path.startswith("/api/")):
            return None
        method: str = scope["method"]
        write = method in WRITE_METHODS
        if write and headers.get("origin") not in self.settings.allowed_origins:
            return 403, "FORBIDDEN_ORIGIN"
        if path == "/api/session" and method == "POST":
            return None
        if path == HEALTH_PATH and method == "GET":
            return None  # run.sh 준비 확인용, 비밀값 없음
        nonce = self.signer.nonce_of(_cookie(headers.get("cookie"), SESSION_COOKIE))
        if nonce is None:
            return 401, "UNAUTHENTICATED"
        if write and not same_text(headers.get(CSRF_HEADER, ""), self.signer.csrf_for(nonce)):
            return 403, "CSRF_INVALID"
        scope.setdefault("state", {})["session_nonce"] = nonce
        return None


def _with_headers(send: Send, path: str) -> Send:
    api = path == "/api" or path.startswith("/api/")

    async def wrapped(message: Message) -> None:
        if message["type"] == "http.response.start":
            headers = list(message.get("headers", []))
            headers.extend(SECURITY_HEADERS)
            if api:
                headers.append((b"cache-control", b"no-store"))
            message["headers"] = headers
        await send(message)

    return wrapped


async def _send_json(send: Send, status: int, body: dict[str, Any]) -> None:
    import json

    payload = json.dumps(body, ensure_ascii=False).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(payload)).encode()),
        (b"cache-control", b"no-store"),
        *SECURITY_HEADERS,
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": payload})

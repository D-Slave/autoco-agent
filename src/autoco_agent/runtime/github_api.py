"""GitHub REST 읽기(스킬 들여오기, 설계 `2026-12-06-design-page.md` 4.3·4.4·8장).

- 늘 사용자의 `gh` 로그인으로 `gh api --include --method GET <경로>`만 부른다. 호스트는 `runtime.github.GitHub`와 같이
  `AUTOCO_AGENT_GITHUB_URL`(GH_HOST)을 따른다. 토큰은 `gh auth token`으로 받아 `GH_TOKEN` 환경변수로만 넘긴다(argv 없음).
- 사용자가 준 URL을 받아 오지 않는다. 경로는 이 모듈의 함수가 검사한 레포·경로·SHA로만 만든다(퍼센트 인코딩).
- 결과: 2xx면 JSON 본문. 403·429 + 한도 표시면 `rate_limited`(다시 할 수 있는 시각), 404 `not_found`,
  401·gh 없음·로그인 안 됨 `unavailable`, 그 밖 `failed`. 오류에는 고정 종류만 담는다(gh 출력·검색어를 되풀이하지 않는다).
- 레포 정보는 5분 메모리 캐시(`RepoInfoCache`).
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

from autoco_agent.config import Settings
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.github import GitHub, GitHubError

API_TIMEOUT = 30.0
OUTPUT_LIMIT = 8 * 1024 * 1024
REPO_CACHE_SECONDS = 300.0
_HEADER = re.compile(r"^([A-Za-z0-9-]+):\s?(.*)$")
_STATUS = re.compile(r"^HTTP/[0-9.]+\s+(\d{3})")
# 쓰기 권한자 확인(라벨 트리거·PR 리뷰 반영이 같이 쓴다)
WRITE_PERMISSIONS = frozenset({"admin", "maintain", "write"})
LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


class GitHubApiError(Exception):
    """kind: unavailable · rate_limited · not_found · failed."""

    def __init__(self, kind: str, retry_at: datetime | None = None) -> None:
        super().__init__(kind)
        self.kind = kind
        self.retry_at = retry_at


@dataclass
class HttpResult:
    status: int
    headers: dict[str, str]
    body: str


def tool_context(settings: Settings) -> StepContext:
    """실행 단계 밖(API 요청)에서 gh를 부를 문맥. 로그는 남기지 않는다(검색어·내용이 로그에 들어가지 않게)."""
    return StepContext(
        settings=settings,
        run_id="",
        step_id="",
        node_id="",
        work_dir=settings.data_dir,
        run_inputs={},
        permissions=frozenset(),
        _sink=lambda _kind, _text, _extra: None,
    )


def parse_http(lines: list[str]) -> HttpResult:
    """`gh api --include` 출력: 상태 줄, 헤더 줄들, 본문(빈 줄은 프로세스 실행기가 이미 뺐다)."""
    if not lines:
        raise GitHubApiError("failed")
    match = _STATUS.match(lines[0].strip())
    if match is None:
        raise GitHubApiError("failed")
    headers: dict[str, str] = {}
    index = 1
    while index < len(lines):
        header = _HEADER.match(lines[index].rstrip("\r"))
        if header is None:
            break
        headers[header.group(1).lower()] = header.group(2).strip()
        index += 1
    return HttpResult(int(match.group(1)), headers, "\n".join(lines[index:]))


def _retry_at(headers: dict[str, str]) -> datetime | None:
    now = datetime.now(UTC)
    retry_after = headers.get("retry-after", "")
    if retry_after.isdigit():
        return now + timedelta(seconds=int(retry_after))
    reset = headers.get("x-ratelimit-reset", "")
    if reset.isdigit():
        return datetime.fromtimestamp(int(reset), UTC)
    return None


def error_of(result: HttpResult) -> GitHubApiError:
    status, headers = result.status, result.headers
    limited = (
        headers.get("x-ratelimit-remaining") == "0"
        or "retry-after" in headers
        or "rate limit" in result.body.lower()
    )
    if status in (403, 429) and limited:
        return GitHubApiError("rate_limited", _retry_at(headers))
    if status == 404:
        return GitHubApiError("not_found")
    if status == 401:
        return GitHubApiError("unavailable")
    return GitHubApiError("failed")


def can_write(permission: Any) -> bool:
    """`collaborators/<login>/permission` 응답이 write 이상인지."""
    if not isinstance(permission, dict):
        return False
    role = permission.get("role_name")
    return permission.get("permission") in WRITE_PERMISSIONS or role in WRITE_PERMISSIONS


def repo_path(repo: str, *parts: str) -> str:
    """`repos/{owner}/{name}/...`. 레포는 호출자가 검사한 값(정규식), 나머지 조각은 퍼센트 인코딩한다."""
    tail = "/".join(quote(part, safe="/") for part in parts if part)
    return f"repos/{repo}" + (f"/{tail}" if tail else "")


def with_query(path: str, **params: str | int) -> str:
    return f"{path}?{urlencode(params)}" if params else path


class GitHubApi:
    def __init__(self, settings: Settings, ctx: StepContext | None = None) -> None:
        """`ctx`를 주면 그 단계의 프로세스 그룹·가림으로 부른다(노드 안에서)."""
        self.github = GitHub(ctx if ctx is not None else tool_context(settings))

    async def get(self, path: str) -> Any:
        args = ["api", "--include", "--method", "GET", "-H", "Accept: application/vnd.github+json", path]
        try:
            out = await asyncio.wait_for(self.github.gh_capture(args, OUTPUT_LIMIT), API_TIMEOUT)
        except GitHubError as error:
            raise GitHubApiError("unavailable" if error.kind == "not_configured" else "failed") from None
        except TimeoutError:
            raise GitHubApiError("failed") from None
        result = parse_http(out.lines)
        if not 200 <= result.status < 300:
            raise error_of(result)
        try:
            return json.loads(result.body)
        except ValueError:
            raise GitHubApiError("failed") from None


@dataclass
class RepoInfoCache:
    """레포 정보(`repos/{o}/{r}`) 5분 메모리 캐시. 키는 소문자 레포."""

    seconds: float = REPO_CACHE_SECONDS
    _items: dict[str, tuple[float, dict[str, Any]]] = field(default_factory=dict)

    def get(self, repo: str) -> dict[str, Any] | None:
        item = self._items.get(repo.lower())
        if item is None or time.monotonic() - item[0] > self.seconds:
            return None
        return item[1]

    def put(self, repo: str, value: dict[str, Any]) -> None:
        if len(self._items) > 500:
            self._items.clear()
        self._items[repo.lower()] = (time.monotonic(), value)

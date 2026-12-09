"""업데이트 안내(P2 설계 6.3, API 4장).

- 하루 한 번(그리고 환경 점검 새로고침 때) 사용자의 gh로 고정 레포의 `releases/latest`에서 태그 이름만 읽는다.
  보내는 정보는 없다(평범한 API 요청). 자동으로 받거나 바꾸지 않는다.
- 태그는 `vX.Y.Z` 모양만 받는다. 릴리스 주소는 응답의 주소를 쓰지 않고 고정 레포와 태그로 만든다.
- 꺼지는 경우: 설정에서 끔, `AUTOCO_AGENT_NO_UPDATE_CHECK=1`, 개발용 git 체크아웃(설정에서 켜면 켜진다),
  github.com이 아닌 GitHub 호스트(gh 로그인이 다른 호스트라 고정 레포를 읽을 수 없다).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import Engine

from autoco_agent import __version__, install_kind
from autoco_agent.config import Settings
from autoco_agent.db.skills import get_setting
from autoco_agent.runtime.github_api import GitHubApi, GitHubApiError
from autoco_agent.runtime.notify.notifier import put_value

log = logging.getLogger(__name__)

UPDATE_REPO = "D-Slave/autoco-agent"
RELEASE_URL = f"https://github.com/{UPDATE_REPO}/releases/tag/"
NO_UPDATE_CHECK_ENV = "AUTOCO_AGENT_NO_UPDATE_CHECK"

ENABLED_KEY = "update.enabled"  # true·false, 없으면 기본(릴리스 묶음은 켬, git 체크아웃은 끔)
DISMISSED_KEY = "update.dismissed"  # 띠를 닫은 버전("0.2.1")
STATE_KEY = (
    "update.state"  # {"latest": "0.2.1"|None, "checkedAt": ISO, "attemptedAt": ISO, "error": 종류|None}
)

CHECK_EVERY = timedelta(hours=24)
RETRY_AFTER_FAILURE = timedelta(hours=1)
LOOP_WAIT_SECONDS = 3600.0
FIRST_CHECK_DELAY_SECONDS = 10.0

_TAG = re.compile(r"^v(\d{1,6})\.(\d{1,6})\.(\d{1,6})$")
_VERSION = re.compile(r"^(\d{1,6})\.(\d{1,6})\.(\d{1,6})$")


class Getter(Protocol):
    async def get(self, path: str) -> Any: ...


def parse_version(text: str) -> tuple[int, int, int] | None:
    """`X.Y.Z`(앞뒤 덧붙임 없음)만. 아니면 None."""
    match = _VERSION.fullmatch(text)
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def version_of_tag(tag: object) -> str | None:
    """`vX.Y.Z` 태그 → `X.Y.Z`. 모양이 다르면 None."""
    if not isinstance(tag, str):
        return None
    match = _TAG.fullmatch(tag)
    return f"{int(match[1])}.{int(match[2])}.{int(match[3])}" if match else None


def is_newer(latest: str | None, current: str) -> bool:
    if latest is None:
        return False
    new, now = parse_version(latest), parse_version(current)
    return new is not None and now is not None and new > now


def disabled_reason(settings: Settings, db: Engine) -> str | None:
    """확인이 꺼진 까닭(`setting`·`env`·`git`·`host`), 켜져 있으면 None."""
    enabled, _ = get_setting(db, ENABLED_KEY)
    if enabled is False:
        return "setting"
    if os.environ.get(NO_UPDATE_CHECK_ENV, "").strip() not in ("", "0"):
        return "env"
    if enabled is not True and install_kind() == "git":
        return "git"
    host = settings.github_host
    if host is not None and host != "github.com":
        return "host"
    return None


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class UpdateChecker:
    def __init__(
        self,
        settings: Settings,
        db: Engine,
        api: Getter | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        current: str = __version__,
    ) -> None:
        self.settings = settings
        self.db = db
        self._api = api
        self._clock = clock
        self.current = current
        self._lock = asyncio.Lock()
        self._kick = asyncio.Event()
        self._force = False
        self._task: asyncio.Task[None] | None = None

    # 상태 ----------------------------------------------------------------------------
    def _state(self) -> dict[str, Any]:
        state, _ = get_setting(self.db, STATE_KEY)
        return state if isinstance(state, dict) else {}

    def report(self) -> dict[str, Any]:
        reason = disabled_reason(self.settings, self.db)
        state = self._state()
        latest = state.get("latest") if reason is None else None
        latest = latest if isinstance(latest, str) and parse_version(latest) else None
        dismissed, _ = get_setting(self.db, DISMISSED_KEY)
        return {
            "current": self.current,
            "latest": latest,
            "newer": is_newer(latest, self.current) if latest else None,
            "url": f"{RELEASE_URL}v{latest}" if latest else None,
            "checkedAt": state.get("checkedAt") if reason is None else None,
            "enabled": reason is None,
            "disabledReason": reason,
            "dismissed": latest is not None and dismissed == latest,
        }

    def dismiss(self, version: str) -> None:
        put_value(self.db, DISMISSED_KEY, version)

    def set_enabled(self, enabled: bool) -> None:
        put_value(self.db, ENABLED_KEY, enabled)
        if enabled:
            self.kick(force=False)

    # 확인 ----------------------------------------------------------------------------
    def _due(self, state: dict[str, Any], now: datetime) -> bool:
        checked = _parse_time(state.get("checkedAt"))
        attempted = _parse_time(state.get("attemptedAt"))
        if attempted is not None and attempted > now:
            return True  # 시계가 뒤로 갔다
        if state.get("error") and attempted is not None:
            return now - attempted >= RETRY_AFTER_FAILURE
        return checked is None or now - checked >= CHECK_EVERY

    async def check(self, force: bool = False) -> None:
        """꺼져 있으면 아무것도 하지 않는다. `force`가 아니면 24시간에 한 번(실패 뒤엔 1시간 뒤 다시)."""
        async with self._lock:
            if disabled_reason(self.settings, self.db) is not None:
                return
            state = self._state()
            now = self._clock()
            if not force and not self._due(state, now):
                return
            api = self._api or GitHubApi(self.settings)
            stamp = now.isoformat()
            try:
                body = await api.get(f"repos/{UPDATE_REPO}/releases/latest")
            except GitHubApiError as error:
                if error.kind == "not_found":  # 아직 릴리스가 없다
                    put_value(self.db, STATE_KEY, {"latest": None, "checkedAt": stamp, "attemptedAt": stamp})
                    return
                put_value(self.db, STATE_KEY, {**state, "attemptedAt": stamp, "error": error.kind})
                return
            tag = body.get("tag_name") if isinstance(body, dict) else None
            latest = version_of_tag(tag)
            if latest is None:
                put_value(self.db, STATE_KEY, {**state, "attemptedAt": stamp, "error": "invalid_tag"})
                return
            put_value(self.db, STATE_KEY, {"latest": latest, "checkedAt": stamp, "attemptedAt": stamp})

    # 수명 ----------------------------------------------------------------------------
    def kick(self, force: bool = True) -> None:
        """다음 확인을 곧 하게 한다(환경 점검 새로고침, 켜기)."""
        self._force = self._force or force
        self._kick.set()

    async def start(self, first_delay: float = FIRST_CHECK_DELAY_SECONDS) -> None:
        self._kick = asyncio.Event()
        self._task = asyncio.create_task(self._loop(first_delay), name="update-check")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self, first_delay: float) -> None:
        wait = first_delay
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._kick.wait(), wait)
            self._kick.clear()
            force, self._force = self._force, False
            try:
                await self.check(force=force)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("update check failed")
            wait = LOOP_WAIT_SECONDS

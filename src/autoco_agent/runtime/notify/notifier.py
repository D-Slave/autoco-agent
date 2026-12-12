"""알림기(P2 설계 3.1): 실행 사건(`run_events`의 `run`)을 읽어 알림을 보낸다.

- 읽은 사건 위치를 `settings`에 남겨 서버를 다시 켜도 이어서 읽는다. 처음 켤 때는 지금까지의 사건을 건너뛴다.
- 같은 실행·같은 사건은 한 번만(`notifications_sent` 고유 키). 승인 대기는 기다리는 단계마다 한 번.
- 같은 사건이 몰리면: 처음 것은 바로 보내고, 그 뒤 1분 안의 것은 모아 1분이 차면 `<사건> N건` 하나로 보낸다.
- 보내기 실패는 서버 로그와 `lastFailure`에 남기고 실행에는 영향을 주지 않는다.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import Engine, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from autoco_agent.config import Settings
from autoco_agent.core.errors import StepErrorCode, step_error_message
from autoco_agent.core.run_state import RunStatus, StepStatus
from autoco_agent.db import runs as runs_repo
from autoco_agent.db.models import NotificationSentRow, RunEventRow, RunRow, StepRow, utcnow
from autoco_agent.db.skills import VersionConflict, get_setting, put_setting
from autoco_agent.runtime.notify import channels
from autoco_agent.runtime.notify.envfile import slack_config
from autoco_agent.runtime.notify.message import (
    SETTING_OF,
    EventKind,
    Message,
    Notice,
    grouped,
    safe_number,
    safe_repo,
)
from autoco_agent.runtime.views import iso

log = logging.getLogger(__name__)

Channel = Literal["desktop", "slack"]
SETTINGS_KEY = "notifications.settings"
FAILURE_KEY = "notifications.lastFailure"
CURSOR_KEY = "notifications.cursor"
IDLE_WAIT = 30.0
BATCH = 200

DEFAULT_EVENTS: dict[str, bool] = {
    "waitingHuman": True,
    "failed": True,
    "succeeded": True,
    "rejectedOrCancelled": False,
    "labelTriggered": False,
    "budgetExceeded": True,
    "budgetWarning": True,
}
DEFAULT_CHANNELS: dict[str, bool] = {"desktop": True, "slack": True}


def put_value(db: Engine, key: str, value: Any) -> None:
    """버전과 상관없이 덮어쓴다(알림기·설정 API만 쓰는 키)."""
    for _ in range(5):
        _, version = get_setting(db, key)
        try:
            put_setting(db, key, value, version)
            return
        except VersionConflict:
            continue
    raise RuntimeError(f"setting {key} kept changing")


def load_preferences(db: Engine) -> dict[str, dict[str, bool]]:
    raw, _ = get_setting(db, SETTINGS_KEY)
    stored = raw if isinstance(raw, dict) else {}
    events = {**DEFAULT_EVENTS}
    channel_flags = {**DEFAULT_CHANNELS}
    for key, value in (stored.get("events") or {}).items():
        if key in events and isinstance(value, bool):
            events[key] = value
    for key, value in (stored.get("channels") or {}).items():
        if key in channel_flags and isinstance(value, bool):
            channel_flags[key] = value
    return {"events": events, "channels": channel_flags}


def save_preferences(db: Engine, events: dict[str, bool], channel_flags: dict[str, bool]) -> None:
    current = load_preferences(db)
    current["events"].update({k: v for k, v in events.items() if k in DEFAULT_EVENTS})
    current["channels"].update({k: v for k, v in channel_flags.items() if k in DEFAULT_CHANNELS})
    put_value(db, SETTINGS_KEY, current)


def last_failure(db: Engine) -> dict[str, Any] | None:
    raw, _ = get_setting(db, FAILURE_KEY)
    return raw if isinstance(raw, dict) else None


def record_failure(db: Engine, channel: Channel, detail: str) -> None:
    put_value(db, FAILURE_KEY, {"channel": channel, "at": iso(utcnow()), "detail": detail[:200]})


@dataclass
class _Pending:
    last_sent: float = -1e18
    queued: list[Notice] = field(default_factory=list)


Sender = Callable[[Channel, Message], Awaitable[None]]


class Notifier:
    def __init__(
        self,
        settings: Settings,
        db: Engine,
        *,
        sender: Sender | None = None,
        clock: Callable[[], float] = time.monotonic,
        window: float | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self._sender = sender
        self._clock = clock
        self._window = settings.notify_group_seconds if window is None else window
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._pending: dict[EventKind, _Pending] = {}
        self._direct: list[Notice] = []  # 실행 사건이 아닌 알림(비용 한도)

    # 수명 ----------------------------------------------------------------------------
    async def start(self) -> None:
        cursor, _ = get_setting(self.db, CURSOR_KEY)
        if not isinstance(cursor, int):
            # 처음 켤 때는 지난 사건을 알리지 않는다
            put_value(self.db, CURSOR_KEY, self._max_event_id())
        self._wake = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="notifier")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def wake(self, _run_id: str | None = None) -> None:
        self._wake.set()

    def push(self, notice: Notice) -> None:
        """실행 사건으로 오지 않는 알림(한도로 건너뛴 라벨 실행·한도 알림 기준)을 다음 차례에 보낸다."""
        self._direct.append(notice)
        self.wake()

    # 바깥에서 부르는 보내기(시험 보내기) -------------------------------------------------
    async def send(self, channel: Channel, message: Message) -> None:
        """한 채널로 보낸다. 실패면 NotifyError(설정 미비면 SlackNotConfigured)."""
        if self._sender is not None:
            await self._sender(channel, message)
            return
        if channel == "desktop":
            tool = channels.find_desktop_tool(self.settings.child_path)
            if tool is None:
                raise channels.NotifyError(channels.desktop_hint())
            await channels.send_desktop(tool, message, self.settings.child_path)
            return
        config = slack_config(self.settings.data_dir)
        if config.url is None:
            raise SlackNotConfigured(config.problem or "missing")
        try:
            await channels.send_slack(config.url, message)
        except channels.NotifyError as error:
            raise channels.NotifyError(error.detail.replace(config.url, "[가림]")) from None

    # 고리 ----------------------------------------------------------------------------
    async def _loop(self) -> None:
        while True:
            try:
                await self.process()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("notifier pass failed")
            timeout = self._next_flush_in()
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout)

    def _next_flush_in(self) -> float:
        now = self._clock()
        deadlines = [p.last_sent + self._window - now for p in self._pending.values() if p.queued]
        return max(0.05, min(deadlines)) if deadlines else IDLE_WAIT

    async def process(self) -> None:
        """새 사건을 읽어 보내고, 1분이 찬 묶음을 보낸다(테스트가 직접 부른다)."""
        direct, self._direct = self._direct, []
        for pushed in direct:
            if load_preferences(self.db)["events"][SETTING_OF[pushed.kind]]:
                await self._offer(pushed)
        while True:
            cursor, _ = get_setting(self.db, CURSOR_KEY)
            after = cursor if isinstance(cursor, int) else 0
            rows = self._events_after(after)
            for row in rows:
                notice = self._notice_for(row)
                if notice is not None:
                    await self._offer(notice)
            if rows:
                put_value(self.db, CURSOR_KEY, rows[-1].id)
            if len(rows) < BATCH:
                break
        await self._flush_due()

    # 사건 → 알림 ----------------------------------------------------------------------
    def _max_event_id(self) -> int:
        with Session(self.db) as session:
            return int(session.exec(select(func.max(RunEventRow.id))).one() or 0)

    def _events_after(self, after: int) -> list[RunEventRow]:
        statement = (
            select(RunEventRow)
            .where(col(RunEventRow.id) > after, col(RunEventRow.kind) == "run")
            .order_by(col(RunEventRow.id))
            .limit(BATCH)
        )
        with Session(self.db) as session:
            return list(session.exec(statement))

    def _notice_for(self, row: RunEventRow) -> Notice | None:
        try:
            summary = json.loads(row.data_json).get("run") or {}
        except ValueError:
            return None
        status = summary.get("status")
        run = runs_repo.get_run(self.db, row.run_id)
        if run is None:
            return None
        steps = runs_repo.current_steps(self.db, run.id)
        kind, key, error_title = self._classify(run, status, steps)
        budget = _budget_detail(steps) if status == RunStatus.FAILED.value else None
        if budget is not None:
            # 한도로 실패한 실행은 한도 알림 하나만(같은 열쇠라 실패 알림과 겹치지 않는다)
            kind = "budgetExceeded"
        if kind is None or key is None:
            return None
        if not load_preferences(self.db)["events"][SETTING_OF[kind]]:
            return None
        if not self._claim(run.id, key):
            return None
        inputs = _loads(run.inputs_json)
        return Notice(
            kind=kind,
            run_id=run.id,
            flow_name=run.flow_name,
            repo=safe_repo(inputs.get("repo")),
            issue=safe_number(inputs.get("issue")),
            pr=_pr_number(steps),
            error_title=error_title,
            budget=budget,
        )

    def _classify(
        self, run: RunRow, status: Any, steps: list[StepRow]
    ) -> tuple[EventKind | None, str | None, str | None]:
        if status == RunStatus.WAITING_HUMAN.value:
            waiting = sorted(s.id for s in steps if s.status == StepStatus.WAITING_HUMAN.value)
            return ("waitingHuman", f"waitingHuman:{waiting[0]}", None) if waiting else (None, None, None)
        if status == RunStatus.SUCCEEDED.value:
            return "succeeded", "succeeded", None
        if status == RunStatus.FAILED.value:
            return "failed", "failed", _error_title(steps)
        if status == RunStatus.REJECTED.value:
            return "rejected", "rejected", None
        if status == RunStatus.CANCELLED.value:
            return "cancelled", "cancelled", None
        if status == RunStatus.QUEUED.value and _trigger_kind(run) == "label":
            return "labelTriggered", "labelTriggered", None
        return None, None, None

    def _claim(self, run_id: str, key: str) -> bool:
        with Session(self.db) as session:
            session.add(NotificationSentRow(run_id=run_id, event_key=key))
            try:
                session.commit()
            except IntegrityError:
                return False
        return True

    # 묶기·보내기 ----------------------------------------------------------------------
    async def _offer(self, notice: Notice) -> None:
        pending = self._pending.setdefault(notice.kind, _Pending())
        now = self._clock()
        if not pending.queued and now - pending.last_sent >= self._window:
            pending.last_sent = now
            await self._deliver([notice])
            return
        pending.queued.append(notice)

    async def _flush_due(self) -> None:
        now = self._clock()
        for pending in self._pending.values():
            if pending.queued and now - pending.last_sent >= self._window:
                batch, pending.queued = pending.queued, []
                pending.last_sent = now
                await self._deliver(batch)

    async def _deliver(self, notices: list[Notice]) -> None:
        message = grouped(notices, self.settings.port)
        flags = load_preferences(self.db)["channels"]
        targets: list[Channel] = []
        if flags["desktop"]:
            targets.append("desktop")
        if flags["slack"] and (self._sender is not None or slack_config(self.settings.data_dir).url):
            targets.append("slack")
        for channel in targets:
            try:
                await self.send(channel, message)
            except SlackNotConfigured as missing:
                record_failure(self.db, channel, f"Slack 웹훅 주소를 읽을 수 없습니다({missing.reason})")
            except channels.NotifyError as error:
                log.warning("notification via %s failed: %s", channel, error.detail)
                record_failure(self.db, channel, error.detail)


class SlackNotConfigured(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _loads(raw: str | None) -> dict[str, Any]:
    try:
        value = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _trigger_kind(run: RunRow) -> str | None:
    kind = _loads(run.trigger_json).get("kind")
    return kind if isinstance(kind, str) else None


def _error_title(steps: list[StepRow]) -> str | None:
    for step in steps:
        if step.status == StepStatus.FAILED.value and step.error_code:
            try:
                return step_error_message(StepErrorCode(step.error_code))
            except ValueError:
                return step_error_message(StepErrorCode.INTERNAL)
    return None


def _budget_detail(steps: list[StepRow]) -> str | None:
    """한도로 멈춘 단계의 덧붙임(실행기가 만든 고정 모양 글). 없으면 None."""
    for step in steps:
        if step.status == StepStatus.FAILED.value and step.error_code == StepErrorCode.BUDGET_EXCEEDED.value:
            return (step.error_detail or step_error_message(StepErrorCode.BUDGET_EXCEEDED))[:200]
    return None


def _pr_number(steps: list[StepRow]) -> int | None:
    """단계 출력의 `pr` 포트 번호(노드가 만든 값, 모델 글이 아니다)."""
    for step in reversed(steps):
        pr = _loads(step.outputs_json).get("pr")
        if isinstance(pr, dict):
            number = safe_number(pr.get("number"))
            if number is not None:
                return number
    return None

"""라벨 트리거 폴러(설계 P1 7.1): 켜진 흐름마다 주기적으로 라벨 붙은 이슈와 라벨 이벤트를 읽어 실행을 시작한다.

- 흐름의 `trigger.issue_label` 속성(레포·라벨·확인 주기)을 따른다. 흐름을 켠 시각 이후의 `labeled` 이벤트만 본다.
- 이슈마다 그 라벨의 가장 최근 이벤트 하나만 본다. 처리한 이벤트는 `trigger_events`에 고유로 남겨 두 번 실행하지 않는다.
- 라벨을 단 사람의 레포 권한이 `write` 이상일 때만 실행한다(`collaborators/<login>/permission`). 아니면 `denied`로 남긴다.
- 실행이 끝나도 라벨은 건드리지 않는다. 다시 돌리려면 라벨을 뗐다 다시 단다(새 이벤트).
- 한도에 걸리면 그 흐름은 GitHub가 알려 준 시각까지 미루고 상태에 표시한다. 그 밖의 읽기 실패는 다음 주기에 다시.
- 한 번에 이슈 50개, 이슈마다 이벤트 첫 100개까지 본다.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Engine

from autoco_agent.config import Settings
from autoco_agent.db import flows as flows_repo
from autoco_agent.db import triggers as repo
from autoco_agent.db.budget import Breach, BudgetExceeded
from autoco_agent.db.models import FlowRow
from autoco_agent.nodes.trigger_label import Params as LabelParams
from autoco_agent.runtime.github_api import (
    LOGIN,
    GitHubApi,
    GitHubApiError,
    can_write,
    repo_path,
    with_query,
)

log = logging.getLogger(__name__)

TRIGGER_TYPE = "trigger.issue_label"
ISSUES_PER_POLL = 50
TICK_SECONDS = 30.0

# 흐름, 실행 입력, 트리거 정보 → 새 실행 id(실패하면 예외)
StartRun = Callable[[FlowRow, dict[str, Any], dict[str, Any]], str]
BudgetSkipped = Callable[[FlowRow, str, int, Breach], None]


@dataclass(frozen=True)
class LabelEvent:
    event_id: int
    actor: str
    created_at: datetime


def label_params(row: FlowRow) -> LabelParams | None:
    """켜진 흐름의 라벨 트리거 속성(레포가 비었거나 틀리면 None)."""
    graph = flows_repo.graph_of(row)
    node = next((n for n in graph.nodes if n.type == TRIGGER_TYPE), None)
    if node is None:
        return None
    try:
        params = LabelParams.model_validate(node.params)
    except ValidationError:
        return None
    return params if params.repo else None


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _aware(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def latest_label_event(events: Any, label: str, since: datetime) -> LabelEvent | None:
    """이벤트 목록에서 `since` 이후 그 라벨의 가장 최근 `labeled` 이벤트."""
    found: list[LabelEvent] = []
    for item in events if isinstance(events, list) else []:
        if not isinstance(item, dict) or item.get("event") != "labeled":
            continue
        name = item.get("label", {}).get("name") if isinstance(item.get("label"), dict) else None
        actor = item.get("actor", {}).get("login") if isinstance(item.get("actor"), dict) else None
        created = _time(item.get("created_at"))
        event_id = item.get("id")
        if name != label or not isinstance(actor, str) or created is None or not isinstance(event_id, int):
            continue
        if created >= since:
            found.append(LabelEvent(event_id, actor, created))
    return max(found, key=lambda e: (e.created_at, e.event_id), default=None)


class LabelPoller:
    def __init__(
        self,
        settings: Settings,
        db: Engine,
        start_run: StartRun,
        api: GitHubApi | None = None,
        tick_seconds: float = TICK_SECONDS,
    ) -> None:
        self.settings = settings
        self.db = db
        self.start_run = start_run
        self.api = api or GitHubApi(settings)
        self.tick_seconds = tick_seconds
        self.last_poll_at: datetime | None = None
        self.rate_limited_until: datetime | None = None
        self._next_due: dict[str, datetime] = {}
        self._task: asyncio.Task[None] | None = None
        # 하루·한 달 한도로 라벨 실행을 건너뛰면 부른다(알림기가 받는다)
        self.on_budget: BudgetSkipped | None = None

    # 상태 -------------------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        limited = self.rate_limited_until
        if limited is not None and limited <= datetime.now(UTC):
            limited = None
        return {
            "activeFlows": len(repo.active_flows(self.db)),
            "lastPollAt": _iso(self.last_poll_at),
            "rateLimitedUntil": _iso(limited),
        }

    # 주기 -------------------------------------------------------------------------------
    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="label-poller")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        while True:
            try:
                await self.poll_due()
            except Exception:
                log.exception("label poller failed")
            await asyncio.sleep(self.tick_seconds)

    async def poll_due(self, now: datetime | None = None) -> list[str]:
        """확인할 때가 된 켜진 흐름을 모두 읽는다. 시작한 실행 id 목록."""
        now = now or datetime.now(UTC)
        started: list[str] = []
        active = repo.active_flows(self.db)
        for stale in set(self._next_due) - {f.id for f in active}:
            self._next_due.pop(stale, None)
        for row in active:
            if self._next_due.get(row.id, now) > now:
                continue
            params = label_params(row)
            if params is None:
                continue
            self._next_due[row.id] = now + timedelta(minutes=params.pollMinutes)
            self.last_poll_at = now
            try:
                started += await self.poll_flow(row, params)
            except GitHubApiError as error:
                if error.kind == "rate_limited":
                    until = error.retry_at or now + timedelta(minutes=params.pollMinutes)
                    self.rate_limited_until = until
                    self._next_due[row.id] = max(self._next_due[row.id], until)
                    log.warning("label poller rate limited until %s", until.isoformat())
                else:
                    log.warning("label poller could not read GitHub (%s)", error.kind)
        return started

    # 흐름 하나 ---------------------------------------------------------------------------
    async def poll_flow(self, row: FlowRow, params: LabelParams) -> list[str]:
        since = _aware(row.activated_at)
        issues = await self.api.get(
            with_query(
                repo_path(params.repo, "issues"),
                labels=params.label,
                state="open",
                sort="updated",
                direction="desc",
                per_page=ISSUES_PER_POLL,
            )
        )
        started: list[str] = []
        for issue in issues if isinstance(issues, list) else []:
            if (
                not isinstance(issue, dict)
                or "pull_request" in issue
                or not isinstance(issue.get("number"), int)
            ):
                continue
            run_id = await self._handle_issue(row, params, issue["number"], since)
            if run_id is not None:
                started.append(run_id)
        return started

    async def _handle_issue(
        self, row: FlowRow, params: LabelParams, number: int, since: datetime
    ) -> str | None:
        events = await self.api.get(
            with_query(repo_path(params.repo, "issues", str(number), "events"), per_page=100)
        )
        event = latest_label_event(events, params.label, since)
        if event is None or repo.event_seen(self.db, row.id, params.repo, number, event.event_id):
            return None
        allowed = False
        if LOGIN.match(event.actor):
            try:
                permission = await self.api.get(
                    repo_path(params.repo, "collaborators", event.actor, "permission")
                )
                allowed = can_write(permission)
            except GitHubApiError as error:
                if error.kind != "not_found":
                    raise
        outcome = "pending" if allowed else "denied"
        recorded = repo.record_event(
            self.db, row.id, params.repo, number, event.event_id, event.actor, outcome
        )
        if recorded is None or not allowed:
            if recorded is not None:
                log.info("label event on #%d ignored: actor lacks write permission", number)
            return None
        trigger = {"kind": "label", "label": params.label, "actor": event.actor, "eventId": event.event_id}
        try:
            run_id = self.start_run(row, {"repo": params.repo, "issue": number}, trigger)
        except BudgetExceeded as exceeded:
            # 한도를 올려도 다시 돌지 않는다(처리한 이벤트): 라벨을 다시 붙이면 새 이벤트로 돈다
            log.info("label event on #%d skipped: budget limit reached", number)
            repo.finish_event(self.db, recorded, "budget", None)
            if self.on_budget is not None:
                self.on_budget(row, params.repo, number, exceeded.breach)
            return None
        except Exception:
            log.exception("label trigger could not start a run")
            repo.finish_event(self.db, recorded, "failed", None)
            return None
        repo.finish_event(self.db, recorded, "started", run_id)
        return run_id


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if value else None

"""실행 합계·사용량 모으기(P2 설계 2장). 단계 `usage_json`을 읽을 때 모은다(새로 쌓지 않는다).

- 모델 단계: `usage_json`이 있는 단계. 비용(`costUsd`)은 추정값이고 Codex 단계는 비우므로 `costComplete`로 알린다.
- 실행 걸린 시간은 시작~끝(안 끝났으면 지금까지), 사람 기다린 시간은 사람 대기 단계의 시작~결정의 합.
"""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Engine, func, select
from sqlmodel import Session, col

from autoco_agent.core.run_state import StepStatus
from autoco_agent.db.models import FlowRow, MetaRow, RunRow, StepRow

TOKEN_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
MAX_PERIOD_DAYS = 366
DEFAULT_PERIOD_DAYS = 30


def aware(value: datetime) -> datetime:
    """UTC 시각으로(시간대 없는 값은 DB처럼 UTC로 본다)."""
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _ms(start: datetime, end: datetime) -> int:
    return max(0, int((aware(end) - aware(start)).total_seconds() * 1000))


def _number(value: Any) -> int:
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0


@dataclass(frozen=True)
class StepUsageRow:
    """합계에 필요한 단계 칸만(출력 JSON 같은 큰 칸은 읽지 않는다)."""

    run_id: str
    usage_json: str | None
    wait_message: str | None
    status: str
    started_at: datetime | None
    finished_at: datetime | None


def step_usage_rows(db: Engine, run_ids: list[str]) -> dict[str, list[StepUsageRow]]:
    grouped: dict[str, list[StepUsageRow]] = {run_id: [] for run_id in run_ids}
    if not run_ids:
        return grouped
    statement = select(
        col(StepRow.run_id),
        col(StepRow.usage_json),
        col(StepRow.wait_message),
        col(StepRow.status),
        col(StepRow.started_at),
        col(StepRow.finished_at),
    ).where(col(StepRow.run_id).in_(run_ids))
    with Session(db) as session:
        for row in session.execute(statement):
            grouped[row[0]].append(StepUsageRow(*row))
    return grouped


def usage_total(usages: Iterable[str | None]) -> dict[str, Any] | None:
    """단계 usage JSON들의 합. 모델 단계가 없으면 None."""
    total: dict[str, Any] = dict.fromkeys(TOKEN_KEYS, 0)
    cost: float | None = None
    steps = 0
    partial = 0
    complete = True
    for raw in usages:
        if raw is None:
            continue
        try:
            usage = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(usage, dict):
            continue
        steps += 1
        if usage.get("partial") is True:
            partial += 1
        for key in TOKEN_KEYS:
            total[key] += _number(usage.get(key))
        value = usage.get("costUsd")
        if isinstance(value, int | float) and not isinstance(value, bool):
            cost = (cost or 0.0) + float(value)
        else:
            complete = False
    if steps == 0:
        return None
    return {
        **total,
        "costUsd": _round_cost(cost),
        "costComplete": complete,
        "modelSteps": steps,
        "partialSteps": partial,
    }


def _round_cost(value: float | None) -> float | None:
    return None if value is None else round(value, 6)


def run_totals(run: RunRow, steps: Iterable[StepUsageRow | StepRow], now: datetime) -> dict[str, Any]:
    """RunSummary에 더하는 칸(P2 API 1.1): `usage`·`durationMs`·`waitingMs`."""
    items = list(steps)
    if run.started_at is None:
        duration = waiting = None
    else:
        duration = _ms(run.started_at, run.finished_at or now)
        waiting = 0
        for step in items:
            if step.wait_message is None or step.started_at is None:
                continue
            end = step.finished_at
            if end is None:
                end = now if step.status == StepStatus.WAITING_HUMAN.value else step.started_at
            waiting += _ms(step.started_at, end)
    return {
        "usage": usage_total(step.usage_json for step in items),
        "durationMs": duration,
        "waitingMs": waiting,
    }


# ── 사용량 화면(GET /api/usage) ──────────────────────────────────────────────────
# 날짜 묶기는 화면이 보낸 시간대(IANA)로, 단계 사용량은 단계 시작 시각 기준(설계 P5 3.3). 실행 수는 실행 만든 시각 기준.

METER_SINCE_KEY = "usage.meterSince"


@dataclass(frozen=True)
class Period:
    start: datetime
    end: datetime
    zone: tzinfo
    zone_name: str


class InvalidPeriod(ValueError):
    pass


def local_zone() -> tuple[tzinfo, str]:
    """서버의 지역 시간대. `TZ` → `/etc/localtime` 링크의 이름 → 지금의 고정 차이 순서로."""
    candidates = [os.environ.get("TZ", "").lstrip(":")]
    with contextlib.suppress(OSError):
        target = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in target:
            candidates.append(target.split("zoneinfo/", 1)[1])
    for name in candidates:
        found = zone_of(name)
        if found is not None:
            return found, name
    fixed = datetime.now().astimezone().tzinfo or UTC
    return fixed, str(fixed)


def zone_of(name: str | None) -> ZoneInfo | None:
    if not name or len(name) > 64 or name.startswith("/") or ".." in name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def resolve_zone(name: str | None) -> tuple[tzinfo, str]:
    """화면이 보낸 시간대. 없거나 모르는 이름이면 서버의 지역 시간대."""
    found = zone_of(name)
    return (found, name or "") if found is not None else local_zone()


def check_period(start: datetime | None, end: datetime | None) -> None:
    if start is not None and end is not None:
        if aware(start) > aware(end):
            raise InvalidPeriod("from > to")
        if aware(end) - aware(start) > timedelta(days=MAX_PERIOD_DAYS):
            raise InvalidPeriod("too long")


def _midnight(day: date, zone: tzinfo) -> datetime:
    return datetime.combine(day, time.min, zone).astimezone(UTC)


def usage_period(
    start: datetime | None, end: datetime | None, now: datetime, timezone_name: str | None = None
) -> Period:
    """기본은 그 시간대의 오늘까지 30일: 29일 전 0시 ~ 오늘 끝(다음 날 0시 1초 전)."""
    check_period(start, end)
    zone, name = resolve_zone(timezone_name)
    today = aware(now).astimezone(zone).date()
    stop = (
        aware(end) if end is not None else _midnight(today + timedelta(days=1), zone) - timedelta(seconds=1)
    )
    if start is not None:
        begin = aware(start)
    else:
        first = stop.astimezone(zone).date() - timedelta(days=DEFAULT_PERIOD_DAYS - 1)
        begin = _midnight(first, zone)
    check_period(begin, stop)
    return Period(begin, stop, zone, name)


@dataclass
class _Sums:
    steps: int = 0
    partial: int = 0
    missing_cost: int = 0
    cost: float | None = None
    tokens: dict[str, int] | None = None

    def add(self, usage: dict[str, Any]) -> None:
        self.steps += 1
        self.tokens = self.tokens or dict.fromkeys(TOKEN_KEYS, 0)
        for key in TOKEN_KEYS:
            self.tokens[key] += _number(usage.get(key))
        value = usage.get("costUsd")
        if isinstance(value, int | float) and not isinstance(value, bool):
            self.cost = (self.cost or 0.0) + float(value)
        else:
            self.missing_cost += 1
        if usage.get("partial") is True:
            self.partial += 1

    def public(self) -> dict[str, Any]:
        return {
            **(self.tokens or dict.fromkeys(TOKEN_KEYS, 0)),
            "costUsd": _round_cost(self.cost),
            "costComplete": self.missing_cost == 0,
            "partialSteps": self.partial,
        }


def _step_time() -> Any:
    """단계 사용량을 놓을 시각: 시작 → 끝 → 실행 만든 시각(재시작으로 시작 시각이 지워진 단계)."""
    return func.coalesce(col(StepRow.started_at), col(StepRow.finished_at), col(RunRow.created_at))


def meter_since(db: Engine) -> datetime | None:
    with Session(db) as session:
        row = session.get(MetaRow, METER_SINCE_KEY)
    if row is None:
        return None
    with contextlib.suppress(ValueError):
        return aware(datetime.fromisoformat(row.value))
    return None


def mark_meter_since(db: Engine, now: datetime) -> None:
    """사용량 미터(P5)를 처음 켠 시각을 한 번 적는다. 그 전 실행은 실패한 단계의 사용량이 빠져 있다."""
    with Session(db) as session:
        if session.get(MetaRow, METER_SINCE_KEY) is None:
            session.add(MetaRow(key=METER_SINCE_KEY, value=_iso(now)))
            session.commit()


def usage_report(db: Engine, period: Period, flow_id: str | None) -> dict[str, Any]:
    zone = period.zone
    begin, end = aware(period.start), aware(period.end)
    run_where = [col(RunRow.created_at) >= begin, col(RunRow.created_at) <= end]
    when = _step_time()
    step_where = [col(StepRow.usage_json).is_not(None), when >= begin, when <= end]
    if flow_id:
        run_where.append(col(RunRow.flow_id) == flow_id)
        step_where.append(col(RunRow.flow_id) == flow_id)
    since = meter_since(db)
    with Session(db) as session:
        runs = session.execute(
            select(col(RunRow.flow_id), col(RunRow.flow_name), col(RunRow.created_at)).where(*run_where)
        ).all()
        steps = session.execute(
            select(
                col(RunRow.flow_id),
                col(RunRow.flow_name),
                col(StepRow.node_type),
                col(StepRow.usage_json),
                when,
            )
            .join(RunRow, col(StepRow.run_id) == col(RunRow.id))
            .where(*step_where)
        ).all()
        flow_ids = {row[0] for row in runs} | {row[0] for row in steps}
        names = dict(
            session.execute(
                select(col(FlowRow.id), col(FlowRow.name)).where(col(FlowRow.id).in_(list(flow_ids)))
            ).all()
        )

    def local_day(value: datetime) -> date:
        return aware(value).astimezone(zone).date()

    runs_by_day: dict[date, int] = {}
    runs_by_flow: dict[str, int] = {}
    flow_names: dict[str, str] = {}
    legacy_runs = 0
    for flow, name, created in runs:
        runs_by_day[local_day(created)] = runs_by_day.get(local_day(created), 0) + 1
        runs_by_flow[flow] = runs_by_flow.get(flow, 0) + 1
        flow_names.setdefault(flow, name)
        if since is not None and aware(created) < since:
            legacy_runs += 1

    total = _Sums()
    by_day: dict[date, _Sums] = {}
    by_flow: dict[str, _Sums] = {}
    by_type: dict[str, _Sums] = {}
    by_runner: dict[tuple[Any, Any], _Sums] = {}
    for flow, name, node_type, raw, at in steps:
        try:
            usage = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(usage, dict):
            continue
        flow_names.setdefault(flow, name)
        stamp = at if isinstance(at, datetime) else datetime.fromisoformat(str(at))
        runner, model = usage.get("runner"), usage.get("model")
        for bucket in (
            total,
            by_day.setdefault(local_day(stamp), _Sums()),
            by_flow.setdefault(flow, _Sums()),
            by_type.setdefault(node_type, _Sums()),
            by_runner.setdefault(
                (runner if isinstance(runner, str) else None, model if isinstance(model, str) else None),
                _Sums(),
            ),
        ):
            bucket.add(usage)

    buckets = [
        {
            "date": day.isoformat(),
            "start": _iso(_midnight(day, zone)),
            "runs": runs_by_day.get(day, 0),
            **by_day.get(day, _Sums()).public(),
        }
        for day in _days(begin.astimezone(zone).date(), end.astimezone(zone).date())
    ]
    flows = [
        {
            "flowId": flow,
            "flowName": names.get(flow) or flow_names.get(flow) or "",
            "runs": runs_by_flow.get(flow, 0),
            **by_flow.get(flow, _Sums()).public(),
        }
        for flow in flow_ids
    ]
    flows.sort(key=lambda item: (-(item["costUsd"] or 0), -item["runs"], item["flowName"]))
    types = [{"nodeType": k, "steps": v.steps, **v.public()} for k, v in by_type.items()]
    types.sort(key=lambda item: (-(item["costUsd"] or 0), -item["steps"], item["nodeType"]))
    runners = [{"runner": k[0], "model": k[1], "steps": v.steps, **v.public()} for k, v in by_runner.items()]
    runners.sort(
        key=lambda item: (-(item["costUsd"] or 0), -item["steps"], item["runner"] or "~", item["model"] or "")
    )
    return {
        "from": _iso(begin),
        "to": _iso(end),
        "timezone": period.zone_name,
        "totals": {"runs": len(runs), "modelSteps": total.steps, **total.public()},
        "buckets": buckets,
        "byFlow": flows,
        "byNodeType": types,
        # 실행기·모델별(설계 P3 3.2). 실행기를 남기기 전(P3 이전)의 단계는 runner·model이 null
        "byRunner": runners,
        # 사용량 미터(P5) 전에 만든 실행 수: 실패한 단계의 사용량이 빠져 있고 Codex 입력에 캐시 읽기가 들어 있다
        "legacyRuns": legacy_runs,
        "meterSince": _iso(since) if since is not None else None,
    }


def _days(first: date, last: date) -> Iterable[date]:
    current = first
    while current <= last:
        yield current
        current += timedelta(days=1)


def _iso(value: datetime) -> str:
    return aware(value).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

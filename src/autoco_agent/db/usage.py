"""실행 합계·사용량 모으기(P2 설계 2장). 단계 `usage_json`을 읽을 때 모은다(새로 쌓지 않는다).

- 모델 단계: `usage_json`이 있는 단계. 비용(`costUsd`)은 추정값이고 Codex 단계는 비우므로 `costComplete`로 알린다.
- 실행 걸린 시간은 시작~끝(안 끝났으면 지금까지), 사람 기다린 시간은 사람 대기 단계의 시작~결정의 합.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, case, func, select
from sqlmodel import Session, col

from autoco_agent.core.run_state import StepStatus
from autoco_agent.db.models import FlowRow, RunRow, StepRow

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


@dataclass(frozen=True)
class Period:
    start: datetime
    end: datetime


class InvalidPeriod(ValueError):
    pass


def check_period(start: datetime | None, end: datetime | None) -> None:
    if start is not None and end is not None:
        if aware(start) > aware(end):
            raise InvalidPeriod("from > to")
        if aware(end) - aware(start) > timedelta(days=MAX_PERIOD_DAYS):
            raise InvalidPeriod("too long")


def usage_period(start: datetime | None, end: datetime | None, now: datetime) -> Period:
    """기본은 오늘(UTC)까지 30일: 29일 전 0시 ~ 오늘 23:59:59."""
    check_period(start, end)
    stop = (
        aware(end)
        if end is not None
        else datetime.combine(now.date(), datetime.max.time(), UTC).replace(microsecond=0)
    )
    begin = (
        aware(start)
        if start is not None
        else datetime.combine(stop.date() - timedelta(days=DEFAULT_PERIOD_DAYS - 1), datetime.min.time(), UTC)
    )
    check_period(begin, stop)
    return Period(begin, stop)


def _json(key: str) -> Any:
    return func.json_extract(col(StepRow.usage_json), f"$.{key}")


def _step_sums() -> list[Any]:
    model = col(StepRow.usage_json).is_not(None)
    return [
        func.count(col(StepRow.usage_json)),
        *(func.coalesce(func.sum(_json(key)), 0) for key in TOKEN_KEYS),
        func.sum(_json("costUsd")),
        func.coalesce(func.sum(case((model & _json("costUsd").is_(None), 1), else_=0)), 0),
    ]


def _sums_json(row: Any) -> dict[str, Any]:
    steps, *tokens = row[:5]
    cost, missing = row[5], row[6]
    return {
        "steps": int(steps or 0),
        **{key: int(value or 0) for key, value in zip(TOKEN_KEYS, tokens, strict=True)},
        "costUsd": _round_cost(float(cost)) if cost is not None else None,
        "costComplete": int(missing or 0) == 0,
    }


def _in_period(period: Period, flow_id: str | None) -> list[Any]:
    where = [
        col(RunRow.created_at) >= aware(period.start),
        col(RunRow.created_at) <= aware(period.end),
    ]
    if flow_id:
        where.append(col(RunRow.flow_id) == flow_id)
    return where


def usage_report(db: Engine, period: Period, flow_id: str | None) -> dict[str, Any]:
    where = _in_period(period, flow_id)
    day = func.date(col(RunRow.created_at))
    joined = col(StepRow.run_id) == col(RunRow.id)
    with Session(db) as session:
        run_count = int(session.execute(select(func.count()).select_from(RunRow).where(*where)).scalar_one())
        totals = session.execute(select(*_step_sums()).join(RunRow, joined).where(*where)).one()
        runs_by_day = dict(session.execute(select(day, func.count()).where(*where).group_by(day)).all())
        steps_by_day = {
            row[0]: _sums_json(row[1:])
            for row in session.execute(
                select(day, *_step_sums()).join(RunRow, joined).where(*where).group_by(day)
            )
        }
        runs_by_flow = {
            row[0]: (int(row[1]), row[2])
            for row in session.execute(
                select(col(RunRow.flow_id), func.count(), func.max(col(RunRow.flow_name)))
                .where(*where)
                .group_by(col(RunRow.flow_id))
            )
        }
        steps_by_flow = {
            row[0]: _sums_json(row[1:])
            for row in session.execute(
                select(col(RunRow.flow_id), *_step_sums())
                .join(RunRow, joined)
                .where(*where)
                .group_by(col(RunRow.flow_id))
            )
        }
        names = dict(
            session.execute(
                select(col(FlowRow.id), col(FlowRow.name)).where(col(FlowRow.id).in_(list(runs_by_flow)))
            ).all()
        )
        runner, model = _json("runner"), _json("model")
        by_runner = [
            {"runner": row[0], "model": row[1], **_sums_json(row[2:])}
            for row in session.execute(
                select(runner, model, *_step_sums())
                .join(RunRow, joined)
                .where(*where, col(StepRow.usage_json).is_not(None))
                .group_by(runner, model)
            )
        ]
        by_type = [
            {"nodeType": row[0], **_sums_json(row[1:])}
            for row in session.execute(
                select(col(StepRow.node_type), *_step_sums())
                .join(RunRow, joined)
                .where(*where, col(StepRow.usage_json).is_not(None))
                .group_by(col(StepRow.node_type))
            )
        ]
    total = _sums_json(totals)
    empty = _sums_json((0, 0, 0, 0, 0, None, 0))
    buckets = []
    for current in _days(period.start.date(), period.end.date()):
        key = current.isoformat()
        sums = steps_by_day.get(key, empty)
        buckets.append(
            {
                "start": f"{key}T00:00:00Z",
                "runs": int(runs_by_day.get(key, 0)),
                **_public(sums),
            }
        )
    by_flow = [
        {
            "flowId": flow,
            "flowName": names.get(flow) or name,
            "runs": runs,
            **_public(steps_by_flow.get(flow, empty)),
        }
        for flow, (runs, name) in runs_by_flow.items()
    ]
    by_flow.sort(key=lambda item: (-(item["costUsd"] or 0), -item["runs"], item["flowName"]))
    by_type.sort(key=lambda item: (-(item["costUsd"] or 0), -item["steps"], item["nodeType"]))
    by_runner.sort(
        key=lambda item: (-(item["costUsd"] or 0), -item["steps"], item["runner"] or "~", item["model"] or "")
    )
    return {
        "from": _iso(period.start),
        "to": _iso(period.end),
        "totals": {"runs": run_count, "modelSteps": total["steps"], **_public(total)},
        "buckets": buckets,
        "byFlow": by_flow,
        "byNodeType": by_type,
        # 실행기·모델별(설계 P3 3.2). 실행기를 남기기 전(P3 이전)의 단계는 runner·model이 null
        "byRunner": by_runner,
    }


def _public(sums: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in sums.items() if key != "steps"}


def _days(first: date, last: date) -> Iterable[date]:
    current = first
    while current <= last:
        yield current
        current += timedelta(days=1)


def _iso(value: datetime) -> str:
    return aware(value).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

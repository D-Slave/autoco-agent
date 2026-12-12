"""비용 한도(설계 P5 4장): 설정, 쓴 양 세기, 넘었는지 보기.

- 설정은 `settings`의 `usage.limits` 하나(실행 한 번·하루·한 달, 각각 비용·토큰). 비워 두면 한도 없음(기본).
- 쓴 양은 단계 `usage_json`을 DB에서 읽어 센다(메모리 계산 없이). 도는 단계가 몇 초마다 적는 `partial` 값도 들어간다.
- 한도로 세는 토큰은 입력 + 출력 + 캐시 쓰기(캐시 읽기는 뺀다). 비용은 비용을 아는 단계만 더한다(Codex·도중 단계는 모름).
- 하루·한 달은 한도에 저장한 시간대의 오늘 0시·이번 달 1일 0시부터, 단계 시작 시각 기준(사용량 화면과 같다).
- 한도는 "닿으면 더 시작하지 않는" 선이다. 동시에 도는 단계·끝에야 아는 Claude 비용 때문에 조금 넘을 수 있다.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import Any, Literal

from sqlalchemy import Engine, select
from sqlmodel import Session, col

from autoco_agent.db.models import RunRow, StepRow
from autoco_agent.db.skills import VersionConflict, get_setting, put_setting
from autoco_agent.db.usage import aware, local_zone, midnight, step_time, zone_of

LIMITS_KEY = "usage.limits"
WARNED_KEY = "usage.warned"
DEFAULT_WARN_AT = 0.8
LIMIT_TOKEN_KEYS = ("inputTokens", "outputTokens", "cacheCreationInputTokens")

Scope = Literal["run", "day", "month"]
Measure = Literal["costUsd", "tokens"]
SCOPES: tuple[Scope, ...] = ("run", "day", "month")
MEASURES: tuple[Measure, ...] = ("costUsd", "tokens")
SCOPE_NAMES: dict[Scope, str] = {"run": "실행 한 번", "day": "하루", "month": "한 달"}
MEASURE_NAMES: dict[Measure, str] = {"costUsd": "비용", "tokens": "토큰"}


@dataclass(frozen=True)
class Limit:
    cost_usd: float | None = None
    tokens: int | None = None

    @property
    def empty(self) -> bool:
        return self.cost_usd is None and self.tokens is None

    def value(self, measure: Measure) -> float | None:
        return self.cost_usd if measure == "costUsd" else self.tokens

    def public(self) -> dict[str, Any]:
        return {"costUsd": self.cost_usd, "tokens": self.tokens}


@dataclass(frozen=True)
class Limits:
    timezone: str = ""
    run: Limit = Limit()
    day: Limit = Limit()
    month: Limit = Limit()
    warn_at: float = DEFAULT_WARN_AT

    def of(self, scope: Scope) -> Limit:
        return {"run": self.run, "day": self.day, "month": self.month}[scope]

    @property
    def empty(self) -> bool:
        return all(self.of(scope).empty for scope in SCOPES)

    def zone(self) -> tzinfo:
        return zone_of(self.timezone) or local_zone()[0]

    def public(self) -> dict[str, Any]:
        return {
            "timezone": self.timezone or None,
            "run": self.run.public(),
            "day": self.day.public(),
            "month": self.month.public(),
            "warnAt": self.warn_at,
        }


@dataclass(frozen=True)
class Used:
    cost_usd: float = 0.0
    tokens: int = 0
    # 비용을 모르는 모델 단계 수(Codex·도중까지 센 단계). 비용 한도는 이 단계를 세지 못한다
    unknown_cost_steps: int = 0

    def value(self, measure: Measure) -> float:
        return self.cost_usd if measure == "costUsd" else self.tokens

    def public(self) -> dict[str, Any]:
        return {
            "costUsd": round(self.cost_usd, 6),
            "tokens": self.tokens,
            "unknownCostSteps": self.unknown_cost_steps,
        }


@dataclass(frozen=True)
class Breach:
    """닿은 한도 하나: 어느 범위·무엇·한도·쓴 양."""

    scope: Scope
    measure: Measure
    limit: float
    used: float

    def text(self) -> str:
        """화면·알림에 보이는 고정 모양의 글(사용자·모델 글이 들어가지 않는다)."""
        return f"{SCOPE_NAMES[self.scope]} {MEASURE_NAMES[self.measure]} 한도 {_amount(self.measure, self.limit)} 중 {_amount(self.measure, self.used)}"

    def public(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "measure": self.measure,
            "limit": self.limit,
            "used": _rounded(self.used),
        }


@dataclass(frozen=True)
class Window:
    scope: Scope
    key: str  # 80% 알림을 한 번만 보내는 열쇠(`day:2026-12-13`, `month:2026-12`)
    start: datetime
    end: datetime


class BudgetExceeded(Exception):
    """실행을 시작하기 전에 하루·한 달 한도에 이미 닿았다(라벨 트리거가 받는다)."""

    def __init__(self, breach: Breach) -> None:
        super().__init__(breach.text())
        self.breach = breach


# 설정 ---------------------------------------------------------------------------------------
def _limit_of(raw: Any) -> Limit:
    if not isinstance(raw, dict):
        return Limit()
    cost = _positive(raw.get("costUsd"))
    tokens = _positive(raw.get("tokens"))
    return Limit(cost_usd=cost, tokens=int(tokens) if tokens is not None else None)


def _positive(value: Any) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        return float(value)
    return None


def load_limits(db: Engine) -> tuple[Limits, int]:
    """(한도, 버전). 저장한 적 없으면 빈 한도·버전 0. 모르는 칸·잘못된 값은 없는 것으로 본다."""
    raw, version = get_setting(db, LIMITS_KEY)
    stored = raw if isinstance(raw, dict) else {}
    warn_at = _positive(stored.get("warnAt"))
    timezone = stored.get("timezone")
    return (
        Limits(
            timezone=timezone if isinstance(timezone, str) and zone_of(timezone) else "",
            run=_limit_of(stored.get("run")),
            day=_limit_of(stored.get("day")),
            month=_limit_of(stored.get("month")),
            warn_at=warn_at if warn_at is not None and warn_at <= 1 else DEFAULT_WARN_AT,
        ),
        version,
    )


def save_limits(db: Engine, limits: Limits, version: int) -> int:
    """버전이 맞을 때만 저장(VersionConflict). 80% 알림 기록을 지워 바뀐 한도로 다시 알린다."""
    stored = {
        "timezone": limits.timezone,
        "run": limits.run.public(),
        "day": limits.day.public(),
        "month": limits.month.public(),
        "warnAt": limits.warn_at,
    }
    new_version = put_setting(db, LIMITS_KEY, stored, version)
    _put_any(db, WARNED_KEY, {})
    return new_version


def _put_any(db: Engine, key: str, value: Any) -> None:
    for _ in range(5):
        _, version = get_setting(db, key)
        try:
            put_setting(db, key, value, version)
            return
        except VersionConflict:
            continue


# 쓴 양 ---------------------------------------------------------------------------------------
def limit_tokens(usage: dict[str, Any]) -> int:
    return sum(_int(usage.get(key)) for key in LIMIT_TOKEN_KEYS)


def _int(value: Any) -> int:
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0


def _sum(raws: Iterable[str | None]) -> Used:
    cost = 0.0
    tokens = 0
    unknown = 0
    for raw in raws:
        if not raw:
            continue
        try:
            usage = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(usage, dict):
            continue
        tokens += limit_tokens(usage)
        value = usage.get("costUsd")
        if isinstance(value, int | float) and not isinstance(value, bool):
            cost += float(value)
        else:
            unknown += 1
    return Used(cost_usd=cost, tokens=tokens, unknown_cost_steps=unknown)


def used_by_run(db: Engine, run_id: str) -> Used:
    """실행 한 번: 그 실행 모든 단계(되돌림 회차·도는 단계 포함)."""
    statement = select(col(StepRow.usage_json)).where(
        col(StepRow.run_id) == run_id, col(StepRow.usage_json).is_not(None)
    )
    with Session(db) as session:
        return _sum(row[0] for row in session.execute(statement))


def used_between(db: Engine, start: datetime, end: datetime) -> Used:
    """[start, end)에 시작한 단계들(모든 실행, 도는 단계 포함)."""
    when = step_time()
    statement = (
        select(col(StepRow.usage_json))
        .join(RunRow, col(StepRow.run_id) == col(RunRow.id))
        .where(col(StepRow.usage_json).is_not(None), when >= aware(start), when < aware(end))
    )
    with Session(db) as session:
        return _sum(row[0] for row in session.execute(statement))


def windows(limits: Limits, now: datetime) -> dict[Scope, Window]:
    """한도 시간대의 오늘·이번 달."""
    zone = limits.zone()
    today = aware(now).astimezone(zone).date()
    first = today.replace(day=1)
    next_month = (first + timedelta(days=32)).replace(day=1)
    return {
        "day": Window("day", f"day:{today.isoformat()}", midnight(today, zone), midnight(_next(today), zone)),
        "month": Window(
            "month", f"month:{first.strftime('%Y-%m')}", midnight(first, zone), midnight(next_month, zone)
        ),
    }


def _next(day: date) -> date:
    return day + timedelta(days=1)


def used_now(db: Engine, limits: Limits, now: datetime) -> dict[Scope, Used]:
    return {scope: used_between(db, w.start, w.end) for scope, w in windows(limits, now).items()}


# 넘었는지 ------------------------------------------------------------------------------------
def _breach(scope: Scope, limit: Limit, used: Used, factor: float = 1.0) -> Breach | None:
    for measure in MEASURES:
        bound = limit.value(measure)
        if bound is not None and used.value(measure) >= bound * factor:
            return Breach(scope, measure, bound, used.value(measure))
    return None


def check(
    db: Engine,
    now: datetime,
    *,
    run_id: str | None = None,
    scopes: Iterable[Scope] = SCOPES,
    limits: Limits | None = None,
) -> Breach | None:
    """닿은 첫 한도(실행 → 하루 → 한 달, 비용 → 토큰). 한도가 없으면 DB 합계를 읽지 않는다."""
    limits = limits if limits is not None else load_limits(db)[0]
    found = windows(limits, now)
    for scope in scopes:
        limit = limits.of(scope)
        if limit.empty:
            continue
        if scope == "run":
            if run_id is None:
                continue
            used = used_by_run(db, run_id)
        else:
            window = found[scope]
            used = used_between(db, window.start, window.end)
        breach = _breach(scope, limit, used)
        if breach is not None:
            return breach
    return None


def check_start(db: Engine, now: datetime) -> Breach | None:
    """실행을 만들기 전: 하루·한 달 한도."""
    return check(db, now, scopes=("day", "month"))


def check_run_tokens(db: Engine, run_id: str, limits: Limits) -> Breach | None:
    """도는 단계: 실행 한 번 토큰 한도만(설계 P5 4.3, 결정 4)."""
    bound = limits.run.tokens
    if bound is None:
        return None
    return _breach("run", Limit(tokens=bound), used_by_run(db, run_id))


def new_warnings(db: Engine, now: datetime, limits: Limits | None = None) -> list[Breach]:
    """하루·한 달 한도의 `warnAt`에 처음 닿은 것(그 날·그 달에 한 번). 돌려준 것은 알린 것으로 적는다."""
    limits = limits if limits is not None else load_limits(db)[0]
    if limits.day.empty and limits.month.empty:
        return []
    raw, _ = get_setting(db, WARNED_KEY)
    warned = dict(raw) if isinstance(raw, dict) else {}
    found: list[Breach] = []
    for scope, window in windows(limits, now).items():
        limit = limits.of(scope)
        if limit.empty or warned.get(scope) == window.key:
            continue
        breach = _breach(scope, limit, used_between(db, window.start, window.end), limits.warn_at)
        if breach is not None:
            warned[scope] = window.key
            found.append(breach)
    if found:
        _put_any(db, WARNED_KEY, warned)
    return found


def _amount(measure: Measure, value: float) -> str:
    return f"${value:,.2f}" if measure == "costUsd" else f"{int(value):,}"


def _rounded(value: float) -> float:
    return round(value, 6) if isinstance(value, float) else value

"""비용 한도(설계 P5 4장): 설정 API, 쓴 양 세기, 모델 단계 시작 전·도는 중·실행 시작 검사, 라벨 실행 건너뜀, 알림."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session

from autoco_agent.api import routes_runs
from autoco_agent.api.app import create_app
from autoco_agent.api.deps import Services
from autoco_agent.config import Settings
from autoco_agent.db import budget
from autoco_agent.db import triggers as triggers_repo
from autoco_agent.db.engine import create_db_engine, migrate
from autoco_agent.db.flows import new_id
from autoco_agent.db.models import RunEventRow, RunRow, StepRow, utcnow
from autoco_agent.runtime.notify.message import Message, Notice
from autoco_agent.runtime.notify.notifier import Channel, Notifier
from tests.conftest import BASE_URL, login
from tests.fakes.world import World, make_world
from tests.test_example_flow import start_example, step, wait_status
from tests.test_p1_label_trigger import REPO, create, label_flow, labeled, poll, serve

NOW = datetime(2026, 12, 13, 3, 0, tzinfo=UTC)  # 서울 12-13 12:00


# 도우미 ----------------------------------------------------------------------------------------
def spend(
    db: Engine,
    *,
    at: datetime | None = None,
    run_id: str | None = None,
    cost: float | None = 0.0,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read: int = 0,
    cache_write: int = 0,
    partial: bool = False,
) -> str:
    """모델 단계 하나를 쓴 것으로 적는다(실행이 없으면 새로 만든다)."""
    when = at or utcnow()
    with Session(db, expire_on_commit=False) as session:
        if run_id is None:
            run = RunRow(
                id=new_id(),
                flow_id="f",
                flow_name="다른 흐름",
                flow_version=1,
                graph_json="{}",
                inputs_json="{}",
                status="SUCCEEDED",
                created_at=when,
            )
            session.add(run)
            run_id = run.id
        usage: dict[str, Any] = {
            "inputTokens": input_tokens,
            "outputTokens": output_tokens,
            "cacheReadInputTokens": cache_read,
            "cacheCreationInputTokens": cache_write,
            "costUsd": cost,
        }
        if partial:
            usage["partial"] = True
        session.add(
            StepRow(
                id=new_id(),
                run_id=run_id,
                node_id=new_id(),
                node_type="ai.design",
                type_version=1,
                position=0,
                status="SUCCEEDED",
                usage_json=json.dumps(usage),
                started_at=when,
                finished_at=when,
            )
        )
        session.commit()
    return run_id


def save(db: Engine, **scopes: Any) -> None:
    _, version = budget.load_limits(db)
    current = budget.Limits(
        timezone=scopes.pop("timezone", "Asia/Seoul"),
        warn_at=scopes.pop("warn_at", budget.DEFAULT_WARN_AT),
        **{
            scope: budget.Limit(cost_usd=value.get("costUsd"), tokens=value.get("tokens"))
            for scope, value in scopes.items()
        },
    )
    budget.save_limits(db, current, version)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Engine]:
    engine = create_db_engine(tmp_path / "data.db")
    migrate(engine)
    yield engine
    engine.dispose()


# 세기·검사 ---------------------------------------------------------------------------------------
def test_no_limits_means_no_check(db: Engine) -> None:
    spend(db, at=NOW, cost=100.0, input_tokens=10**9)
    limits, version = budget.load_limits(db)
    assert (limits.empty, version) == (True, 0)
    assert budget.check(db, NOW, run_id="x") is None
    assert budget.new_warnings(db, NOW) == []


def test_tokens_leave_out_cache_reads_and_cost_counts_known_steps(db: Engine) -> None:
    run_id = spend(db, at=NOW, cost=0.5, input_tokens=10, output_tokens=20, cache_read=5000, cache_write=30)
    spend(db, at=NOW, run_id=run_id, cost=None, input_tokens=1, partial=True)  # Codex·도중 단계: 비용 모름
    used = budget.used_by_run(db, run_id)
    assert (used.tokens, used.cost_usd, used.unknown_cost_steps) == (61, 0.5, 1)


def test_day_and_month_follow_the_limit_timezone(db: Engine) -> None:
    spend(db, at=datetime(2026, 12, 12, 16, 0, tzinfo=UTC), input_tokens=100)  # 서울 12-13 01:00
    spend(db, at=datetime(2026, 12, 12, 14, 0, tzinfo=UTC), input_tokens=10)  # 서울 12-12 23:00
    spend(db, at=datetime(2026, 11, 30, 14, 59, tzinfo=UTC), input_tokens=1)  # 서울 11-30 23:59
    save(db, day={"tokens": 1000}, month={"tokens": 1000})
    limits, _ = budget.load_limits(db)
    used = budget.used_now(db, limits, NOW)
    assert (used["day"].tokens, used["month"].tokens) == (100, 110)
    windows = budget.windows(limits, NOW)
    assert windows["day"].key == "day:2026-12-13" and windows["month"].key == "month:2026-12"
    assert windows["month"].start == datetime(2026, 11, 30, 15, 0, tzinfo=UTC)

    save(db, timezone="UTC", day={"tokens": 1000})
    limits, _ = budget.load_limits(db)
    assert budget.used_now(db, limits, NOW)["day"].tokens == 0  # UTC 12-13에는 아직 없다


def test_check_reports_the_first_limit_reached(db: Engine) -> None:
    run_id = spend(db, at=NOW, cost=1.2, input_tokens=400)
    save(db, run={"costUsd": 1.0}, day={"tokens": 300})
    found = budget.check(db, NOW, run_id=run_id)
    assert found is not None
    assert (found.scope, found.measure, found.text()) == (
        "run",
        "costUsd",
        "실행 한 번 비용 한도 $1.00 중 $1.20",
    )
    found = budget.check(db, NOW, run_id=new_id())  # 다른 실행: 하루 토큰 한도
    assert found is not None and found.text() == "하루 토큰 한도 300 중 400"
    assert budget.check_start(db, NOW) == found
    assert budget.check_run_tokens(db, run_id, budget.load_limits(db)[0]) is None  # 실행 토큰 한도 없음


def test_warning_once_per_day_and_reset_by_saving(db: Engine) -> None:
    save(db, day={"costUsd": 1.0}, month={"costUsd": 100.0})
    spend(db, at=NOW, cost=0.7)
    assert budget.new_warnings(db, NOW) == []
    spend(db, at=NOW, cost=0.15)
    [warning] = budget.new_warnings(db, NOW)
    assert warning.text() == "하루 비용 한도 $1.00 중 $0.85"
    spend(db, at=NOW, cost=0.5)
    assert budget.new_warnings(db, NOW) == []  # 그날은 한 번
    assert len(budget.new_warnings(db, NOW + timedelta(days=1))) == 0  # 다음 날은 아직 안 씀
    save(db, day={"costUsd": 1.0}, month={"costUsd": 100.0})  # 한도를 다시 저장하면 다시 알린다
    assert [w.scope for w in budget.new_warnings(db, NOW)] == ["day"]


def test_unknown_stored_values_are_ignored(db: Engine) -> None:
    from autoco_agent.db.skills import put_setting

    put_setting(
        db,
        budget.LIMITS_KEY,
        {
            "timezone": "Mars/Base",
            "run": {"costUsd": -1, "tokens": "many"},
            "day": {"tokens": 5},
            "warnAt": 7,
        },
        0,
    )
    limits, _ = budget.load_limits(db)
    assert limits.timezone == "" and limits.run.empty and limits.day.tokens == 5
    assert limits.warn_at == budget.DEFAULT_WARN_AT


# API ---------------------------------------------------------------------------------------------
@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, replace(settings, seed_example_flow=True, usage_flush_seconds=0))


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def services(api: TestClient) -> Services:
    found: Services = api.app.state.services  # type: ignore[attr-defined]
    return found


def put_limits(api: TestClient, **body: Any) -> Any:
    version = api.get("/api/usage/limits").json()["version"]
    return api.put("/api/usage/limits", json={"version": version, "timezone": "Asia/Seoul", **body})


def test_limits_api(api: TestClient) -> None:
    body = api.get("/api/usage/limits").json()
    assert body["version"] == 0 and body["exceeded"] is None
    assert body["limits"]["day"] == {"costUsd": None, "tokens": None} and body["limits"]["warnAt"] == 0.8
    assert body["used"]["day"]["tokens"] == 0 and body["used"]["month"]["costUsd"] == 0

    saved = put_limits(api, run={"tokens": 50_000}, day={"costUsd": 5.004}, warnAt=0.9)
    assert saved.status_code == 200, saved.text
    data = saved.json()
    assert data["version"] == 1 and data["timezone"] == "Asia/Seoul"
    assert data["limits"]["run"] == {"costUsd": None, "tokens": 50_000}
    assert data["limits"]["day"]["costUsd"] == 5.0 and data["limits"]["warnAt"] == 0.9

    stale = api.put("/api/usage/limits", json={"version": 0, "day": {"tokens": 1}})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"
    for bad in (
        {"day": {"tokens": 0}},
        {"day": {"costUsd": -1}},
        {"day": {"tokens": 1.5}},
        {"timezone": "Mars/Base"},
        {"warnAt": 0.2},
        {"week": {"tokens": 1}},
    ):
        response = api.put("/api/usage/limits", json={"version": 1, **bad})
        assert response.status_code == 422, bad
    no_csrf = api.put("/api/usage/limits", json={"version": 1}, headers={"X-CSRF-Token": "wrong"})
    assert no_csrf.status_code == 403
    cleared = put_limits(api)  # 비우면 한도 없음
    assert cleared.json()["limits"]["run"]["tokens"] is None


def test_run_token_limit_stops_the_running_step(api: TestClient, world: World) -> None:
    """도는 중: 단계가 센 토큰이 실행 한 번 토큰 한도에 닿으면 프로세스를 멈추고 BUDGET_EXCEEDED."""
    assert put_limits(api, run={"tokens": 100}).status_code == 200
    world.scenario("hang-usage")
    run = start_example(api)
    done = wait_status(api, run["id"], "FAILED", "CANCELLED")
    design = step(done, "design")
    assert (done["status"], design["status"], design["errorCode"]) == ("FAILED", "FAILED", "BUDGET_EXCEEDED")
    assert ": 실행 한 번 토큰 한도 100 중 " in design["errorMessage"]
    assert design["usage"]["partial"] is True and design["usage"]["cacheCreationInputTokens"] == 200
    assert step(done, "approve")["status"] == "SKIPPED"


def test_model_step_does_not_start_after_a_limit_is_reached(
    api: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """시작 전: 실행이 시작된 뒤 다른 실행이 하루 한도를 다 쓰면, 다음 모델 단계는 프로세스를 띄우지 않는다."""
    db = services(api).db
    spend(db, cost=2.0)
    assert put_limits(api, day={"costUsd": 1.0}).status_code == 200
    monkeypatch.setattr(routes_runs.budget, "check_start", lambda *_args: None)  # 실행은 이미 시작됐다
    run = start_example(api)
    done = wait_status(api, run["id"], "FAILED", "WAITING_HUMAN")
    design = step(done, "design")
    assert design["errorCode"] == "BUDGET_EXCEEDED"
    assert design["errorMessage"].endswith(": 하루 비용 한도 $1.00 중 $2.00")
    assert design["usage"] is None
    assert world.calls("claude") == []


def test_finished_step_warns_once_at_the_warning_level(api: TestClient, world: World) -> None:
    warned: list[str] = []
    services(api).executor.on_budget_warning = lambda breach: warned.append(breach.text())
    assert put_limits(api, day={"costUsd": 0.02}, warnAt=0.5).status_code == 200
    run = start_example(api)  # 설계(design-ok)가 $0.01을 쓴다: 50%에 닿는다
    done = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED")
    assert done["status"] == "WAITING_HUMAN"
    assert warned == ["하루 비용 한도 $0.02 중 $0.01"]


def test_run_start_is_refused_when_day_or_month_limit_is_reached(api: TestClient) -> None:
    spend(services(api).db, input_tokens=600, cache_read=10**6)
    assert put_limits(api, month={"tokens": 500}).status_code == 200
    assert api.get("/api/usage/limits").json()["exceeded"]["detail"] == "한 달 토큰 한도 500 중 600"
    flow = next(f for f in api.get("/api/flows").json()["flows"] if f["valid"])
    response = api.post(f"/api/flows/{flow['id']}/runs", json={"inputs": {"repo": "octo/hello", "issue": 1}})
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "BUDGET_EXCEEDED"
    assert error["limit"] == {"scope": "month", "measure": "tokens", "limit": 500, "used": 600}
    assert error["detail"] == "한 달 토큰 한도 500 중 600"


@pytest.fixture
def label_api(tmp_path: Path, settings: Settings) -> Iterator[tuple[TestClient, World]]:
    world = make_world(tmp_path, settings)
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        client.portal.call(services(client).poller.stop)  # type: ignore[union-attr]
        yield client, world


def test_label_run_is_skipped_and_recorded(label_api: tuple[TestClient, World]) -> None:
    api, world = label_api
    skipped: list[tuple[str, str, int, str]] = []
    poller = services(api).poller
    assert poller is not None
    poller.on_budget = lambda flow, repo, issue, breach: skipped.append(
        (flow.name, repo, issue, breach.text())
    )
    flow = create(api, label_flow())
    assert api.post(f"/api/flows/{flow['id']}/activate").status_code == 200
    spend(services(api).db, input_tokens=20)
    assert put_limits(api, day={"tokens": 10}).status_code == 200
    serve(world, issues=[{"number": 1}], events={1: [labeled(11, "octocat")]}, perms={"octocat": "write"})
    assert poll(api) == []
    events = [
        (e.event_id, e.outcome, e.run_id) for e in triggers_repo.events_of(services(api).db, flow["id"])
    ]
    assert events == [(11, "budget", None)]
    assert skipped == [("label", REPO, 1, "하루 토큰 한도 10 중 20")]
    assert api.get("/api/runs", params={"flowId": flow["id"]}).json()["runs"] == []
    # 한도를 올려도 같은 이벤트로 다시 돌지 않는다(처리한 이벤트)
    assert put_limits(api, day={"tokens": 1000}).status_code == 200
    assert poll(api, minutes_later=10) == []


# 알림 --------------------------------------------------------------------------------------------
class Recorder:
    def __init__(self) -> None:
        self.sent: list[tuple[Channel, Message]] = []

    async def __call__(self, channel: Channel, message: Message) -> None:
        self.sent.append((channel, message))


def notifier_for(db: Engine, tmp_path: Path, recorder: Recorder) -> Notifier:
    notifier = Notifier(Settings(data_dir=tmp_path, port=7357, seed_example_flow=False), db, sender=recorder)

    async def go() -> None:
        await notifier.start()
        await notifier.stop()

    asyncio.run(go())
    return notifier


def test_budget_failure_sends_one_budget_notice(db: Engine, tmp_path: Path) -> None:
    recorder = Recorder()
    notifier = notifier_for(db, tmp_path, recorder)
    run_id = spend(db, cost=None)
    with Session(db) as session:
        run = session.get(RunRow, run_id)
        assert run is not None
        run.status, run.inputs_json = "FAILED", json.dumps({"repo": "octo/hello", "issue": 3})
        session.add(run)
        session.add(
            StepRow(
                id=new_id(),
                run_id=run_id,
                node_id="design",
                node_type="ai.design",
                type_version=4,
                position=1,
                status="FAILED",
                error_code="BUDGET_EXCEEDED",
                error_detail="하루 비용 한도 $1.00 중 $1.20",
            )
        )
        session.add(
            RunEventRow(run_id=run_id, kind="run", data_json=json.dumps({"run": {"status": "FAILED"}}))
        )
        session.commit()
    asyncio.run(notifier.process())
    titles = [m.title for c, m in recorder.sent if c == "desktop"]
    assert titles == ["autoco-agent · 비용 한도에 닿음"]
    message = recorder.sent[0][1]
    assert message.lines == (
        "다른 흐름 · octo/hello#3",
        "하루 비용 한도 $1.00 중 $1.20",
        f"http://127.0.0.1:7357/runs/detail/?id={run_id}",
    )


def test_pushed_budget_notices_respect_switches(db: Engine, tmp_path: Path) -> None:
    from autoco_agent.runtime.notify.notifier import save_preferences

    recorder = Recorder()
    notifier = notifier_for(db, tmp_path, recorder)
    notifier.push(Notice("budgetWarning", None, "", budget="하루 비용 한도 $1.00 중 $0.85"))
    asyncio.run(notifier.process())
    message = recorder.sent[0][1]
    assert message.title == "autoco-agent · 비용 한도 알림 기준을 넘음"
    assert message.lines == ("하루 비용 한도 $1.00 중 $0.85", "http://127.0.0.1:7357/usage/")
    assert "<http://127.0.0.1:7357/usage/|사용량 보기>" in message.slack

    save_preferences(db, {"budgetWarning": False}, {})
    recorder.sent.clear()
    notifier.push(Notice("budgetWarning", None, "", budget="한 달 비용 한도 $9.00 중 $8.00"))
    asyncio.run(notifier.process())
    assert recorder.sent == []

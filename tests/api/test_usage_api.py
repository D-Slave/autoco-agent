"""실행 합계·사용량(P2 설계 2장, P2 API 1장)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.db.flows import new_id
from autoco_agent.db.models import FlowRow, RunRow, StepRow, utcnow
from autoco_agent.db.usage import usage_total
from tests.conftest import BASE_URL, login
from tests.fakes.nodes import fake_registry

CLAUDE = {
    "inputTokens": 100,
    "outputTokens": 20,
    "cacheReadInputTokens": 1000,
    "cacheCreationInputTokens": 5,
    "costUsd": 0.25,
    "durationMs": 9000,
    "numTurns": 3,
}
CODEX = {
    "inputTokens": 50,
    "outputTokens": 10,
    "cacheReadInputTokens": 0,
    "cacheCreationInputTokens": 0,
    "costUsd": None,
    "durationMs": 0,
    "numTurns": 1,
}


@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings, registry=fake_registry()), base_url=BASE_URL) as client:
        login(client, settings)
        yield client


def engine_of(api: TestClient) -> Engine:
    db: Engine = api.app.state.services.db  # type: ignore[attr-defined]
    return db


def add_run(
    db: Engine,
    created: datetime,
    steps: list[dict[str, Any]],
    *,
    flow_id: str = "flow-a",
    flow_name: str = "흐름 A",
    status: str = "SUCCEEDED",
    started: datetime | None = None,
    finished: datetime | None = None,
) -> str:
    run = RunRow(
        id=new_id(),
        flow_id=flow_id,
        flow_name=flow_name,
        flow_version=1,
        graph_json=json.dumps({"nodes": [], "edges": []}),
        inputs_json="{}",
        status=status,
        created_at=created,
        started_at=started,
        finished_at=finished,
    )
    rows = [
        StepRow(
            id=new_id(),
            run_id=run.id,
            node_id=step.get("node", f"n{index}"),
            iteration=step.get("iteration", 0),
            node_type=step.get("type", "ai.implement"),
            type_version=1,
            position=index,
            status=step.get("status", "SUCCEEDED"),
            usage_json=json.dumps(step["usage"]) if "usage" in step else None,
            wait_message=step.get("wait"),
            started_at=step.get("started"),
            finished_at=step.get("finished"),
        )
        for index, step in enumerate(steps)
    ]
    with Session(db, expire_on_commit=False) as session:
        session.add(run)
        session.add_all(rows)
        session.commit()
    return run.id


def test_usage_total_sums_tokens_and_marks_missing_cost() -> None:
    assert usage_total([None, None]) is None
    total = usage_total([json.dumps(CLAUDE), None, json.dumps(CODEX), json.dumps(CLAUDE)])
    assert total == {
        "inputTokens": 250,
        "outputTokens": 50,
        "cacheReadInputTokens": 2000,
        "cacheCreationInputTokens": 10,
        "costUsd": 0.5,
        "costComplete": False,
        "modelSteps": 3,
        "partialSteps": 0,
    }
    cut = usage_total([json.dumps({**CODEX, "partial": True}), json.dumps(CLAUDE)])
    assert cut is not None and (cut["modelSteps"], cut["partialSteps"]) == (2, 1)
    only_codex = usage_total([json.dumps(CODEX)])
    assert only_codex is not None
    assert only_codex["costUsd"] is None
    assert only_codex["costComplete"] is False
    claude = usage_total([json.dumps(CLAUDE)])
    assert claude is not None
    assert claude["costComplete"] is True
    # 모양이 틀린 usage는 세지 않는다
    assert usage_total(["[1]", "not json"]) is None


def test_run_list_and_detail_carry_totals(api: TestClient) -> None:
    db = engine_of(api)
    t0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    run_id = add_run(
        db,
        t0,
        [
            {"node": "impl", "usage": CLAUDE},
            {"node": "impl", "iteration": 1, "usage": CLAUDE},  # 지난 회차도 센다
            {"node": "review", "type": "ai.review", "usage": CODEX},
            {
                "node": "approve",
                "type": "human.approval",
                "wait": "확인",
                "started": t0 + timedelta(minutes=2),
                "finished": t0 + timedelta(minutes=7),
            },
            {"node": "pr", "type": "github.pr"},
        ],
        started=t0,
        finished=t0 + timedelta(minutes=10),
    )
    idle = add_run(db, t0 + timedelta(hours=1), [{"node": "x"}], status="QUEUED")

    runs = {r["id"]: r for r in api.get("/api/runs").json()["runs"]}
    summary = runs[run_id]
    assert summary["usage"]["inputTokens"] == 250
    assert summary["usage"]["costUsd"] == 0.5
    assert summary["usage"]["costComplete"] is False
    assert summary["usage"]["modelSteps"] == 3
    assert summary["durationMs"] == 600_000
    assert summary["waitingMs"] == 300_000
    assert runs[idle]["usage"] is None
    assert runs[idle]["durationMs"] is None
    assert runs[idle]["waitingMs"] is None

    detail = api.get(f"/api/runs/{run_id}").json()
    assert detail["usage"] == summary["usage"]
    assert detail["durationMs"] == 600_000


def test_waiting_and_duration_count_up_to_now_while_open(api: TestClient) -> None:
    db = engine_of(api)
    started = utcnow() - timedelta(minutes=3)
    run_id = add_run(
        db,
        started,
        [
            {
                "node": "approve",
                "type": "human.approval",
                "wait": "확인",
                "status": "WAITING_HUMAN",
                "started": started,
            }
        ],
        status="WAITING_HUMAN",
        started=started,
    )
    run = api.get(f"/api/runs/{run_id}").json()
    assert 170_000 <= run["durationMs"] <= 240_000
    assert 170_000 <= run["waitingMs"] <= 240_000


def test_run_list_pages_with_cursor_and_period(api: TestClient) -> None:
    db = engine_of(api)
    base = datetime(2026, 12, 1, tzinfo=UTC)
    ids = [add_run(db, base + timedelta(days=i), []) for i in range(5)]
    same = add_run(db, base + timedelta(days=4), [])  # 같은 시각도 빠지거나 겹치지 않는다

    seen: list[str] = []
    cursor = None
    for _ in range(5):
        query = "/api/runs?limit=2" + (f"&cursor={cursor}" if cursor else "")
        page = api.get(query).json()
        seen += [r["id"] for r in page["runs"]]
        cursor = page["nextCursor"]
        if cursor is None:
            break
    assert sorted(seen) == sorted([*ids, same])
    assert len(seen) == len(set(seen)) == 6
    assert set(seen[:2]) == {ids[4], same}

    window = api.get("/api/runs?from=2026-12-02T00:00:00Z&to=2026-12-03T23:59:59Z").json()
    assert [r["id"] for r in window["runs"]] == [ids[2], ids[1]]
    assert window["nextCursor"] is None
    # 시간대가 붙은 값도 UTC로 맞춘다(12-02 09:00+09:00 = 12-02 00:00Z)
    kst = api.get(
        "/api/runs", params={"from": "2026-12-02T09:00:00+09:00", "to": "2026-12-02T09:00:00+09:00"}
    )
    assert [r["id"] for r in kst.json()["runs"]] == [ids[1]]


def test_bad_period_and_cursor_are_rejected(api: TestClient) -> None:
    backwards = api.get("/api/runs?from=2026-12-05T00:00:00Z&to=2026-12-01T00:00:00Z")
    assert backwards.status_code == 422
    assert backwards.json()["error"]["code"] == "INVALID_PERIOD"
    assert api.get("/api/runs?cursor=%%%").json()["error"]["code"] == "INVALID_REQUEST"
    assert api.get("/api/runs?cursor=bm9waXBl").status_code == 422
    too_long = api.get("/api/usage?from=2025-01-01T00:00:00Z&to=2026-12-01T00:00:00Z")
    assert too_long.json()["error"]["code"] == "INVALID_PERIOD"
    assert api.get("/api/usage?bucket=week").status_code == 422


def test_usage_report_groups_by_day_flow_and_node_type(api: TestClient) -> None:
    db = engine_of(api)
    with Session(db) as session:
        session.add(FlowRow(id="flow-a", name="새 이름", graph_json="{}"))
        session.commit()
    d1 = datetime(2026, 12, 2, 23, 30, tzinfo=UTC)
    d3 = datetime(2026, 12, 4, 0, 10, tzinfo=UTC)
    add_run(db, d1, [{"usage": CLAUDE}, {"type": "ai.review", "usage": CODEX}], flow_name="옛 이름")
    add_run(db, d3, [{"usage": CLAUDE}, {"type": "human.approval"}])
    add_run(db, d3, [{"type": "ai.design", "usage": CLAUDE}], flow_id="flow-b", flow_name="흐름 B")
    add_run(db, datetime(2026, 11, 1, tzinfo=UTC), [{"usage": CLAUDE}])  # 기간 밖

    report = api.get("/api/usage?from=2026-12-02T00:00:00Z&to=2026-12-04T23:59:59Z").json()
    assert report["from"] == "2026-12-02T00:00:00Z"
    assert report["to"] == "2026-12-04T23:59:59Z"
    totals = report["totals"]
    assert totals["runs"] == 3
    assert totals["modelSteps"] == 4
    assert totals["inputTokens"] == 350
    assert totals["costUsd"] == 0.75
    assert totals["costComplete"] is False

    days = [(b["start"], b["runs"], b["inputTokens"], b["costUsd"]) for b in report["buckets"]]
    assert days == [
        ("2026-12-02T00:00:00Z", 1, 150, 0.25),
        ("2026-12-03T00:00:00Z", 0, 0, None),  # 실행이 없는 날도 채운다
        ("2026-12-04T00:00:00Z", 2, 200, 0.5),
    ]

    flows = {f["flowId"]: f for f in report["byFlow"]}
    assert flows["flow-a"]["flowName"] == "새 이름"  # 지금 흐름 이름
    assert flows["flow-a"]["runs"] == 2
    assert flows["flow-a"]["costUsd"] == 0.5
    assert flows["flow-b"]["flowName"] == "흐름 B"  # 지운 흐름은 실행에 남은 이름

    types = {t["nodeType"]: t for t in report["byNodeType"]}
    assert set(types) == {"ai.implement", "ai.review", "ai.design"}
    assert types["ai.implement"]["steps"] == 2
    assert types["ai.review"]["costUsd"] is None
    assert types["ai.review"]["costComplete"] is False

    only_b = api.get("/api/usage?from=2026-12-02T00:00:00Z&to=2026-12-04T23:59:59Z&flowId=flow-b").json()
    assert only_b["totals"]["runs"] == 1
    assert [f["flowId"] for f in only_b["byFlow"]] == ["flow-b"]


def test_usage_defaults_to_last_30_days(api: TestClient) -> None:
    report = api.get("/api/usage").json()
    assert len(report["buckets"]) == 30
    today = utcnow().date().isoformat()
    assert report["buckets"][-1]["start"] == f"{today}T00:00:00Z"
    assert report["to"] == f"{today}T23:59:59Z"
    assert report["totals"] == {
        "runs": 0,
        "modelSteps": 0,
        "inputTokens": 0,
        "outputTokens": 0,
        "cacheReadInputTokens": 0,
        "cacheCreationInputTokens": 0,
        "costUsd": None,
        "costComplete": True,
    }
    assert report["byFlow"] == []
    assert report["byNodeType"] == []
    assert report["byRunner"] == []


def test_usage_by_runner_and_model(api: TestClient) -> None:
    """실행기·모델별(설계 P3 3.2): 단계 usage의 runner·model로 묶는다. P3 전 단계는 null로 따로."""
    db = engine_of(api)
    day = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    sonnet = {**CLAUDE, "runner": "claude", "model": "sonnet"}
    default = {**CLAUDE, "runner": "claude", "model": None}
    codex = {**CODEX, "runner": "codex", "model": None}
    add_run(
        db,
        day,
        [{"usage": sonnet}, {"usage": sonnet}, {"usage": default}, {"usage": codex}, {"usage": CLAUDE}],
    )
    report = api.get("/api/usage?from=2026-12-02T00:00:00Z&to=2026-12-02T23:59:59Z").json()
    rows = [(r["runner"], r["model"], r["steps"], r["inputTokens"], r["costUsd"]) for r in report["byRunner"]]
    assert rows == [
        ("claude", "sonnet", 2, 200, 0.5),
        ("claude", None, 1, 100, 0.25),
        (None, None, 1, 100, 0.25),  # 실행기를 남기기 전 단계는 뒤에
        ("codex", None, 1, 50, None),
    ]
    codex_row = report["byRunner"][-1]
    assert codex_row["costComplete"] is False

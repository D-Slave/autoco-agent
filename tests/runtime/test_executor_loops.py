"""실행기의 갈래·되돌림(설계 P1 3장): 회차, 되돌림 입력, 상한, 받을 곳 없는 지적, 사람 반려 되돌림."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import Engine

from autoco_agent.config import Settings
from autoco_agent.db import runs as repo
from autoco_agent.db.engine import create_db_engine, migrate
from autoco_agent.runtime.datadir import ensure_data_dir
from autoco_agent.runtime.events import EventHub
from autoco_agent.runtime.executor import Executor
from autoco_agent.runtime.views import run_detail_json
from tests.fakes.nodes import CALLS, GATE_RUNS, edge, fake_registry, loop_edge, node
from tests.runtime.test_executor import start, wait_run


@pytest.fixture
def db(settings: Settings) -> Engine:
    ensure_data_dir(settings)
    engine = create_db_engine(settings.db_path)
    migrate(engine)
    return engine


@pytest.fixture
async def executor(settings: Settings, db: Engine) -> AsyncIterator[Executor]:
    CALLS.clear()
    GATE_RUNS.clear()
    ex = Executor(settings, db, fake_registry(), EventHub())
    await ex.start()
    yield ex
    await ex.stop()


def review_loop(fail_times: int, max_iterations: int = 2) -> dict[str, Any]:
    return {
        "nodes": [
            node("t", "t.trigger"),
            node("impl", "t.impl"),
            node("gate", "t.gate", fail_times=fail_times),
            node("sink", "t.sink"),
        ],
        "edges": [
            edge("t", "out", "impl", "in"),
            edge("impl", "out", "gate", "in"),
            edge("gate", "pass", "sink", "in"),
            loop_edge("gate", "fix", "impl", "feedback", max_iterations),
        ],
    }


def current(ex: Executor, run_id: str) -> dict[str, Any]:
    return {s.node_id: s for s in repo.current_steps(ex.db, run_id)}


async def wait_waiting(ex: Executor, run_id: str, node_id: str, iteration: int) -> Any:
    """그 회차의 사람 단계가 대기에 들어갈 때까지(반려 직후엔 실행 상태가 아직 WAITING_HUMAN일 수 있다)."""
    for _ in range(250):
        step = current(ex, run_id)[node_id]
        if step.iteration == iteration and step.status == "WAITING_HUMAN":
            return step
        await asyncio.sleep(0.02)
    raise AssertionError(f"{node_id} iteration {iteration} did not wait")


async def test_branch_pass_runs_without_looping(executor: Executor) -> None:
    run = start(executor, review_loop(fail_times=0))
    await wait_run(executor, run.id, "SUCCEEDED")
    assert CALLS == ["trigger", "impl", "gate:g", "sink"]
    assert all(s.iteration == 0 for s in repo.steps_of(executor.db, run.id))


async def test_feedback_loops_back_with_the_feedback_as_input(executor: Executor) -> None:
    run = start(executor, review_loop(fail_times=1))
    finished = await wait_run(executor, run.id, "SUCCEEDED")
    assert CALLS == ["trigger", "impl", "gate:g", "impl<g0", "gate:g", "sink"]
    steps = current(executor, run.id)
    assert (steps["impl"].iteration, steps["gate"].iteration, steps["sink"].iteration) == (1, 1, 0)
    assert json.loads(steps["impl"].loop_inputs_json)["feedback"]["summary"] == "g0"
    detail = run_detail_json(finished, repo.steps_of(executor.db, run.id))
    assert [s["nodeId"] for s in detail["steps"]] == ["t", "impl", "gate", "sink"]
    assert [(s["nodeId"], s["iteration"]) for s in detail["history"]] == [("gate", 0), ("impl", 0)]
    assert detail["loops"] == [{"edge": 3, "used": 1, "max": 2}]
    assert list(json.loads(steps["gate"].outputs_json)) == ["pass"]


async def test_loop_limit_fails_the_step_and_keeps_the_last_feedback(executor: Executor) -> None:
    run = start(executor, review_loop(fail_times=9, max_iterations=1))
    await wait_run(executor, run.id, "FAILED")
    steps = current(executor, run.id)
    assert steps["gate"].status == "FAILED" and steps["gate"].error_code == "LOOP_LIMIT"
    assert steps["gate"].iteration == 1
    assert json.loads(steps["gate"].outputs_json)["fix"]["summary"] == "g1"
    assert steps["sink"].status == "SKIPPED"
    assert CALLS.count("impl") + CALLS.count("impl<g0") == 2


async def test_feedback_with_no_consumer_fails(executor: Executor) -> None:
    raw = review_loop(fail_times=1)
    raw["edges"].pop()  # 되돌림 연결 없음
    run = start(executor, raw)
    await wait_run(executor, run.id, "FAILED")
    gate = current(executor, run.id)["gate"]
    assert (gate.status, gate.error_code) == ("FAILED", "FEEDBACK_UNHANDLED")


async def test_unfilled_branch_is_skipped_and_marked(executor: Executor) -> None:
    raw = review_loop(fail_times=0)
    raw["edges"].pop()
    raw["nodes"].append(node("fb", "t.fbsink"))
    raw["edges"].append(edge("gate", "fix", "fb", "in"))
    run = start(executor, raw)
    await wait_run(executor, run.id, "SUCCEEDED")
    steps = current(executor, run.id)
    assert (steps["fb"].status, steps["fb"].skipped_branch) == ("SKIPPED", True)
    assert (steps["sink"].status, steps["sink"].skipped_branch) == ("SUCCEEDED", False)


def human_loop(connect_rejected: bool) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "nodes": [
            node("t", "t.trigger"),
            node("impl", "t.impl"),
            node("ask", "t.human2"),
            node("after", "t.after"),
        ],
        "edges": [
            edge("t", "out", "impl", "in"),
            edge("impl", "out", "ask", "in"),
            edge("ask", "approved", "after", "in"),
        ],
    }
    if connect_rejected:
        raw["edges"].append(loop_edge("ask", "rejected", "impl", "feedback"))
    return raw


async def test_human_reject_loops_back_then_approval_finishes(executor: Executor) -> None:
    run = start(executor, human_loop(connect_rejected=True))
    await wait_run(executor, run.id, "WAITING_HUMAN")
    ask = current(executor, run.id)["ask"]
    rejected = executor.decide(run.id, ask.id, approved=False, note="다시")
    assert rejected.status == "REJECTED"
    ask2 = await wait_waiting(executor, run.id, "ask", 1)
    assert ask2.id != ask.id
    executor.decide(run.id, ask2.id, approved=True, note="좋음")
    await wait_run(executor, run.id, "SUCCEEDED")
    assert CALLS == ["trigger", "impl", "human2", "impl<다시", "human2", "sink"]


async def test_human_reject_without_loop_ends_the_run_rejected(executor: Executor) -> None:
    run = start(executor, human_loop(connect_rejected=False))
    await wait_run(executor, run.id, "WAITING_HUMAN")
    executor.decide(run.id, current(executor, run.id)["ask"].id, approved=False, note="no")
    await wait_run(executor, run.id, "REJECTED")
    assert current(executor, run.id)["after"].status == "SKIPPED"


async def test_cancel_during_second_iteration(executor: Executor) -> None:
    run = start(executor, human_loop(connect_rejected=True))
    await wait_run(executor, run.id, "WAITING_HUMAN")
    executor.decide(run.id, current(executor, run.id)["ask"].id, approved=False, note="again")
    await wait_waiting(executor, run.id, "ask", 1)
    executor.cancel(run.id)
    await wait_run(executor, run.id, "CANCELLED")
    steps = current(executor, run.id)
    assert steps["ask"].status == "CANCELLED" and steps["ask"].iteration == 1

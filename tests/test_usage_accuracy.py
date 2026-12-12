"""모델을 부른 단계는 어떻게 끝나든 쓴 만큼 남는다(설계 P5 3.1): 결과 모양 오류·CLI 오류·취소·서버 재시작.
가짜 claude만 쓴다."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.db import runs as runs_repo
from autoco_agent.db.engine import create_db_engine
from autoco_agent.runtime.executor import _usage_of
from tests.conftest import BASE_URL, login
from tests.fakes.world import World, make_world
from tests.test_example_flow import start_example, step, wait_status

STREAMED = {
    "inputTokens": 37,
    "outputTokens": 15,
    "cacheReadInputTokens": 2200,
    "cacheCreationInputTokens": 200,
}


@pytest.fixture
def world(tmp_path: Any, settings: Settings) -> World:
    # 바뀔 때마다 적어 시험이 흐름의 마지막 값까지 읽힌 것을 기다릴 수 있게
    return make_world(tmp_path, replace(settings, seed_example_flow=True, usage_flush_seconds=0))


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def tokens_of(usage: dict[str, Any]) -> dict[str, Any]:
    return {key: usage[key] for key in STREAMED}


def test_invalid_output_keeps_the_result_usage(api: TestClient, world: World) -> None:
    world.scenario("bad-shape-usage")
    run = start_example(api)
    done = wait_status(api, run["id"], "FAILED", "WAITING_HUMAN")
    design = step(done, "design")
    assert (design["status"], design["errorCode"]) == ("FAILED", "INVALID_OUTPUT")
    usage = design["usage"]
    assert tokens_of(usage) == {
        "inputTokens": 40,
        "outputTokens": 20,
        "cacheReadInputTokens": 500,
        "cacheCreationInputTokens": 10,
    }
    assert (usage["costUsd"], usage["runner"], usage.get("partial")) == (0.02, "claude", None)
    assert done["usage"]["costUsd"] == 0.02 and done["usage"]["modelSteps"] == 1


def test_crashed_cli_keeps_streamed_usage(api: TestClient, world: World) -> None:
    world.scenario("crash-usage")
    run = start_example(api)
    done = wait_status(api, run["id"], "FAILED", "WAITING_HUMAN")
    design = step(done, "design")
    assert design["errorCode"] == "MODEL_FAILED"
    assert tokens_of(design["usage"]) == STREAMED
    assert (design["usage"]["partial"], design["usage"]["costUsd"]) == (True, None)
    assert (done["usage"]["costComplete"], done["usage"]["partialSteps"]) == (False, 1)


def _wait_for_usage(api: TestClient, run_id: str) -> dict[str, Any]:
    """가짜 claude가 멈추기 전에 낸 세 줄이 모두 행에 적힐 때까지."""
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        run = api.get(f"/api/runs/{run_id}").json()
        usage = step(run, "design")["usage"]
        if usage and tokens_of(usage) == STREAMED:
            return run
        time.sleep(0.05)
    raise AssertionError("usage was not recorded while running")


def test_running_step_records_usage_and_cancel_keeps_it(api: TestClient, world: World) -> None:
    world.scenario("hang-usage")
    run = start_example(api)
    running = _wait_for_usage(api, run["id"])
    assert step(running, "design")["status"] == "RUNNING"
    assert step(running, "design")["usage"]["partial"] is True
    assert api.post(f"/api/runs/{run['id']}/cancel").status_code == 202
    done = wait_status(api, run["id"], "CANCELLED")
    design = step(done, "design")
    assert design["status"] == "CANCELLED"
    assert tokens_of(design["usage"]) == STREAMED and design["usage"]["partial"] is True


def test_restarted_step_carries_usage_of_the_cut_attempt(world: World) -> None:
    """서버가 끊긴 뒤 다시 도는(다시 해도 되는) 설계 단계는 끊긴 시도에서 쓴 값 위에 더한다."""
    world.scenario("hang-usage")
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        run = start_example(client)
        _wait_for_usage(client, run["id"])
    db = create_db_engine(world.settings.db_path)
    cut = next(s for s in runs_repo.current_steps(db, run["id"]) if s.node_id == "design")
    carried = _usage_of(cut)
    assert carried is not None and tokens_of(carried) == STREAMED

    world.scenario("design-ok")
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        done = wait_status(client, run["id"], "WAITING_HUMAN", "FAILED")
        design = step(done, "design")
        assert design["status"] == "SUCCEEDED", json.dumps(design, ensure_ascii=False)
        # 끊긴 시도(37·15) + 다시 돈 시도의 result 합계(100·50)
        assert (design["usage"]["inputTokens"], design["usage"]["outputTokens"]) == (137, 65)
        assert design["usage"]["partial"] is True and design["usage"]["costUsd"] is None

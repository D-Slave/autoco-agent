"""예제 흐름 v2 끝까지: 이슈 → 설계 → 승인 → 구현 → 리뷰 → 검사 → PR(가짜 claude·gh, 로컬 bare 원격, 실제 샌드박스).

거절하면 설계로 되돌아가고, 승인하기 전에는 구현하지 않는다.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.runtime.sandbox import sandbox_kind
from autoco_agent.seed import EXAMPLE_V2_NAME
from tests.conftest import BASE_URL, login
from tests.fakes.world import World, args_of, make_world
from tests.test_example_flow import example_flow, step, wait_status
from tests.test_p1_nodes import CONFIG_OK, dump, push_file

pytestmark = pytest.mark.skipif(sandbox_kind() is None, reason="no sandbox on this system")


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, replace(settings, seed_example_flow=True))


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def wait_approve(api: TestClient, run_id: str, iteration: int) -> dict[str, Any]:
    deadline = time.monotonic() + 60
    run: dict[str, Any] = {}
    while time.monotonic() < deadline:
        run = api.get(f"/api/runs/{run_id}").json()
        ask = step(run, "approve")
        if ask["iteration"] == iteration and ask["status"] == "WAITING_HUMAN":
            return run
        if run["status"] in ("FAILED", "SUCCEEDED", "CANCELLED", "REJECTED"):
            break
        time.sleep(0.05)
    raise AssertionError(dump(run))


def test_example_v2_reject_redesigns_then_approve_opens_code_pr(api: TestClient, world: World) -> None:
    push_file(world, ".autoco-agent.yml", CONFIG_OK)
    world.scenario("design-ok\ndesign-ok\nimplement-ok\nreview-approve\n")
    flow = example_flow(api, EXAMPLE_V2_NAME)
    assert flow["valid"] is True
    started = api.post(f"/api/flows/{flow['id']}/runs", json={"inputs": {"repo": "octo/hello", "issue": 1}})
    assert started.status_code == 201, started.text
    run_id = started.json()["id"]

    first = wait_approve(api, run_id, 0)
    assert step(first, "implement")["status"] == "PENDING"
    ask = step(first, "approve")
    rejected = api.post(f"/api/runs/{run_id}/steps/{ask['id']}/reject", json={"note": "범위를 줄여 주세요"})
    assert rejected.status_code == 200

    second = wait_approve(api, run_id, 1)
    assert step(second, "design")["iteration"] == 1
    assert "범위를 줄여 주세요" in (world.calls("claude")[1] / "stdin").read_text()
    assert len(world.calls("claude")) == 2  # 구현은 아직 돌지 않았다
    assert step(second, "implement")["status"] == "PENDING"

    ask = step(second, "approve")
    assert (
        api.post(f"/api/runs/{run_id}/steps/{ask['id']}/approve", json={"note": "좋아요"}).status_code == 200
    )
    done = wait_status(api, run_id, "SUCCEEDED", "FAILED", timeout=90)
    assert done["status"] == "SUCCEEDED", dump(done)

    head = step(done, "implement")["outputs"]["change"]["headSha"]
    assert step(done, "review")["outputs"]["approved"]["headSha"] == head
    assert step(done, "check")["outputs"]["passed"]["checks"]["passed"] is True
    pr = step(done, "pr")["outputs"]["pr"]
    assert (pr["headSha"], pr["number"]) == (head, 7)
    assert pr["localChecks"]["checkedSha"] == head
    created = [args_of(c) for c in world.calls("gh") if args_of(c)[:2] == ["pr", "create"]]
    assert len(created) == 1

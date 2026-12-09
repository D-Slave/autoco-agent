"""라벨 트리거(설계 P1 7.1): 흐름 켜기·끄기 API, 폴러가 라벨 이벤트로 실행을 시작하는 규칙(가짜 gh)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.api.deps import Services
from autoco_agent.config import Settings
from autoco_agent.db import triggers as triggers_repo
from autoco_agent.runtime.github_api import can_write
from autoco_agent.runtime.poller import latest_label_event
from tests.conftest import BASE_URL, login
from tests.fakes import github as gh
from tests.fakes.world import World, make_world
from tests.test_example_flow import step, wait_status
from tests.test_p1_nodes import edge, node

REPO = "octo/hello"
FUTURE = "2099-01-01T00:00:00Z"


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, settings)


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        client.portal.call(services(client).poller.stop)  # type: ignore[union-attr]
        yield client


def services(api: TestClient) -> Services:
    found: Services = api.app.state.services  # type: ignore[attr-defined]
    return found


def poll(api: TestClient, minutes_later: int = 0) -> list[str]:
    poller = services(api).poller
    assert poller is not None
    now = datetime.now(UTC) + timedelta(minutes=minutes_later)
    started: list[str] = api.portal.call(poller.poll_due, now)  # type: ignore[union-attr]
    return started


def label_flow(repo: str = REPO) -> dict[str, Any]:
    return {
        "nodes": [
            node("trigger", "trigger.issue_label", repo=repo, label="autoco"),
            node("clone", "github.clone"),
        ],
        "edges": [edge("trigger", "issue", "clone", "issue")],
    }


def labeled(event_id: int, actor: str, when: str = FUTURE, label: str = "autoco") -> dict[str, Any]:
    return {
        "id": event_id,
        "event": "labeled",
        "label": {"name": label},
        "actor": {"login": actor},
        "created_at": when,
    }


def serve(
    world: World, issues: list[dict[str, Any]], events: dict[int, list[dict[str, Any]]], perms: dict[str, str]
) -> None:
    gh.put(world.bin, f"repos/{REPO}/issues", issues)
    for number, items in events.items():
        gh.put(world.bin, f"repos/{REPO}/issues/{number}/events", items)
    for user, permission in perms.items():
        gh.put(world.bin, f"repos/{REPO}/collaborators/{user}/permission", {"permission": permission})


def create(api: TestClient, graph: dict[str, Any]) -> dict[str, Any]:
    response = api.post("/api/flows", json={"name": "label", "graph": graph})
    assert response.status_code == 201, response.text
    flow: dict[str, Any] = response.json()
    return flow


def test_activation_rules(api: TestClient) -> None:
    manual = create(
        api,
        {
            "nodes": [node("t", "trigger.manual"), node("c", "github.clone")],
            "edges": [edge("t", "issue", "c", "issue")],
        },
    )
    assert (manual["active"], manual["imported"], manual["trigger"]) == (False, False, "trigger.manual")
    assert api.post(f"/api/flows/{manual['id']}/activate").json()["error"]["code"] == "FLOW_NOT_ACTIVATABLE"
    no_repo = create(api, label_flow(repo=""))
    assert api.post(f"/api/flows/{no_repo['id']}/activate").status_code == 422

    flow = create(api, label_flow())
    assert flow["trigger"] == "trigger.issue_label"
    started = api.post(f"/api/flows/{flow['id']}/runs", json={"inputs": {"repo": REPO, "issue": 1}})
    assert started.status_code == 422 and started.json()["error"]["code"] == "INVALID_RUN_INPUTS"

    on = api.post(f"/api/flows/{flow['id']}/activate")
    assert on.status_code == 200 and on.json()["active"] is True
    assert [f["active"] for f in api.get("/api/flows").json()["flows"] if f["id"] == flow["id"]] == [True]
    assert api.delete(f"/api/flows/{flow['id']}").json()["error"]["code"] == "FLOW_ACTIVE"
    assert api.get("/api/environment").json()["poller"]["activeFlows"] == 1

    # 켜진 채로 고쳐도 켤 수 있는 모양이면 그대로, 레포를 비우면 꺼진다
    kept = api.put(f"/api/flows/{flow['id']}", json={"name": "renamed", "graph": label_flow(), "version": 1})
    assert kept.json()["active"] is True
    off = api.put(f"/api/flows/{flow['id']}", json={"name": "x", "graph": label_flow(repo=""), "version": 2})
    assert off.json()["active"] is False
    assert api.post(f"/api/flows/{flow['id']}/deactivate").json()["active"] is False
    assert api.delete(f"/api/flows/{flow['id']}").status_code == 204


def test_poller_starts_a_run_once_per_label_event(api: TestClient, world: World) -> None:
    flow = create(api, label_flow())
    assert api.post(f"/api/flows/{flow['id']}/activate").status_code == 200
    serve(
        world,
        issues=[{"number": 1}, {"number": 5, "pull_request": {}}, {"number": 3}],
        events={
            1: [
                labeled(10, "octocat", "2000-01-01T00:00:00Z"),
                labeled(11, "octocat"),
                labeled(12, "octocat", label="bug"),
            ],
            3: [labeled(30, "mallory")],
        },
        perms={"octocat": "write", "mallory": "read"},
    )
    [run_id] = poll(api)
    run = wait_status(api, run_id, "SUCCEEDED", "FAILED")
    assert run["status"] == "SUCCEEDED", run
    assert run["inputs"] == {"repo": REPO, "issue": 1}
    assert run["trigger"] == {"kind": "label", "label": "autoco", "actor": "octocat", "eventId": 11}
    assert step(run, "trigger")["outputs"]["issue"]["number"] == 1

    events = {
        (e.issue, e.event_id): (e.outcome, e.run_id)
        for e in triggers_repo.events_of(services(api).db, flow["id"])
    }
    assert events == {(1, 11): ("started", run_id), (3, 30): ("denied", None)}
    assert poll(api) == []  # 아직 확인 주기 전
    assert poll(api, minutes_later=10) == []  # 같은 이벤트로 두 번 실행하지 않는다
    assert api.get("/api/environment").json()["poller"]["lastPollAt"] is not None

    # 라벨을 뗐다 다시 달면 새 이벤트로 다시 실행한다
    gh.put(world.bin, f"repos/{REPO}/issues/1/events", [labeled(11, "octocat"), labeled(13, "octocat")])
    assert len(poll(api, minutes_later=20)) == 1

    assert api.post(f"/api/flows/{flow['id']}/deactivate").status_code == 200
    gh.put(world.bin, f"repos/{REPO}/issues/1/events", [labeled(14, "octocat")])
    assert poll(api, minutes_later=30) == []


def test_rate_limit_postpones_the_flow(api: TestClient, world: World) -> None:
    flow = create(api, label_flow())
    api.post(f"/api/flows/{flow['id']}/activate")
    reset = int((datetime.now(UTC) + timedelta(hours=1)).timestamp())
    gh.put(
        world.bin,
        f"repos/{REPO}/issues",
        {"message": "API rate limit exceeded"},
        status="403 Forbidden",
        headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(reset)},
    )
    assert poll(api) == []
    assert api.get("/api/environment").json()["poller"]["rateLimitedUntil"] is not None
    serve(world, issues=[{"number": 1}], events={1: [labeled(11, "octocat")]}, perms={"octocat": "admin"})
    assert poll(api, minutes_later=10) == []  # 한도 시각 전이라 미룬다
    assert len(poll(api, minutes_later=61)) == 1


def test_latest_label_event_and_permissions() -> None:
    since = datetime(2026, 1, 1, tzinfo=UTC)
    events = [
        labeled(1, "a", "2025-12-31T00:00:00Z"),
        labeled(2, "b", "2026-02-01T00:00:00Z"),
        labeled(3, "c", "2026-01-15T00:00:00Z"),
        {
            "id": 4,
            "event": "unlabeled",
            "label": {"name": "autoco"},
            "actor": {"login": "d"},
            "created_at": FUTURE,
        },
        labeled(5, "e", "not a time"),
    ]
    found = latest_label_event(events, "autoco", since)
    assert found is not None and (found.event_id, found.actor) == (2, "b")
    assert latest_label_event(events, "other", since) is None
    assert latest_label_event("garbage", "autoco", since) is None
    assert can_write({"permission": "write"}) and can_write({"permission": "read", "role_name": "maintain"})
    assert not can_write({"permission": "read"}) and not can_write(None)

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from tests.conftest import BASE_URL, login
from tests.fakes.nodes import chain, fake_registry


@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings, registry=fake_registry()), base_url=BASE_URL) as client:
        login(client, settings)
        yield client


def make_flow(api: TestClient, raw: dict[str, Any]) -> str:
    flow_id: str = api.post("/api/flows", json={"name": "f", "graph": raw}).json()["id"]
    return flow_id


def wait_status(api: TestClient, run_id: str, *wanted: str) -> dict[str, Any]:
    for _ in range(250):
        run: dict[str, Any] = api.get(f"/api/runs/{run_id}").json()
        if run["status"] in wanted:
            return run
        time.sleep(0.02)
    raise AssertionError(run)


def read_events(api: TestClient, run_id: str, headers: dict[str, str] | None = None) -> list[tuple[str, Any]]:
    events: list[tuple[str, Any]] = []
    with api.stream("GET", f"/api/runs/{run_id}/events", headers=headers or {}) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        kind = None
        for line in response.iter_lines():
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                events.append((kind or "", json.loads(line[6:])))
                if kind == "end":
                    break
    return events


def test_start_run_and_stream_events(api: TestClient) -> None:
    flow_id = make_flow(api, chain("t.work"))
    created = api.post(f"/api/flows/{flow_id}/runs", json={"inputs": {"repo": "octo/hello", "issue": 3}})
    assert created.status_code == 201
    run = created.json()
    assert run["status"] == "QUEUED"
    assert [s["status"] for s in run["steps"]] == ["PENDING", "PENDING"]
    assert run["inputs"] == {"repo": "octo/hello", "issue": 3}

    done = wait_status(api, run["id"], "SUCCEEDED")
    assert [s["status"] for s in done["steps"]] == ["SUCCEEDED", "SUCCEEDED"]
    assert done["graph"]["nodes"][0]["id"] == "n0"
    assert done["steps"][1]["outputs"]["out"]["label"] == ""

    events = read_events(api, run["id"])
    kinds = [k for k, _ in events]
    assert kinds[-1] == "end"
    assert events[-1][1] == {"runId": run["id"], "status": "SUCCEEDED"}
    assert {"run", "step", "log"} <= set(kinds)
    log = next(d for k, d in events if k == "log")
    assert set(log) == {"id", "runId", "stepId", "nodeId", "at", "kind", "text", "tool", "isError"}
    step = next(d for k, d in events if k == "step")
    assert step["step"]["nodeId"] in {"n0", "n1"}

    last_id = max(d["id"] for k, d in events if k != "end")
    resumed = read_events(api, run["id"], headers={"Last-Event-ID": str(last_id)})
    assert [k for k, _ in resumed] == ["end"]


def test_run_listing_and_filters(api: TestClient) -> None:
    flow_id = make_flow(api, chain("t.work"))
    run_id = api.post(f"/api/flows/{flow_id}/runs", json={"inputs": {"repo": "a/b", "issue": 1}}).json()["id"]
    wait_status(api, run_id, "SUCCEEDED")
    assert [r["id"] for r in api.get("/api/runs").json()["runs"]] == [run_id]
    assert api.get(f"/api/runs?flowId={flow_id}&status=SUCCEEDED").json()["runs"][0]["id"] == run_id
    assert api.get("/api/runs?status=FAILED").json()["runs"] == []
    assert api.get("/api/runs?limit=0").status_code == 422
    assert api.get("/api/runs/nope").json()["error"]["code"] == "RUN_NOT_FOUND"


def test_invalid_flow_and_inputs_are_rejected(api: TestClient) -> None:
    bad = chain("t.work")
    bad["edges"] = []
    flow_id = make_flow(api, bad)
    response = api.post(f"/api/flows/{flow_id}/runs", json={"inputs": {"repo": "a/b", "issue": 1}})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "FLOW_INVALID"
    assert response.json()["error"]["issues"]

    good = make_flow(api, chain("t.work"))
    response = api.post(f"/api/flows/{good}/runs", json={"inputs": {"repo": "not a repo <x>", "issue": 0}})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_RUN_INPUTS"
    assert set(response.json()["error"]["fields"]) == {"repo", "issue"}
    assert "<x>" not in response.text
    assert api.post("/api/flows/nope/runs", json={}).status_code == 404


def test_run_with_an_edited_graph_leaves_the_flow_alone(api: TestClient) -> None:
    flow_id = make_flow(api, chain("t.work"))
    before = api.get(f"/api/flows/{flow_id}").json()
    edited = chain("t.work", "t.work")
    created = api.post(
        f"/api/flows/{flow_id}/runs", json={"inputs": {"repo": "octo/hello", "issue": 3}, "graph": edited}
    )
    assert created.status_code == 201
    run = created.json()
    assert run["flowId"] == flow_id
    assert [n["id"] for n in run["graph"]["nodes"]] == ["n0", "n1", "n2"]
    assert len(run["steps"]) == 3
    done = wait_status(api, run["id"], "SUCCEEDED")
    assert [s["status"] for s in done["steps"]] == ["SUCCEEDED"] * 3

    after = api.get(f"/api/flows/{flow_id}").json()
    assert after["version"] == before["version"]
    assert after["graph"] == before["graph"]

    broken = chain("t.work", "t.work")
    broken["edges"] = broken["edges"][:1]
    response = api.post(
        f"/api/flows/{flow_id}/runs", json={"inputs": {"repo": "a/b", "issue": 1}, "graph": broken}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "FLOW_INVALID"


def test_approve_reject_and_cancel_endpoints(api: TestClient) -> None:
    flow_id = make_flow(api, chain("t.human", "t.approved"))
    run = api.post(f"/api/flows/{flow_id}/runs", json={"inputs": {"repo": "a/b", "issue": 1}}).json()
    waiting = wait_status(api, run["id"], "WAITING_HUMAN")
    human = waiting["steps"][1]
    assert human["waitMessage"] == "please decide"
    trigger = waiting["steps"][0]
    assert api.post(f"/api/runs/{run['id']}/steps/{trigger['id']}/approve").status_code == 409
    assert api.post(f"/api/runs/{run['id']}/steps/nope/approve").status_code == 404
    approved = api.post(f"/api/runs/{run['id']}/steps/{human['id']}/approve", json={"note": "ok"})
    assert approved.status_code == 200
    assert approved.json()["decision"] == "approved"
    assert wait_status(api, run["id"], "SUCCEEDED")["steps"][2]["status"] == "SUCCEEDED"
    assert api.post(f"/api/runs/{run['id']}/cancel").json()["error"]["code"] == "RUN_FINISHED"

    second = api.post(f"/api/flows/{flow_id}/runs", json={"inputs": {"repo": "a/b", "issue": 2}}).json()
    waiting = wait_status(api, second["id"], "WAITING_HUMAN")
    rejected = api.post(
        f"/api/runs/{second['id']}/steps/{waiting['steps'][1]['id']}/reject", json={"note": "no"}
    )
    assert rejected.json()["status"] == "REJECTED"
    final = wait_status(api, second["id"], "REJECTED")
    assert [s["status"] for s in final["steps"]] == ["SUCCEEDED", "REJECTED", "SKIPPED"]

    third = api.post(f"/api/flows/{flow_id}/runs", json={"inputs": {"repo": "a/b", "issue": 3}}).json()
    wait_status(api, third["id"], "WAITING_HUMAN")
    cancelled = api.post(f"/api/runs/{third['id']}/cancel")
    assert cancelled.status_code == 202
    assert wait_status(api, third["id"], "CANCELLED")["cancelRequested"] is True


def test_environment_endpoint_shape(api: TestClient) -> None:
    body = api.get("/api/environment").json()
    assert set(body) == {"os", "python", "app", "dataDir", "tools", "sandbox", "poller", "notifications"}
    assert body["notifications"] == {"desktop": None, "slackConfigured": False}
    assert body["poller"] == {"activeFlows": 0, "lastPollAt": None, "rateLimitedUntil": None}
    assert set(body["sandbox"]) == {"kind", "available", "version", "checkedAt", "checks", "hint"}
    assert [t["name"] for t in body["tools"]] == ["claude", "codex", "gh", "git"]
    assert set(body["tools"][0]) == {
        "name",
        "required",
        "runner",
        "installed",
        "version",
        "loggedIn",
        "outdated",
        "hint",
        "scopes",
    }
    assert [(t["runner"], t["required"]) for t in body["tools"]] == [
        (True, False),
        (True, False),
        (False, True),
        (False, True),
    ]
    assert body["app"]["port"] == 7357
    assert body["app"]["install"] == "git"

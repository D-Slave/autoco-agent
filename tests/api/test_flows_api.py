from __future__ import annotations

from collections.abc import Iterator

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


def test_node_types_lists_specs_and_schemas(api: TestClient) -> None:
    body = api.get("/api/node-types").json()
    assert {p["type"] for p in body["portTypes"]} == {
        "repo",
        "issue",
        "spec",
        "approval",
        "pr",
        "flow",
        "change",
        "feedback",
        "runner",
    }
    by_type = {n["type"]: n for n in body["nodeTypes"]}
    work = by_type["t.work"]
    assert work["inputs"] == [
        {"name": "in", "type": "issue", "title": "in", "required": True, "branch": False, "loopTarget": False}
    ]
    assert work["executesCommands"] is False and work["sandboxed"] is False
    assert work["source"] is False and work["runnerNeeds"] is None
    assert work["paramsSchema"]["type"] == "object"
    assert work["paramsSchema"]["additionalProperties"] is False
    assert set(work["paramsSchema"]["properties"]) == {"label", "mode", "seconds"}
    assert by_type["t.trigger"]["runInputsSchema"]["required"] == ["repo", "issue"]
    assert by_type["t.human"]["human"] is True


def test_flow_crud_with_versions(api: TestClient) -> None:
    created = api.post("/api/flows", json={"name": "  first  ", "graph": chain("t.work")})
    assert created.status_code == 201
    flow = created.json()
    assert flow["name"] == "first"
    assert flow["version"] == 1
    assert flow["validation"] == {"valid": True, "issues": []}
    assert flow["graph"]["edges"][0]["from"] == {"node": "n0", "port": "out"}

    listed = api.get("/api/flows").json()["flows"]
    assert [(f["id"], f["nodeCount"], f["valid"]) for f in listed] == [(flow["id"], 2, True)]

    updated = api.put(f"/api/flows/{flow['id']}", json={"name": "second", "graph": chain(), "version": 1})
    assert updated.status_code == 200
    assert updated.json()["version"] == 2

    stale = api.put(f"/api/flows/{flow['id']}", json={"name": "third", "graph": chain(), "version": 1})
    assert stale.status_code == 409
    assert stale.json()["error"] == {
        "code": "VERSION_CONFLICT",
        "message": "다른 곳에서 먼저 고쳤습니다. 다시 불러오세요",
        "currentVersion": 2,
    }

    assert api.delete(f"/api/flows/{flow['id']}").status_code == 204
    assert api.get(f"/api/flows/{flow['id']}").json()["error"]["code"] == "FLOW_NOT_FOUND"
    assert api.delete(f"/api/flows/{flow['id']}").status_code == 404


def test_invalid_graph_is_saved_as_draft_with_issues(api: TestClient) -> None:
    raw = chain("t.work")
    raw["edges"] = []
    flow = api.post("/api/flows", json={"name": "draft", "graph": raw}).json()
    assert flow["validation"]["valid"] is False
    codes = {i["code"] for i in flow["validation"]["issues"]}
    assert codes == {"MISSING_INPUT", "UNREACHABLE_NODE"}
    issue = flow["validation"]["issues"][0]
    assert set(issue) == {"code", "message", "nodeId", "edgeIndex", "port", "field", "reason"}


def test_validate_endpoint(api: TestClient) -> None:
    assert api.post("/api/flows/validate", json={"graph": chain("t.work")}).json() == {
        "valid": True,
        "issues": [],
    }
    body = api.post("/api/flows/validate", json={"graph": {"nodes": [], "edges": []}}).json()
    assert body["issues"][0]["code"] == "TRIGGER_MISSING"


def test_shape_errors_do_not_echo_values(api: TestClient) -> None:
    raw = chain("t.work")
    raw["nodes"][0]["id"] = "<script>alert(1)</script>"
    response = api.post("/api/flows", json={"name": "x", "graph": raw})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "INVALID_REQUEST"
    assert body["error"]["fields"] == ["graph.nodes.0.id"]
    assert "script" not in response.text


def test_name_is_required(api: TestClient) -> None:
    response = api.post("/api/flows", json={"name": "   "})
    assert response.status_code == 422
    assert response.json()["error"]["fields"] == ["name"]

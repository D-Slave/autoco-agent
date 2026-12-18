"""단계 블록 API(설계 docs/specs/2026-12-18-stage-blocks.md 3장): 단계 설정으로 저장·그래프 만들기·짐작."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.seed import EXAMPLE_NAME, EXAMPLE_V2_NAME
from tests.conftest import BASE_URL, login


@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), base_url=BASE_URL) as client:
        login(client, settings)
        yield client


@pytest.fixture
def seeded(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    from tests.conftest import PORT

    settings = Settings(
        data_dir=tmp_path_factory.mktemp("seeded") / "data", port=PORT, seed_example_flow=True
    )
    with TestClient(create_app(settings), base_url=BASE_URL) as client:
        login(client, settings)
        yield client


def node_ids(flow: dict[str, Any]) -> list[str]:
    return [n["id"] for n in flow["graph"]["nodes"]]


def test_compile_returns_graph_and_validation_without_saving(api: TestClient) -> None:
    body = api.post(
        "/api/flows/compile", json={"stages": {"implement": {"enabled": False}, "test": {"enabled": False}}}
    ).json()
    assert [n["id"] for n in body["graph"]["nodes"]] == [
        "trigger",
        "clone",
        "design-runner",
        "design",
        "design-approve",
        "pr",
    ]
    assert body["validation"] == {"valid": True, "issues": []}
    assert api.get("/api/flows").json()["flows"] == []
    # 끌 수 없는 조합은 요청 오류
    bad = api.post(
        "/api/flows/compile", json={"stages": {"implement": {"enabled": False}, "test": {"enabled": True}}}
    )
    assert bad.status_code == 422


def test_save_with_stages_builds_the_graph_and_graph_only_save_drops_them(api: TestClient) -> None:
    created = api.post(
        "/api/flows", json={"name": "블록", "stages": {"merge": {"enabled": False}}, "graph": {"nodes": []}}
    )
    assert created.status_code == 201
    flow = created.json()
    assert "implement" in node_ids(flow) and flow["validation"]["valid"] is True
    assert flow["stages"]["implement"]["review"] is True

    # 단계 설정으로 고치면 그래프를 다시 만든다
    updated = api.put(
        f"/api/flows/{flow['id']}",
        json={"name": "블록", "version": 1, "stages": {"implement": {"review": False}}},
    ).json()
    assert "review" not in node_ids(updated)
    assert updated["stages"]["implement"]["review"] is False

    # 그래프만 고쳐도 블록으로 읽히면 stages가 그대로 보이고, 아니면 null
    graph = updated["graph"]
    same = api.put(f"/api/flows/{flow['id']}", json={"name": "블록", "version": 2, "graph": graph}).json()
    assert same["stages"] == updated["stages"]
    graph["nodes"].append({**graph["nodes"][1], "id": "clone-2"})
    custom = api.put(f"/api/flows/{flow['id']}", json={"name": "블록", "version": 3, "graph": graph}).json()
    assert custom["stages"] is None


def test_examples_open_as_stages(seeded: TestClient) -> None:
    flows = {f["name"]: f["id"] for f in seeded.get("/api/flows").json()["flows"]}
    first = seeded.get(f"/api/flows/{flows[EXAMPLE_NAME]}").json()
    assert first["stages"]["implement"]["enabled"] is False and first["stages"]["pr"]["enabled"] is True
    second = seeded.get(f"/api/flows/{flows[EXAMPLE_V2_NAME]}").json()
    assert second["stages"]["test"]["enabled"] is True
    # 저장하면 노드 id가 단계 규칙으로 바뀐다(그래프 모양은 같다)
    saved = seeded.put(
        f"/api/flows/{second['id']}",
        json={"name": second["name"], "version": second["version"], "stages": second["stages"]},
    ).json()
    assert "design-approve" in node_ids(saved) and saved["validation"]["valid"] is True


def test_infer_returns_stages_and_node_roles(seeded: TestClient) -> None:
    flows = {f["name"]: f["id"] for f in seeded.get("/api/flows").json()["flows"]}
    graph = seeded.get(f"/api/flows/{flows[EXAMPLE_NAME]}").json()["graph"]
    body = seeded.post("/api/flows/infer", json={"graph": graph}).json()
    assert body["stages"]["implement"]["enabled"] is False
    # 예제의 승인 노드 id(approve) → 단계 설정의 id(design-approve)
    assert body["roles"]["approve"] == "design-approve"
    graph["nodes"].append({**graph["nodes"][1], "id": "clone-2"})
    assert seeded.post("/api/flows/infer", json={"graph": graph}).json() == {"stages": None, "roles": {}}

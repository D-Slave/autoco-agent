"""스킬 노드 `skill.attach`(설계 P4 2장): 실행기 줄에 끼운 스킬을 AI 작업 노드가 붙여 돈다.

- 줄 모으기: 실행기 쪽부터 차례로, 같은 스킬은 한 번, 노드 하나에 8개까지.
- 저장 때: 그 단계에 쓸 수 없는 스킬이면 그 스킬 노드에서 나가는 줄을 빨갛게(`SKILL_UNAVAILABLE`, 이유).
- 실행 때: 실행을 만들 때 줄의 스킬을 사본으로 고정하고, 시스템 프롬프트에 붙는다.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.core.graph import Graph
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import NodeDefinition, NodeRegistry, NodeSpec, Succeeded
from autoco_agent.core.skill_chain import runner_chain
from autoco_agent.core.validation import IssueCode, validate_graph
from autoco_agent.nodes import build_registry, skill_attach
from autoco_agent.runtime.skill_apply import freeze_skills, skill_lookup
from tests.conftest import BASE_URL, login
from tests.fakes.world import World, make_world
from tests.test_design_page import _skill
from tests.test_example_flow import step, wait_status
from tests.test_runner_node import _edge, _node


def chain_graph(*skill_lists: list[str], implement: bool = False) -> dict[str, Any]:
    """수동 시작 → 가져오기 → [실행기 → 스킬… → AI 설계 v5] → 승인 → 설계 PR. `implement`면 같은 줄에 구현 v3도."""
    nodes = [
        _node("trigger", "trigger.manual", defaultRepo="octo/hello"),
        _node("clone", "github.clone"),
        _node("runner", "runner.select", runner="claude", model=""),
        _node("design", "ai.design", 5),
        _node("approve", "human.approval", 2),
        _node("pr", "github.pr", 2),
    ]
    edges = [
        _edge("trigger", "issue", "clone", "issue"),
        _edge("trigger", "issue", "design", "issue"),
        _edge("clone", "repo", "design", "repo"),
        _edge("design", "spec", "approve", "spec"),
        _edge("clone", "repo", "pr", "repo"),
        _edge("design", "spec", "pr", "spec"),
        _edge("approve", "approved", "pr", "approval"),
    ]
    previous = "runner"
    for index, skills in enumerate(skill_lists, start=1):
        nodes.append(_node(f"skill-{index}", "skill.attach", skills=skills))
        edges.append(_edge(previous, "runner", f"skill-{index}", "runner"))
        previous = f"skill-{index}"
    edges.append(_edge(previous, "runner", "design", "runner"))
    if implement:
        nodes.append(_node("implement", "ai.implement", 3))
        edges += [
            _edge("clone", "repo", "implement", "repo"),
            _edge("design", "spec", "implement", "spec"),
            _edge(previous, "runner", "implement", "runner"),
        ]
    return {"nodes": nodes, "edges": edges}


def _issues(
    graph: dict[str, Any], db: Any = None
) -> list[tuple[IssueCode, str | None, int | None, str | None]]:
    lookup = skill_lookup(db) if db is not None else None
    found = validate_graph(Graph.model_validate(graph), build_registry(), lookup)
    return [(i.code, i.node_id, i.edge_index, i.reason) for i in found]


def _edge_index(graph: dict[str, Any], source: str, target: str) -> int:
    return next(
        i for i, e in enumerate(graph["edges"]) if e["from"]["node"] == source and e["to"]["node"] == target
    )


# 줄 모으기 ----------------------------------------------------------------------------------------
def test_chain_collects_from_runner_side_first_and_once() -> None:
    a, b = "a" * 32, "b" * 32
    graph = Graph.model_validate(chain_graph([a], [b], [a]))
    registry = build_registry()
    chain = runner_chain(graph, "design", lambda n: registry.get(n.type, n.type_version))
    assert [s.skill_id for s in chain.skills] == [a, b, a]
    assert chain.skill_ids() == [a, b]
    assert chain.runner_node is not None and chain.runner_node.id == "runner"
    assert chain.input_edge == _edge_index(chain_graph([a], [b], [a]), "skill-3", "design")


def test_chain_graph_is_valid_without_lookup() -> None:
    assert _issues(chain_graph(["a" * 32], ["b" * 32])) == []


def test_skill_node_needs_exactly_one_skill() -> None:
    issues = _issues(chain_graph([]))
    assert (IssueCode.INVALID_PARAMS, "skill-1", None, None) in issues


def test_too_many_skills_on_one_node() -> None:
    graph = chain_graph(*([f"{i:032x}"] for i in range(9)))
    assert _issues(graph) == [
        (IssueCode.TOO_MANY_SKILLS, "design", _edge_index(graph, "skill-9", "design"), None)
    ]


def test_capability_check_looks_through_skill_nodes(monkeypatch: pytest.MonkeyPatch) -> None:
    from autoco_agent.runtime import runners

    monkeypatch.setitem(runners.RUNNERS, "claude", replace(runners.RUNNERS["claude"], readonly=False))
    graph = chain_graph(["a" * 32])
    assert _issues(graph) == [
        (IssueCode.RUNNER_INCAPABLE, "design", _edge_index(graph, "skill-1", "design"), None)
    ]


def test_registry_refuses_bad_relay_and_chain_specs() -> None:
    registry = NodeRegistry()
    spec = replace(
        skill_attach.DEFINITION.spec,
        inputs=(*skill_attach.DEFINITION.spec.inputs, Port("x", PortType.ISSUE, "x")),
    )
    with pytest.raises(ValueError, match="skill relay"):
        registry.register(NodeDefinition(spec, skill_attach.execute))
    bad: NodeSpec = replace(spec, type="t.x", inputs=(), skill_relay=False, skills_from_runner=True)
    with pytest.raises(ValueError, match="skills_from_runner"):
        registry.register(NodeDefinition(bad, skill_attach.execute))


# 실행·저장(API) ----------------------------------------------------------------------------------
@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, settings)


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def _db(api: TestClient) -> Any:
    return api.app.state.services.db  # type: ignore[attr-defined]


def test_unusable_skill_marks_the_line_out_of_its_node(api: TestClient) -> None:
    db = _db(api)
    design_only = _skill(db, "design-only", "UPLOAD", ["design"])
    review_only = _skill(db, "review-only", "UPLOAD", ["review"])
    graph = chain_graph([design_only], [review_only])
    assert _issues(graph, db) == [
        (IssueCode.SKILL_UNAVAILABLE, "design", _edge_index(graph, "skill-2", "design"), "STAGE")
    ]
    missing = chain_graph(["f" * 32])
    assert _issues(missing, db) == [
        (IssueCode.SKILL_UNAVAILABLE, "design", _edge_index(missing, "skill-1", "design"), "MISSING")
    ]
    # 저장 응답에도 이유가 실린다
    saved = api.post("/api/flows", json={"name": "스킬 줄", "graph": graph}).json()
    (issue,) = saved["validation"]["issues"]
    assert (issue["code"], issue["nodeId"], issue["reason"]) == ("SKILL_UNAVAILABLE", "design", "STAGE")


def test_shared_line_is_red_only_for_the_stage_that_cannot_use_it(api: TestClient) -> None:
    db = _db(api)
    external = _skill(db, "ext", "GITHUB", ["design", "implement"])  # 구현 단계 신뢰 없음
    graph = chain_graph([external], implement=True)
    line = _edge_index(graph, "skill-1", "implement")
    assert _issues(graph, db) == [(IssueCode.SKILL_UNAVAILABLE, "implement", line, "UNTRUSTED")]
    trusted = _skill(db, "trusted", "GITHUB", ["design", "implement"], trusted=["implement"])
    assert _issues(chain_graph([trusted], implement=True), db) == []


def test_run_freezes_line_skills_and_design_gets_them(api: TestClient, world: World) -> None:
    db = _db(api)
    first = _skill(db, "first", "UPLOAD", ["design"])
    second = _skill(db, "second", "UPLOAD", ["design"])
    graph = chain_graph([first], [second], [first])
    frozen = freeze_skills(db, build_registry(), Graph.model_validate(graph))
    assert [s.name for s in frozen["design"]] == ["first", "second"]
    created = api.post("/api/flows", json={"name": "스킬 줄", "graph": graph}).json()
    assert created["validation"]["valid"] is True, created["validation"]
    run = api.post(f"/api/flows/{created['id']}/runs", json={"inputs": {"issue": 1}}).json()
    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED")
    assert waiting["status"] == "WAITING_HUMAN", json.dumps(waiting["steps"], ensure_ascii=False)[:2000]
    assert step(waiting, "skill-2")["outputs"]["runner"]["skills"] == [first, second]
    assert step(waiting, "skill-3")["outputs"]["runner"]["skills"] == [first, second]
    (call,) = world.calls("claude")
    system_prompt = (call / "system-prompt").read_text()
    assert system_prompt.index("## 추가 지침: first") < system_prompt.index("## 추가 지침: second")
    assert system_prompt.count("## 추가 지침: first") == 1


def test_run_refuses_unusable_line_skill(api: TestClient) -> None:
    db = _db(api)
    review_only = _skill(db, "review-only", "UPLOAD", ["review"])
    created = api.post("/api/flows", json={"name": "스킬 줄", "graph": chain_graph([review_only])}).json()
    response = api.post(f"/api/flows/{created['id']}/runs", json={"inputs": {"issue": 1}})
    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "FLOW_INVALID"
    assert [(i["code"], i["reason"]) for i in body["issues"]] == [("SKILL_UNAVAILABLE", "STAGE")]


def test_export_and_import_match_skill_nodes_by_name(api: TestClient) -> None:
    db = _db(api)
    mine = _skill(db, "doc-style", "UPLOAD", ["design"])
    created = api.post("/api/flows", json={"name": "스킬 줄", "graph": chain_graph([mine])}).json()
    exported = api.get(f"/api/flows/{created['id']}/export").json()
    node = next(n for n in exported["graph"]["nodes"] if n["id"] == "skill-1")
    assert node["params"] == {"skills": []}  # 내 스킬 id는 파일에 넣지 않는다
    assert exported["skills"] == {"skill-1": [{"name": "doc-style", "sourceKind": "UPLOAD"}]}
    imported = api.post("/api/flows/import", content=json.dumps(exported)).json()
    again = next(n for n in imported["flow"]["graph"]["nodes"] if n["id"] == "skill-1")
    assert again["params"] == {"skills": [mine]}
    assert imported["unmatchedSkills"] == []


async def test_skill_node_appends_to_the_runner_value() -> None:
    class Ctx:
        def __init__(self) -> None:
            self.logs: list[str] = []

        def log(self, _stream: str, text: str) -> None:
            self.logs.append(text)

    ctx = Ctx()
    params = skill_attach.Params(skills=["b" * 32])
    value = {"runner": {"runner": "codex", "model": "m1", "skills": ["a" * 32]}}
    result = await skill_attach.execute(ctx, params, value)  # type: ignore[arg-type]
    assert result == Succeeded({"runner": {"runner": "codex", "model": "m1", "skills": ["a" * 32, "b" * 32]}})
    again = await skill_attach.execute(ctx, skill_attach.Params(skills=["a" * 32]), value)  # type: ignore[arg-type]
    assert again == Succeeded({"runner": {"runner": "codex", "model": "m1", "skills": ["a" * 32]}})

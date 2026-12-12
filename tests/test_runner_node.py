"""실행기 노드 `runner.select`와 실행기 입력을 받는 AI 작업 노드(설계 P3 3장).

- 저장 때: 실행기 노드는 입력이 없어도 닿을 수 있고, AI 작업 노드의 실행기 입력은 필수이고, 능력이 맞지 않으면 막는다.
- 실행 때: 실행기 노드가 설치·로그인·버전을 보고 `{runner, model}`을 내면 AI 작업이 그 실행기·모델로 돈다.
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
from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.graph import Graph
from autoco_agent.core.registry import Failed, Succeeded
from autoco_agent.core.validation import IssueCode, validate_graph
from autoco_agent.nodes import build_registry, runner_select
from autoco_agent.runtime import runners
from autoco_agent.runtime.context import StepContext
from tests.conftest import BASE_URL, login
from tests.fakes.world import World, args_of, make_world
from tests.test_example_flow import example_flow, step, wait_status


def _node(node_id: str, node_type: str, version: int = 1, **params: Any) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": node_type,
        "typeVersion": version,
        "params": params,
        "position": {"x": 0, "y": 0},
    }


def _edge(source: str, out: str, target: str, port: str) -> dict[str, Any]:
    return {"from": {"node": source, "port": out}, "to": {"node": target, "port": port}}


def runner_graph(runner: str = "claude", model: str = "") -> dict[str, Any]:
    """수동 시작 → 레포 가져오기 → AI 설계(v4, 실행기 노드) → 사람 승인 → 설계 PR."""
    return {
        "nodes": [
            _node("trigger", "trigger.manual", defaultRepo="octo/hello"),
            _node("clone", "github.clone"),
            _node("runner", "runner.select", runner=runner, model=model),
            _node("design", "ai.design", 4),
            _node("approve", "human.approval", 2),
            _node("pr", "github.pr", 2),
        ],
        "edges": [
            _edge("trigger", "issue", "clone", "issue"),
            _edge("trigger", "issue", "design", "issue"),
            _edge("clone", "repo", "design", "repo"),
            _edge("runner", "runner", "design", "runner"),
            _edge("design", "spec", "approve", "spec"),
            _edge("clone", "repo", "pr", "repo"),
            _edge("design", "spec", "pr", "spec"),
            _edge("approve", "approved", "pr", "approval"),
        ],
    }


def codes(graph: dict[str, Any]) -> list[tuple[IssueCode, str | None]]:
    issues = validate_graph(Graph.model_validate(graph), build_registry())
    return [(i.code, i.node_id) for i in issues]


# 저장 때 ------------------------------------------------------------------------------------------
def test_runner_graph_is_valid() -> None:
    assert codes(runner_graph()) == []


def test_runner_input_is_required() -> None:
    graph = runner_graph()
    graph["edges"] = [e for e in graph["edges"] if e["to"] != {"node": "design", "port": "runner"}]
    assert codes(graph) == [(IssueCode.MISSING_INPUT, "design")]


def test_runner_node_without_inputs_is_reachable_but_others_are_not() -> None:
    graph = runner_graph()
    graph["nodes"].append(_node("lonely", "github.clone"))
    graph["nodes"].append(_node("spare", "runner.select"))  # 이어지지 않은 실행기 노드는 막지 않는다
    graph["edges"].append(_edge("spare", "runner", "lonely", "issue"))  # 타입이 달라 막힌다
    assert (IssueCode.PORT_TYPE_MISMATCH, "lonely") in codes(graph)


def test_incapable_runner_is_refused_per_edge(monkeypatch: pytest.MonkeyPatch) -> None:
    no_readonly = replace(runners.RUNNERS["codex"], readonly=False)
    monkeypatch.setitem(runners.RUNNERS, "codex", no_readonly)
    graph = runner_graph(runner="codex")
    edge_index = graph["edges"].index(_edge("runner", "runner", "design", "runner"))
    issues = validate_graph(Graph.model_validate(graph), build_registry())
    assert [(i.code, i.node_id, i.edge_index) for i in issues] == [
        (IssueCode.RUNNER_INCAPABLE, "design", edge_index)
    ]
    # 구현은 샌드박스 쓰기만 보므로 같은 실행기를 받는다
    graph["nodes"].append(_node("implement", "ai.implement", 2))
    graph["edges"] += [
        _edge("clone", "repo", "implement", "repo"),
        _edge("design", "spec", "implement", "spec"),
        _edge("runner", "runner", "implement", "runner"),
    ]
    assert [i.node_id for i in validate_graph(Graph.model_validate(graph), build_registry())] == ["design"]


def test_bad_runner_param_is_a_param_issue_not_a_capability_issue() -> None:
    graph = runner_graph()
    graph["nodes"][2]["params"]["runner"] = "nope"
    assert codes(graph) == [(IssueCode.INVALID_PARAMS, "runner")]


def test_old_versions_still_validate() -> None:
    graph = runner_graph()
    graph["nodes"] = [n for n in graph["nodes"] if n["id"] != "runner"]
    graph["edges"] = [e for e in graph["edges"] if e["from"]["node"] != "runner"]
    graph["nodes"][2] = _node("design", "ai.design", 3, runner="codex", model="m")
    assert codes(graph) == []


# 실행기 노드 실행 -------------------------------------------------------------------------------------
def _fake_cli(folder: Path, name: str, body: str) -> None:
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def _ctx(settings: Settings, tmp_path: Path, logs: list[str]) -> StepContext:
    return StepContext(
        settings=settings,
        run_id="r" * 32,
        step_id="s" * 32,
        node_id="runner",
        work_dir=tmp_path,
        run_inputs={},
        permissions=frozenset(),
        _sink=lambda _stream, text, *_rest: logs.append(text),
    )


async def _select(settings: Settings, tmp_path: Path, runner: str, model: str = "") -> tuple[Any, list[str]]:
    logs: list[str] = []
    params = runner_select.Params(runner=runner, model=model)  # type: ignore[arg-type]
    result = await runner_select.execute(_ctx(settings, tmp_path, logs), params, {})
    return result, logs


async def test_runner_node_outputs_choice(settings: Settings, tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    _fake_cli(
        bin_dir,
        "claude",
        'case "$1" in --version) echo "2.1.300 (Claude Code)";; auth) echo \'{"loggedIn": true}\';; esac\n',
    )
    result, logs = await _select(replace(settings, child_path=str(bin_dir)), tmp_path, "claude", "sonnet")
    assert result == Succeeded({"runner": {"runner": "claude", "model": "sonnet", "skills": []}})
    assert any("2.1.300" in line and "sonnet" in line for line in logs)


@pytest.mark.parametrize(
    ("script", "code"),
    [
        (None, StepErrorCode.MODEL_NOT_CONFIGURED),
        (
            'case "$1" in --version) echo "2.1.100";; auth) echo \'{"loggedIn": true}\';; esac\n',
            StepErrorCode.CLAUDE_TOO_OLD,
        ),
        (
            'case "$1" in --version) echo "2.1.300";; auth) echo \'{"loggedIn": false}\';; esac\n',
            StepErrorCode.MODEL_AUTH_FAILED,
        ),
    ],
)
async def test_runner_node_fails_early(
    settings: Settings, tmp_path: Path, script: str | None, code: StepErrorCode
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if script is not None:
        _fake_cli(bin_dir, "claude", script)
    result, _ = await _select(replace(settings, child_path=str(bin_dir)), tmp_path, "claude")
    assert isinstance(result, Failed) and result.code == code


async def test_codex_logged_out(settings: Settings, tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    _fake_cli(bin_dir, "codex", 'case "$1" in --version) echo "codex-cli 1.0";; login) exit 1;; esac\n')
    result, _ = await _select(replace(settings, child_path=str(bin_dir)), tmp_path, "codex")
    assert isinstance(result, Failed) and result.code == StepErrorCode.MODEL_AUTH_FAILED


# 끝까지 ---------------------------------------------------------------------------------------------
@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, replace(settings, seed_example_flow=True))


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def test_design_uses_runner_node_choice(api: TestClient, world: World) -> None:
    created = api.post("/api/flows", json={"name": "실행기 흐름", "graph": runner_graph(model="sonnet")})
    assert created.status_code == 201 and created.json()["validation"]["valid"] is True, created.text
    run = api.post(f"/api/flows/{created.json()['id']}/runs", json={"inputs": {"issue": 1}}).json()
    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED")
    assert waiting["status"] == "WAITING_HUMAN", json.dumps(waiting["steps"], ensure_ascii=False)[:2000]
    assert step(waiting, "runner")["outputs"] == {
        "runner": {"runner": "claude", "model": "sonnet", "skills": []}
    }
    assert step(waiting, "design")["outputs"]["spec"]["runner"] == "claude"
    usage = step(waiting, "design")["usage"]
    assert (usage["runner"], usage["model"]) == ("claude", "sonnet")  # 사용량 화면의 실행기·모델별 표에 쓴다
    (call,) = world.calls("claude")
    args = args_of(call)
    assert args[args.index("--model") + 1] == "sonnet"


def test_design_page_copy_drops_runner_edge(api: TestClient, world: World) -> None:
    created = api.post(
        "/api/flows", json={"name": "실행기 흐름", "graph": runner_graph(model="sonnet")}
    ).json()
    started = api.post(
        "/api/design/runs",
        json={"flowId": created["id"], "repo": "octo/hello", "issue": 1, "design": {"model": "opus"}},
    )
    assert started.status_code == 201, started.text
    waiting = wait_status(api, started.json()["id"], "WAITING_HUMAN", "FAILED")
    assert waiting["status"] == "WAITING_HUMAN", json.dumps(waiting["steps"], ensure_ascii=False)[:2000]
    assert step(waiting, "design")["typeVersion"] == 3
    (call,) = world.calls("claude")
    args = args_of(call)
    assert args[args.index("--model") + 1] == "opus"  # 설계 페이지가 고른 모델(실행기 노드가 아니라)


def test_example_flows_still_valid(api: TestClient) -> None:
    for flow in api.get("/api/flows").json()["flows"]:
        assert example_flow(api, flow["name"])["valid"] is True


@pytest.mark.parametrize(
    ("module", "params"),
    [
        ("ai_design", {}),
        ("ai_implement", {}),
        ("ai_review", {}),
    ],
)
async def test_new_versions_need_a_runner_input(module: str, params: dict[str, Any]) -> None:
    import importlib

    node = importlib.import_module(f"autoco_agent.nodes.{module}")
    definition = node.DEFINITION
    assert definition.spec.input("runner") is not None and definition.spec.input("runner").required
    model = definition.spec.params_model.model_validate(params)
    for bad in (None, {"runner": "nope"}, {"runner": "claude", "model": "a b"}):
        result = await definition.execute(None, model, {"runner": bad})
        assert result == Failed(StepErrorCode.INVALID_INPUT, "실행기 입력이 올바르지 않습니다")

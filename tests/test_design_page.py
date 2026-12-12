"""설계 페이지(적용): ai.design v2 스킬 고정·프롬프트 합치기, 새 설계·설계 기록·기본값 API, github.pr 문서 경로, v1 호환.

가짜 claude·gh와 로컬 bare 원격만 쓴다. 실제 Claude·GitHub는 부르지 않는다.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.registry import Failed, NodeDefinition, NodeRegistry
from autoco_agent.core.skills import BUILTIN_DESIGN_ID, FINAL_RULES, SkillFile, parse_skill
from autoco_agent.db import runs as runs_repo
from autoco_agent.db import skills as skills_repo
from autoco_agent.nodes import ai_design, build_registry
from autoco_agent.nodes.github_pr import check_doc_path, render_doc_path
from autoco_agent.runtime.skill_apply import SkillUnavailable, freeze_skills
from autoco_agent.seed import example_graph
from tests.conftest import BASE_URL, login
from tests.fakes.world import World, args_of, make_world
from tests.test_example_flow import example_flow, without_runner


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, replace(settings, seed_example_flow=True))


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def wait_status(api: TestClient, run_id: str, *wanted: str, timeout: float = 20) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    run: dict[str, Any] = {}
    while time.monotonic() < deadline:
        run = api.get(f"/api/runs/{run_id}").json()
        if run["status"] in wanted:
            return run
        time.sleep(0.05)
    raise AssertionError(json.dumps(run, ensure_ascii=False)[:3000])


def step(run: dict[str, Any], node_id: str) -> dict[str, Any]:
    found: dict[str, Any] = next(s for s in run["steps"] if s["nodeId"] == node_id)
    return found


def example_flow_id(api: TestClient) -> str:
    flow_id: str = example_flow(api)["id"]
    return flow_id


def upload(api: TestClient, name: str, body: str, stages: list[str] | None = None) -> dict[str, Any]:
    files = [
        {"path": f"{name}/SKILL.md", "content": body},
        {"path": f"{name}/refs/note.md", "content": f"{name} 참고"},
    ]
    response = api.post("/api/skills/upload", json={"files": files, "stages": stages or ["design"]})
    assert response.status_code == 201, response.text
    skill: dict[str, Any] = response.json()["skill"]
    return skill


def error(response: Any) -> dict[str, Any]:
    body: dict[str, Any] = response.json()["error"]
    return body


# 새 설계 끝까지 ---------------------------------------------------------------------------------------
def test_design_run_with_two_skills_end_to_end(api: TestClient, world: World) -> None:
    first = upload(api, "api-rules", "# API 규칙\n\nAPI는 REST로 설계한다. 첫째 스킬 본문\n")
    second = upload(api, "doc-style", "# 문서 스타일\n\n짧게 쓴다. 둘째 스킬 본문\n")
    settings = api.put(
        "/api/design/settings",
        json={
            "version": 0,
            "language": "ko",
            "docPath": "docs/specs/{date}-issue-{number}.md",
            "runner": "claude",
        },
    )
    assert settings.status_code == 200, settings.text
    assert settings.json()["version"] == 1

    created = api.post(
        "/api/design/runs",
        json={
            "flowId": example_flow_id(api),
            "repo": "octo/hello",
            "issue": 1,
            "design": {"skills": [second["id"], first["id"]], "extraInstructions": "범위는 README만"},
        },
    )
    assert created.status_code == 201, created.text
    run = created.json()
    design_node = next(n for n in run["graph"]["nodes"] if n["id"] == "design")
    assert design_node["typeVersion"] == 3 and design_node["params"]["skills"] == [second["id"], first["id"]]
    pr_node = next(n for n in run["graph"]["nodes"] if n["id"] == "pr")
    assert pr_node["params"]["docPath"] == "docs/specs/{date}-issue-{number}.md"

    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED")
    assert waiting["status"] == "WAITING_HUMAN", json.dumps(waiting["steps"], ensure_ascii=False)
    (call,) = world.calls("claude")
    system_prompt = (call / "system-prompt").read_text()
    assert system_prompt.startswith("---\nname: autoco-agent-design")
    positions = [
        system_prompt.index(t)
        for t in ("둘째 스킬 본문", "doc-style 참고", "첫째 스킬 본문", "api-rules 참고")
    ]
    assert positions == sorted(positions)
    assert "## 추가 지침: doc-style (출처: 내 파일)" in system_prompt
    assert system_prompt.rstrip().endswith(FINAL_RULES.rstrip())
    stdin = (call / "stdin").read_text()
    assert "한국어로 쓰세요" in stdin and "범위는 README만" in stdin

    # 로그에는 이름·해시만(내용 없음)
    services = api.app.state.services  # type: ignore[attr-defined]
    logs = [
        json.loads(r.data_json)
        for r in runs_repo.events_after(services.db, run["id"], 0, 10_000)
        if r.kind == "log"
    ]
    skill_log = next(entry["text"] for entry in logs if "추가 스킬" in entry["text"])
    assert "doc-style(" in skill_log and second["contentHash"][:12] in skill_log
    assert not any("스킬 본문" in entry["text"] for entry in logs)

    approve_id = step(waiting, "approve")["id"]
    api.post(f"/api/runs/{run['id']}/steps/{approve_id}/approve", json={})
    done = wait_status(api, run["id"], "SUCCEEDED", "FAILED")
    assert done["status"] == "SUCCEEDED", json.dumps(done["steps"], ensure_ascii=False)
    branch = step(done, "pr")["outputs"]["pr"]["branch"]
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    document = world.git("show", f"{branch}:docs/specs/{today}-issue-1.md")
    assert document.startswith("# 덧셈 함수 문서화")

    # 설계 기록: 제목·쓴 스킬·PR 링크·같은 설정으로 다시 할 값. 지운 스킬은 available false
    assert api.delete(f"/api/skills/{first['id']}").status_code == 204
    (record,) = api.get("/api/design/runs").json()["runs"]
    assert record["id"] == run["id"] and record["designTitle"] == "덧셈 함수 문서화"
    assert record["prUrl"] == "https://github.com/octo/hello/pull/7"
    assert [(s["name"], s["available"]) for s in record["skills"]] == [
        ("doc-style", True),
        ("api-rules", False),
    ]
    assert record["design"] == {
        "flowId": run["flowId"],
        "runner": "claude",
        "model": "",
        "skills": [second["id"], first["id"]],
        "language": "ko",
        "extraInstructions": "범위는 README만",
    }


def test_v1_flow_still_runs(api: TestClient, world: World) -> None:
    graph = without_runner(example_graph().to_json(), design_version=1)
    for node in graph["nodes"]:
        node["typeVersion"] = 1
    flow = api.post("/api/flows", json={"name": "옛 흐름", "graph": graph}).json()
    assert flow["validation"]["valid"] is True
    run = api.post(
        f"/api/flows/{flow['id']}/runs", json={"inputs": {"repo": "octo/hello", "issue": 1}}
    ).json()
    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED")
    assert waiting["status"] == "WAITING_HUMAN"
    (call,) = world.calls("claude")
    assert "## 추가 지침" not in (call / "system-prompt").read_text()
    api.post(f"/api/runs/{run['id']}/steps/{step(waiting, 'approve')['id']}/approve", json={})
    done = wait_status(api, run["id"], "SUCCEEDED", "FAILED")
    assert done["status"] == "SUCCEEDED"
    branch = step(done, "pr")["outputs"]["pr"]["branch"]
    assert world.git("show", f"{branch}:docs/agent/issue-1.md").startswith("# 덧셈 함수 문서화")
    assert api.get("/api/design/runs").json()["runs"][0]["design"]["skills"] == []


def test_node_types_expose_skill_picker_and_versions(api: TestClient) -> None:
    types = {(n["type"], n["typeVersion"]): n for n in api.get("/api/node-types").json()["nodeTypes"]}
    design = types[("ai.design", 3)]
    assert (design["skillStage"], design["deprecated"]) == ("design", True)
    assert [p["name"] for p in design["inputs"]] == ["issue", "repo", "feedback"]
    v4 = types[("ai.design", 4)]
    assert (v4["skillStage"], v4["deprecated"]) == ("design", True)
    assert [p["name"] for p in v4["inputs"]] == ["issue", "repo", "runner", "feedback"]
    latest = types[("ai.design", 5)]
    assert (latest["skillStage"], latest["deprecated"], latest["skillsFromRunner"]) == ("design", False, True)
    assert [p["name"] for p in latest["inputs"]] == ["issue", "repo", "runner", "feedback"]
    assert "skills" not in latest["paramsSchema"]["properties"]
    assert types[("ai.design", 2)]["deprecated"] is True
    assert [p["name"] for p in types[("ai.design", 2)]["inputs"]] == ["issue", "repo"]
    skills = design["paramsSchema"]["properties"]["skills"]
    assert (skills["type"], skills["x-widget"], skills["x-skill-stage"], skills["maxItems"]) == (
        "array",
        "skill-picker",
        "design",
        8,
    )
    assert types[("ai.design", 1)]["deprecated"] is True
    assert "skills" not in types[("ai.design", 1)]["paramsSchema"]["properties"]
    assert "docPath" in types[("github.pr", 2)]["paramsSchema"]["properties"]
    assert types[("github.pr", 1)]["deprecated"] is True


# 쓸 수 없는 스킬 ------------------------------------------------------------------------------------------
def test_skill_unavailable_blocks_run(api: TestClient) -> None:
    flow_id = example_flow_id(api)
    disabled = upload(api, "off", "# 꺼짐\n\n본문\n")
    api.patch(f"/api/skills/{disabled['id']}", json={"version": 1, "enabled": False})
    other_stage = upload(api, "impl", "# 구현용\n\n본문\n", stages=["implement"])
    cases = [(disabled["id"], "DISABLED"), (other_stage["id"], "STAGE"), ("e" * 32, "MISSING")]
    for skill_id, reason in cases:
        response = api.post(
            "/api/design/runs",
            json={
                "flowId": flow_id,
                "repo": "octo/hello",
                "issue": 1,
                "design": {"skills": [BUILTIN_DESIGN_ID, skill_id]},
            },
        )
        assert response.status_code == 422, response.text
        assert (
            error(response)["code"],
            error(response)["nodeId"],
            error(response)["index"],
            error(response)["reason"],
        ) == (
            "SKILL_UNAVAILABLE",
            "design",
            1,
            reason,
        )
    # 흐름 실행 경로도 같은 검사(속성에서 스킬을 고르는 옛 버전 v4)
    flow = api.get(f"/api/flows/{flow_id}").json()
    for node in flow["graph"]["nodes"]:
        if node["id"] == "design":
            node["typeVersion"] = 4
            node["params"]["skills"] = [disabled["id"]]
    api.put(
        f"/api/flows/{flow_id}",
        json={"name": flow["name"], "graph": flow["graph"], "version": flow["version"]},
    )
    response = api.post(f"/api/flows/{flow_id}/runs", json={"inputs": {"repo": "octo/hello", "issue": 1}})
    assert (response.status_code, error(response)["code"]) == (422, "SKILL_UNAVAILABLE")
    assert api.get("/api/runs").json()["runs"] == []


def test_design_request_errors(api: TestClient) -> None:
    flow_id = example_flow_id(api)
    no_design = api.post("/api/flows", json={"name": "설계 없음", "graph": {"nodes": [], "edges": []}}).json()
    response = api.post(
        "/api/design/runs", json={"flowId": no_design["id"], "repo": "octo/hello", "issue": 1}
    )
    assert (response.status_code, error(response)["code"]) == (422, "DESIGN_FLOW_INVALID")
    response = api.post("/api/design/runs", json={"repo": "octo/hello", "issue": 1})
    assert error(response)["code"] == "DESIGN_FLOW_INVALID"  # 흐름도 기본값도 없음
    response = api.post("/api/design/runs", json={"flowId": "a" * 32, "repo": "octo/hello", "issue": 1})
    assert error(response)["code"] == "FLOW_NOT_FOUND"
    bad = api.post(
        "/api/design/runs",
        json={
            "flowId": flow_id,
            "repo": "octo/hello",
            "issue": 1,
            "design": {"model": "bad model!", "skills": ["x"]},
        },
    )
    assert (bad.status_code, error(bad)["code"]) == (422, "INVALID_REQUEST")
    assert set(error(bad)["fields"]) == {"design.model", "design.skills.0"}
    inputs = api.post("/api/design/runs", json={"flowId": flow_id, "repo": "bad", "issue": 0})
    assert error(inputs)["code"] == "INVALID_RUN_INPUTS"


def test_design_settings(api: TestClient) -> None:
    initial = api.get("/api/design/settings").json()
    assert initial == {
        "flowId": None,
        "runner": "claude",
        "model": "",
        "skills": [],
        "language": "auto",
        "docPath": "docs/agent/issue-{number}.md",
        "version": 0,
    }
    flow_id = example_flow_id(api)
    saved = api.put("/api/design/settings", json={**initial, "flowId": flow_id, "runner": "codex"})
    assert saved.status_code == 200 and saved.json()["version"] == 1
    assert api.get("/api/design/settings").json()["flowId"] == flow_id
    stale = api.put("/api/design/settings", json={**initial, "version": 0})
    assert (stale.status_code, error(stale)["code"], error(stale)["currentVersion"]) == (
        409,
        "VERSION_CONFLICT",
        1,
    )
    for doc_path in ("/abs.md", "docs/../x.md", "docs/{user}.md", "docs/x.txt", ".github/x.md"):
        response = api.put("/api/design/settings", json={**initial, "version": 1, "docPath": doc_path})
        assert response.status_code == 422, doc_path
        assert doc_path not in response.text
    missing_flow = api.put("/api/design/settings", json={**initial, "version": 1, "flowId": "b" * 32})
    assert error(missing_flow)["fields"] == ["flowId"]


def test_doc_path_template() -> None:
    assert check_doc_path("docs/specs/{date}-issue-{number}.md") == "docs/specs/{date}-issue-{number}.md"
    day = datetime(2026, 12, 6, tzinfo=UTC)
    assert render_doc_path("docs/{date}/{number}.md", 12, day) == "docs/2026-12-06/12.md"
    for bad in ("docs/{number}", "a//b.md", "./x.md", "x/{date.md", "docs/ x.md"):
        with pytest.raises(ValueError):
            check_doc_path(bad)


# 고정·신뢰(단위) ---------------------------------------------------------------------------------------------
def _skill(db: Any, name: str, kind: str, stages: list[str], trusted: list[str] | None = None) -> str:
    parsed = parse_skill([SkillFile("SKILL.md", f"# {name}\n\n{name} 본문 v1\n")], name)
    row = skills_repo.create_skill(
        db, parsed, source_kind=kind, source={}, source_key=None, license=None, stages=stages
    )
    if trusted:
        skills_repo.patch_skill(db, row.id, row.version, {"trusted_stages_json": json.dumps(trusted)})
    return row.id


async def _noop(*_args: Any) -> Failed:
    return Failed(StepErrorCode.NODE_FAILED)


def _write_registry() -> NodeRegistry:
    registry = build_registry()
    spec = replace(
        ai_design.DEFINITION_V4.spec,
        type="t.implement",
        type_version=1,
        skill_stage="implement",
        permissions=frozenset({Permission.READ_REPO, Permission.WRITE_REPO, Permission.MODEL}),
    )
    registry.register(NodeDefinition(spec, _noop))
    return registry


def _graph_with(node_type: str, version: int, skills: list[str]) -> Any:
    graph = example_graph()
    design = graph.node("design")
    assert design is not None
    design.type, design.type_version = node_type, version
    design.params = {"skills": skills}
    return graph


def test_write_stage_needs_trust_for_external_skills(api: TestClient) -> None:
    db = api.app.state.services.db  # type: ignore[attr-defined]
    registry = _write_registry()
    external = _skill(db, "ext", "GITHUB", ["implement"])
    trusted = _skill(db, "trusted", "MARKETPLACE", ["implement"], trusted=["implement"])
    mine = _skill(db, "mine", "UPLOAD", ["implement"])
    with pytest.raises(SkillUnavailable) as info:
        freeze_skills(db, registry, _graph_with("t.implement", 1, [mine, external]))
    assert (info.value.node_id, info.value.index, info.value.reason) == ("design", 1, "UNTRUSTED")
    frozen = freeze_skills(db, registry, _graph_with("t.implement", 1, [mine, trusted]))
    assert [s.name for s in frozen["design"]] == ["mine", "trusted"]


def test_frozen_copy_survives_skill_changes(api: TestClient) -> None:
    services = api.app.state.services  # type: ignore[attr-defined]
    db, registry = services.db, services.registry
    skill_id = _skill(db, "fixed", "UPLOAD", ["design"])
    graph = _graph_with("ai.design", 2, [skill_id])
    frozen = freeze_skills(db, registry, graph)
    run, _ = runs_repo.create_run(db, "f" * 32, "흐름", 1, graph, {"repo": "octo/hello", "issue": 1}, frozen)
    changed = parse_skill([SkillFile("SKILL.md", "# fixed\n\n바뀐 본문 v2\n")], "fixed")
    skills_repo.replace_content(db, skill_id, changed, {}, None)
    skills_repo.delete_skill(db, skill_id)
    definition = registry.get("ai.design", 2)
    copies = services.executor._frozen_skills(run.id, "design", definition)
    assert [f.content for f in copies[0].files] == ["# fixed\n\nfixed 본문 v1\n"]
    assert copies[0].skill_id == skill_id


def test_run_total_size_limit(api: TestClient) -> None:
    db = api.app.state.services.db  # type: ignore[attr-defined]
    big = "x" * 60_000
    ids = []
    for index in range(5):
        files = [SkillFile("SKILL.md", f"# s{index}\n"), *(SkillFile(f"r{i}.md", big) for i in range(4))]
        parsed = parse_skill(files, f"s{index}")
        row = skills_repo.create_skill(
            db, parsed, source_kind="UPLOAD", source={}, source_key=None, license=None, stages=["design"]
        )
        ids.append(row.id)
    response = api.post(
        "/api/design/runs",
        json={"flowId": example_flow_id(api), "repo": "octo/hello", "issue": 1, "design": {"skills": ids}},
    )
    assert (response.status_code, error(response)["code"], error(response)["rule"]) == (
        422,
        "SKILL_TOO_LARGE",
        "RUN_SIZE",
    )


def test_codex_gets_same_prompt_file(api: TestClient, world: World) -> None:
    skill = upload(api, "codex-skill", "# 코덱스\n\n코덱스 스킬 본문\n")
    (world.bin / "codex-events.jsonl").write_text('{"type":"turn.completed","usage":{"input_tokens":1}}\n')
    result = {"title": "t", "markdown": "m", "tasks": []}
    (world.bin / "codex-result.json").write_text(json.dumps(result))
    created = api.post(
        "/api/design/runs",
        json={
            "flowId": example_flow_id(api),
            "repo": "octo/hello",
            "issue": 1,
            "design": {"runner": "codex", "skills": [skill["id"]]},
        },
    )
    assert created.status_code == 201, created.text
    waiting = wait_status(api, created.json()["id"], "WAITING_HUMAN", "FAILED")
    assert waiting["status"] == "WAITING_HUMAN", json.dumps(waiting["steps"], ensure_ascii=False)
    stdin = (world.bin / "codex-calls" / "stdin").read_text()
    assert (
        stdin.index("코덱스 스킬 본문")
        < stdin.index(FINAL_RULES.splitlines()[0])
        < stdin.rindex("<issue_title>")
    )
    assert not world.calls("claude")
    assert "--sandbox" in args_of(world.bin / "codex-calls")

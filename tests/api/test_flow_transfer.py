"""흐름 내보내기·가져오기(설계 P1 8장): 파일 모양, 스킬은 이름·출처로 맞추기, 가져온 흐름 표시, 크기·모양 거절."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.api.deps import Services
from autoco_agent.config import Settings
from autoco_agent.core.skills import SKILL_FILE, SkillFile, parse_skill
from autoco_agent.db import skills as skills_repo
from tests.conftest import BASE_URL, login
from tests.test_design_page import upload
from tests.test_p1_nodes import edge, node


@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), base_url=BASE_URL) as client:
        login(client, settings)
        yield client


def services(api: TestClient) -> Services:
    found: Services = api.app.state.services  # type: ignore[attr-defined]
    return found


def github_skill(api: TestClient, name: str, repo: str, path: str) -> str:
    parsed = parse_skill([SkillFile(SKILL_FILE, f"---\nname: {name}\ndescription: d\n---\n# {name}\n")], name)
    row = skills_repo.create_skill(
        services(api).db,
        parsed,
        source_kind="GITHUB",
        source={"repo": repo, "path": path, "commitSha": "a" * 40},
        source_key=f"GITHUB:{repo}:{path}",
        license="MIT",
        stages=["design"],
    )
    return row.id


def design_flow(skills: list[str]) -> dict[str, Any]:
    return {
        "nodes": [
            node("trigger", "trigger.manual"),
            node("clone", "github.clone"),
            node("design", "ai.design", 3, skills=skills, extraInstructions="README만"),
        ],
        "edges": [
            edge("trigger", "issue", "clone", "issue"),
            edge("trigger", "issue", "design", "issue"),
            edge("clone", "repo", "design", "repo"),
        ],
    }


def test_export_then_import_matches_skills_by_source(api: TestClient) -> None:
    uploaded = upload(api, "doc-style", "# 문서 스타일\n\n짧게 쓴다.\n")
    from_github = github_skill(api, "api-check", "octo/skills", "skills/api-check/SKILL.md")
    flow = api.post(
        "/api/flows", json={"name": "설계 흐름", "graph": design_flow([from_github, uploaded["id"]])}
    ).json()

    exported = api.get(f"/api/flows/{flow['id']}/export")
    assert exported.status_code == 200
    disposition = exported.headers["content-disposition"]
    assert (
        disposition.startswith('attachment; filename="flow.autoco-flow.json"')
        and "filename*=UTF-8''" in disposition
    )
    document = exported.json()
    assert (document["format"], document["formatVersion"], document["name"]) == (
        "autoco-flow",
        1,
        "설계 흐름",
    )
    design = next(n for n in document["graph"]["nodes"] if n["id"] == "design")
    assert design["params"]["skills"] == [] and design["params"]["extraInstructions"] == "README만"
    assert document["skills"] == {
        "design": [
            {
                "name": "api-check",
                "sourceKind": "GITHUB",
                "repo": "octo/skills",
                "path": "skills/api-check/SKILL.md",
            },
            {"name": "doc-style", "sourceKind": "UPLOAD"},
        ]
    }

    document["skills"]["design"].append({"name": "없는 스킬", "sourceKind": "LOCAL_CLAUDE"})
    imported = api.post("/api/flows/import", content=json.dumps(document))
    assert imported.status_code == 201, imported.text
    body = imported.json()
    new = body["flow"]
    assert new["name"] == "설계 흐름 (가져옴)" and new["id"] != flow["id"]
    assert (new["active"], new["imported"], new["validation"]["valid"]) == (False, True, True)
    design = next(n for n in new["graph"]["nodes"] if n["id"] == "design")
    assert design["params"]["skills"] == [from_github, uploaded["id"]]
    assert body["unmatchedSkills"] == [{"nodeId": "design", "name": "없는 스킬"}]

    saved = api.put(
        f"/api/flows/{new['id']}", json={"name": new["name"], "graph": new["graph"], "version": 1}
    )
    assert saved.json()["imported"] is False


def test_import_drops_raw_skill_ids_and_keeps_invalid_graphs_as_drafts(api: TestClient) -> None:
    mine = upload(api, "secret-rules", "# 비밀 규칙\n")
    graph = design_flow([mine["id"]])
    graph["nodes"].append(node("ghost", "no.such.node"))
    document = {"format": "autoco-flow", "formatVersion": 1, "name": "x" * 150, "graph": graph}
    body = api.post("/api/flows/import", content=json.dumps(document)).json()
    flow = body["flow"]
    assert len(flow["name"]) <= 100 and flow["name"].endswith(" (가져옴)")
    design = next(n for n in flow["graph"]["nodes"] if n["id"] == "design")
    assert design["params"]["skills"] == []  # 파일에 적힌 id로는 내 스킬을 고르지 않는다
    assert flow["validation"]["valid"] is False
    assert "UNKNOWN_NODE_TYPE" in {i["code"] for i in flow["validation"]["issues"]}


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        json.dumps([1, 2]),
        json.dumps({"format": "other", "formatVersion": 1, "name": "x", "graph": {"nodes": [], "edges": []}}),
        json.dumps(
            {"format": "autoco-flow", "formatVersion": 2, "name": "x", "graph": {"nodes": [], "edges": []}}
        ),
        json.dumps(
            {"format": "autoco-flow", "formatVersion": 1, "name": "", "graph": {"nodes": [], "edges": []}}
        ),
        json.dumps({"format": "autoco-flow", "formatVersion": 1, "name": "x"}),
    ],
)
def test_import_rejects_bad_files(api: TestClient, content: str) -> None:
    response = api.post("/api/flows/import", content=content)
    assert response.status_code == 422 and response.json()["error"]["code"] == "IMPORT_INVALID"
    assert isinstance(response.json()["error"]["fields"], list)


def test_import_names_the_wrong_field(api: TestClient) -> None:
    wrong = {"format": "autoco-flow", "formatVersion": 2, "name": "x", "graph": {"nodes": [], "edges": []}}
    assert api.post("/api/flows/import", content=json.dumps(wrong)).json()["error"]["fields"] == [
        "formatVersion"
    ]
    del wrong["graph"]
    wrong["formatVersion"] = 1
    assert "graph" in api.post("/api/flows/import", content=json.dumps(wrong)).json()["error"]["fields"]


def test_import_size_limit_and_export_404(api: TestClient) -> None:
    big = json.dumps({"format": "autoco-flow", "formatVersion": 1, "name": "x", "pad": "a" * 300_000})
    response = api.post("/api/flows/import", content=big)
    assert response.status_code == 413 and response.json()["error"]["code"] == "IMPORT_TOO_LARGE"
    assert api.get("/api/flows/" + "0" * 32 + "/export").status_code == 404


def skill_chain_flow(skill_id: str) -> dict[str, Any]:
    """실행기 → 스킬 → AI 설계 v5(설계 P4 2장)."""
    return {
        "nodes": [
            node("trigger", "trigger.manual"),
            node("clone", "github.clone"),
            node("runner", "runner.select", runner="claude", model=""),
            node("skill", "skill.attach", skills=[skill_id]),
            node("design", "ai.design", 5),
        ],
        "edges": [
            edge("trigger", "issue", "clone", "issue"),
            edge("trigger", "issue", "design", "issue"),
            edge("clone", "repo", "design", "repo"),
            edge("runner", "runner", "skill", "runner"),
            edge("skill", "runner", "design", "runner"),
        ],
    }


def test_skill_node_exports_by_name_and_imports_to_my_skill(api: TestClient) -> None:
    from_github = github_skill(api, "api-check", "octo/skills", "skills/api-check/SKILL.md")
    flow = api.post("/api/flows", json={"name": "스킬 줄", "graph": skill_chain_flow(from_github)})
    assert flow.status_code == 201, flow.text
    assert flow.json()["validation"]["valid"] is True

    document = api.get(f"/api/flows/{flow.json()['id']}/export").json()
    skill = next(n for n in document["graph"]["nodes"] if n["id"] == "skill")
    assert skill["params"]["skills"] == []
    assert document["skills"] == {
        "skill": [
            {
                "name": "api-check",
                "sourceKind": "GITHUB",
                "repo": "octo/skills",
                "path": "skills/api-check/SKILL.md",
            }
        ]
    }

    body = api.post("/api/flows/import", content=json.dumps(document)).json()
    skill = next(n for n in body["flow"]["graph"]["nodes"] if n["id"] == "skill")
    assert skill["params"]["skills"] == [from_github]
    assert (body["unmatchedSkills"], body["flow"]["validation"]["valid"]) == ([], True)

    # 내 스킬에 없으면 빈 스킬 노드로 들어와 초안이 된다(파일의 id는 쓰지 않는다)
    document["skills"] = {"skill": [{"name": "없는 스킬", "sourceKind": "UPLOAD"}]}
    body = api.post("/api/flows/import", content=json.dumps(document)).json()
    skill = next(n for n in body["flow"]["graph"]["nodes"] if n["id"] == "skill")
    assert skill["params"]["skills"] == []
    assert body["unmatchedSkills"] == [{"nodeId": "skill", "name": "없는 스킬"}]
    assert body["flow"]["validation"]["valid"] is False

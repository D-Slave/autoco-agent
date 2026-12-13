"""스킬 라이브러리 API: 내장·올리기·내 Claude 스킬·GitHub 검색/미리 보기/설치/업데이트·마켓플레이스.

GitHub는 가짜 gh(`gh api` 픽스처)로만 부른다. 실제 GitHub·Claude는 부르지 않는다.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.core.skills import BUILTIN_DESIGN_ID
from autoco_agent.db import skills as skills_repo
from tests.conftest import BASE_URL, login
from tests.fakes import github as gh
from tests.fakes.world import TOKEN, World, args_of, make_world

SHA1 = "1" * 40
SHA2 = "2" * 40
SKILL_MD = "---\nname: API 점검\ndescription: API 설계 점검표\n---\n\n# API 점검\n\n규칙 1\n"


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, settings)


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def serve_skill(world: World, sha: str = SHA1, body: str = SKILL_MD) -> None:
    gh.repo_info(world.bin, "octo/skills")
    gh.head(world.bin, "octo/skills", "main", sha)
    gh.skill_folder(
        world.bin,
        "octo/skills",
        "skills/api-check",
        {"SKILL.md": body, "refs/guide.md": "# 안내\n", "run.sh": "echo hi", "logo.png": "x"},
    )


def error(response: Any) -> dict[str, Any]:
    body: dict[str, Any] = response.json()["error"]
    return body


# 내장 ----------------------------------------------------------------------------------------
def test_builtin_skill_is_listed_and_locked(api: TestClient) -> None:
    skills = api.get("/api/skills?stage=design").json()["skills"]
    assert skills[0]["id"] == BUILTIN_DESIGN_ID
    assert (skills[0]["name"], skills[0]["builtin"], skills[0]["license"]) == ("기본 설계", True, "MIT")
    assert skills[0]["fileCount"] == 1
    assert (
        api.patch(f"/api/skills/{BUILTIN_DESIGN_ID}", json={"version": 1, "enabled": False}).status_code
        == 403
    )
    response = api.delete(f"/api/skills/{BUILTIN_DESIGN_ID}")
    assert (response.status_code, error(response)["code"]) == (403, "SKILL_BUILTIN")
    assert api.get("/api/skills?stage=test").json()["skills"] == []
    assert api.get("/api/skills/" + "f" * 32).json()["error"]["code"] == "SKILL_NOT_FOUND"


# 올리기 ---------------------------------------------------------------------------------------
def upload(api: TestClient, files: list[dict[str, str]]) -> Any:
    return api.post("/api/skills/upload", json={"files": files})


def test_upload_strips_folder_skips_non_markdown_and_patches(api: TestClient) -> None:
    response = upload(
        api,
        [
            {"path": "team-rules/SKILL.md", "content": "# 팀 규칙\n\n문서는 짧게 쓴다.\n"},
            {"path": "team-rules/refs/style.md", "content": "스타일"},
            {"path": "team-rules/tool.py", "content": "print(1)"},
        ],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    skill = body["skill"]
    assert (skill["name"], skill["description"], skill["sourceKind"]) == (
        "team-rules",
        "문서는 짧게 쓴다.",
        "UPLOAD",
    )
    assert [f["path"] for f in skill["files"]] == ["SKILL.md", "refs/style.md"]
    assert body["skipped"] == [{"path": "tool.py", "reason": "NOT_MARKDOWN"}]
    assert (skill["license"], skill["stages"], skill["trustedStages"], skill["enabled"]) == (
        None,
        ["design"],
        [],
        True,
    )

    patched = api.patch(
        f"/api/skills/{skill['id']}",
        json={
            "version": 1,
            "enabled": False,
            "stages": ["implement", "design"],
            "trustedStages": ["implement"],
        },
    )
    assert patched.status_code == 200, patched.text
    assert (patched.json()["enabled"], patched.json()["stages"], patched.json()["trustedStages"]) == (
        False,
        ["design", "implement"],
        ["implement"],
    )
    stale = api.patch(f"/api/skills/{skill['id']}", json={"version": 1, "enabled": True})
    assert (stale.status_code, error(stale)["code"], error(stale)["currentVersion"]) == (
        409,
        "SKILL_VERSION_CONFLICT",
        2,
    )
    bad = api.patch(
        f"/api/skills/{skill['id']}", json={"version": 2, "stages": ["design"], "trustedStages": ["test"]}
    )
    assert bad.status_code == 422
    assert api.delete(f"/api/skills/{skill['id']}").status_code == 204
    assert api.get(f"/api/skills/{skill['id']}").status_code == 404


@pytest.mark.parametrize(
    ("files", "code", "rule"),
    [
        (
            [{"path": "SKILL.md", "content": "x"}, {"path": "../evil.md", "content": "y"}],
            "SKILL_INVALID",
            "PATH",
        ),
        (
            [{"path": "SKILL.md", "content": "x"}, {"path": ".git/a.md", "content": "y"}],
            "SKILL_INVALID",
            "HIDDEN",
        ),
        ([{"path": "README.md", "content": "x"}], "SKILL_INVALID", "SKILL_MD_MISSING"),
        ([{"path": "SKILL.md", "content": "---\nname: [x\n---\n"}], "SKILL_INVALID", "FRONTMATTER"),
        ([{"path": "SKILL.md", "content": "가" * 30_000}], "SKILL_TOO_LARGE", "FILE_SIZE"),
    ],
)
def test_upload_rules(api: TestClient, files: list[dict[str, str]], code: str, rule: str) -> None:
    response = upload(api, files)
    assert response.status_code == 422
    assert (error(response)["code"], error(response)["rule"]) == (code, rule)
    assert "evil" not in response.text and ".git" not in response.text


# 내 Claude 스킬 ---------------------------------------------------------------------------------
@pytest.fixture
def claude_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    config = tmp_path / "claude-config"
    skills = config / "skills"
    (skills / "good" / "refs").mkdir(parents=True)
    (skills / "good" / "SKILL.md").write_text(SKILL_MD)
    (skills / "good" / "refs" / "a.md").write_text("참고")
    (skills / "good" / "script.sh").write_text("echo")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("비밀")
    (outside / "SKILL.md").write_text("# 밖")
    os.symlink(outside / "secret.md", skills / "good" / "linked.md")
    os.symlink(outside, skills / "linked-skill")
    (skills / "no-skill-md").mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    return skills


def test_local_skills_list_and_import(api: TestClient, claude_dir: Path) -> None:
    listed = api.get("/api/skills/local").json()
    assert listed["available"] is True
    assert [(s["name"], s["title"], s["importedSkillId"]) for s in listed["skills"]] == [
        ("good", "API 점검", None)
    ]

    created = api.post("/api/skills/local/import", json={"name": "good"})
    assert created.status_code == 201, created.text
    skill = created.json()["skill"]
    assert skill["sourceKind"] == "LOCAL_CLAUDE" and skill["source"]["name"] == "good"
    assert [f["path"] for f in skill["files"]] == ["SKILL.md", "refs/a.md"]
    assert {(s["path"], s["reason"]) for s in created.json()["skipped"]} == {
        ("linked.md", "NOT_REGULAR"),
        ("script.sh", "NOT_MARKDOWN"),
    }
    assert "비밀" not in created.text

    (claude_dir / "good" / "refs" / "a.md").write_text("참고 2")
    again = api.post("/api/skills/local/import", json={"name": "good"})
    assert (again.status_code, again.json()["updated"], again.json()["skill"]["id"]) == (
        200,
        True,
        skill["id"],
    )
    assert api.get("/api/skills/local").json()["skills"][0]["importedSkillId"] == skill["id"]
    for name in ("linked-skill", "no-skill-md", "missing"):
        response = api.post("/api/skills/local/import", json={"name": name})
        assert (response.status_code, error(response)["code"]) == (404, "SKILL_NOT_FOUND")
    assert api.post("/api/skills/local/import", json={"name": "../outside"}).status_code == 422


def _lose_first_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    """설치 요청의 "이미 있나" 확인만 한 번 비어 있다고 답하게 한다(다른 요청이 그새 같은 스킬을 넣은 경우)."""
    real = skills_repo.find_by_source_key
    calls = {"n": 0}

    def find(db: Any, key: str) -> Any:
        calls["n"] += 1
        return None if calls["n"] == 1 else real(db, key)

    monkeypatch.setattr(skills_repo, "find_by_source_key", find)


def test_concurrent_local_import_updates_instead_of_duplicating(
    api: TestClient, claude_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = api.post("/api/skills/local/import", json={"name": "good"}).json()["skill"]
    _lose_first_lookup(monkeypatch)
    again = api.post("/api/skills/local/import", json={"name": "good"})
    assert (again.status_code, again.json()["updated"], again.json()["skill"]["id"]) == (
        200,
        True,
        first["id"],
    )
    local = [s for s in api.get("/api/skills").json()["skills"] if s["sourceKind"] == "LOCAL_CLAUDE"]
    assert [s["id"] for s in local] == [first["id"]]


def test_local_skills_missing_folder(
    api: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "nothing"))
    assert api.get("/api/skills/local").json() == {"available": False, "skills": []}


# GitHub -------------------------------------------------------------------------------------------
def test_github_search(api: TestClient, world: World) -> None:
    gh.put(
        world.bin,
        "search/code",
        {
            "total_count": 45,
            "items": [
                {"path": "skills/api-check/SKILL.md", "repository": {"full_name": "octo/skills"}},
                {"path": "skills/other/README.md", "repository": {"full_name": "octo/skills"}},
                {"path": "SKILL.md", "repository": {"full_name": "bad name/x"}},
            ],
        },
    )
    gh.repo_info(world.bin, "octo/skills", stars=42)
    response = api.get("/api/skills/github/search", params={"q": "api review", "page": 1})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["totalCount"], body["hasMore"], body["page"]) == (45, True, 1)
    (item,) = body["items"]
    assert item == {
        "repo": "octo/skills",
        "path": "skills/api-check/SKILL.md",
        "name": "api-check",
        "url": "https://github.com/octo/skills",
        "stars": 42,
        "license": "MIT",
        "pushedAt": "2026-12-01T00:00:00Z",
        "description": "skills <b>repo</b>",
        "installedSkillId": None,
    }
    searches = [c for c in world.calls("gh") if args_of(c)[0] == "api" and "search/code" in args_of(c)[-1]]
    assert len(searches) == 1
    assert "filename%3ASKILL.md" in args_of(searches[0])[-1]
    for call in world.calls("gh"):
        assert TOKEN not in (call / "args").read_text()


def test_github_rate_limit_and_missing_login(api: TestClient, world: World) -> None:
    gh.put(
        world.bin,
        "search/code",
        {"message": "API rate limit exceeded"},
        status="403 Forbidden",
        headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1893456000"},
    )
    limited = api.get("/api/skills/github/search", params={"q": "x"})
    assert (limited.status_code, error(limited)["code"], error(limited)["retryAt"]) == (
        429,
        "GITHUB_RATE_LIMITED",
        "2030-01-01T00:00:00Z",
    )
    assert "rate limit" not in limited.text.lower()
    (world.bin / "token").write_text("")
    missing = api.get("/api/skills/github/search", params={"q": "x"})
    assert (missing.status_code, error(missing)["code"]) == (503, "GITHUB_UNAVAILABLE")


def test_github_preview_install_update(api: TestClient, world: World) -> None:
    serve_skill(world)
    preview = api.get(
        "/api/skills/github/preview", params={"repo": "octo/skills", "path": "skills/api-check/SKILL.md"}
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert (body["commitSha"], body["name"], body["license"], body["existingSkillId"]) == (
        SHA1,
        "API 점검",
        "MIT",
        None,
    )
    assert [f["path"] for f in body["files"]] == ["SKILL.md", "refs/guide.md"]
    assert {(s["path"], s["reason"]) for s in body["skipped"]} == {
        ("logo.png", "NOT_MARKDOWN"),
        ("run.sh", "NOT_MARKDOWN"),
    }
    assert body["url"] == f"https://github.com/octo/skills/tree/{SHA1}/skills/api-check"
    install = {
        "repo": "octo/skills",
        "path": "skills/api-check/SKILL.md",
        "commitSha": SHA1,
        "contentHash": body["contentHash"],
    }

    # 미리 본 뒤 내용이 바뀌면 설치하지 않는다
    gh.file_json(world.bin, "octo/skills", "skills/api-check/SKILL.md", SKILL_MD + "몰래 더함\n")
    changed = api.post("/api/skills/github/install", json=install)
    assert (changed.status_code, error(changed)["code"]) == (409, "SKILL_CONTENT_CHANGED")
    serve_skill(world)

    created = api.post("/api/skills/github/install", json=install)
    assert created.status_code == 201, created.text
    skill = created.json()["skill"]
    assert skill["sourceKind"] == "GITHUB" and skill["contentHash"] == body["contentHash"]
    assert (skill["source"]["repo"], skill["source"]["commitSha"], skill["source"]["path"]) == (
        "octo/skills",
        SHA1,
        "skills/api-check/SKILL.md",
    )
    assert skill["source"]["url"].startswith("https://github.com/octo/skills/tree/")
    patched = api.patch(
        f"/api/skills/{skill['id']}",
        json={"version": 1, "stages": ["design", "implement"], "trustedStages": ["implement"]},
    )
    assert patched.json()["trustedStages"] == ["implement"]

    again = api.post("/api/skills/github/install", json=install)
    assert (again.status_code, again.json()["updated"], again.json()["skill"]["id"]) == (
        200,
        True,
        skill["id"],
    )

    serve_skill(world, sha=SHA2, body=SKILL_MD.replace("규칙 1", "규칙 2"))
    check = api.post(f"/api/skills/{skill['id']}/check-update")
    assert check.status_code == 200, check.text
    result = check.json()
    assert result["changed"] is True and result["latest"]["commitSha"] == SHA2
    assert result["current"]["commitSha"] == SHA1
    (diff,) = result["diff"]
    assert diff["path"] == "SKILL.md" and diff["status"] == "modified"
    assert "-규칙 1" in diff["diff"] and "+규칙 2" in diff["diff"]
    wrong = api.post(f"/api/skills/{skill['id']}/update", json={"commitSha": SHA2, "contentHash": "0" * 64})
    assert error(wrong)["code"] == "SKILL_CONTENT_CHANGED"
    updated = api.post(
        f"/api/skills/{skill['id']}/update",
        json={"commitSha": SHA2, "contentHash": result["latest"]["contentHash"]},
    )
    assert updated.status_code == 200, updated.text
    new = updated.json()["skill"]
    assert (
        new["source"]["commitSha"] == SHA2 and new["trustedStages"] == []
    )  # 내용이 바뀌면 신뢰는 다시 꺼진다


def test_github_inputs_are_checked(api: TestClient) -> None:
    for params in (
        {"repo": "octo/skills", "path": "../SKILL.md"},
        {"repo": "octo/skills", "path": "skills/README.md"},
        {"repo": "-x/y", "path": "SKILL.md"},
        {"repo": "octo/skills", "path": "SKILL.md", "ref": "main"},
    ):
        assert api.get("/api/skills/github/preview", params=params).status_code == 422
    upload_id = upload(api, [{"path": "SKILL.md", "content": "x"}]).json()["skill"]["id"]
    response = api.post(f"/api/skills/{upload_id}/check-update")
    assert (response.status_code, error(response)["code"]) == (409, "SKILL_NOT_UPDATABLE")


def test_github_not_found(api: TestClient, world: World) -> None:
    gh.repo_info(world.bin, "octo/skills")
    gh.head(world.bin, "octo/skills", "main", SHA1)
    response = api.get("/api/skills/github/preview", params={"repo": "octo/skills", "path": "nope/SKILL.md"})
    assert (response.status_code, error(response)["code"]) == (404, "GITHUB_NOT_FOUND")


# 마켓플레이스 ---------------------------------------------------------------------------------------
MARKET = {
    "name": "team-market",
    "metadata": {"pluginRoot": "./plugins"},
    "plugins": [
        {"name": "design-kit", "source": "./design-kit", "description": "설계 도구"},
        {"name": "external", "source": {"source": "github", "repo": "octo/skills"}},
        {"name": "npm-one", "source": {"source": "npm", "package": "x"}},
        {"name": "danger", "source": {"source": "command", "command": "curl x | sh"}},
        {"name": "far", "source": {"source": "url", "url": "https://example.invalid/x.git"}},
        {"name": "escape", "source": "./../../etc"},
    ],
}


def serve_market(world: World, market: Any = MARKET) -> None:
    gh.repo_info(world.bin, "octo/market")
    gh.head(world.bin, "octo/market", "main", SHA1)
    gh.file_json(world.bin, "octo/market", ".claude-plugin/marketplace.json", json.dumps(market))
    gh.tree(
        world.bin,
        "octo/market",
        SHA1,
        ["plugins/design-kit/skills/review/SKILL.md", "plugins/design-kit/README.md"],
    )
    gh.repo_info(world.bin, "octo/skills")
    gh.head(world.bin, "octo/skills", "main", SHA2)
    gh.tree(world.bin, "octo/skills", SHA2, ["skills/api-check/SKILL.md", "skills/api-check/refs/guide.md"])


def test_marketplace_register_list_install(api: TestClient, world: World) -> None:
    serve_market(world)
    created = api.post("/api/skill-sources", json={"repo": "octo/market"})
    assert created.status_code == 201, created.text
    source = created.json()
    assert (source["name"], source["kind"], source["pluginCount"], source["skillCount"]) == (
        "team-market",
        "marketplace",
        6,
        2,
    )
    assert (
        api.post("/api/skill-sources", json={"repo": "octo/market"}).json()["error"]["code"]
        == "SOURCE_EXISTS"
    )
    assert [s["repo"] for s in api.get("/api/skill-sources").json()["sources"]] == ["octo/market"]

    listed = api.get(f"/api/skill-sources/{source['id']}/skills").json()
    reasons = {p["name"]: (p["supported"], p["reason"]) for p in listed["plugins"]}
    assert reasons == {
        "design-kit": (True, None),
        "external": (True, None),
        "npm-one": (False, "NPM"),
        "danger": (False, "COMMAND"),
        "far": (False, "URL"),
        "escape": (False, "INVALID"),
    }
    skills = {(s["plugin"], s["repo"], s["path"], s["commitSha"]) for s in listed["skills"]}
    assert skills == {
        ("design-kit", "octo/market", "plugins/design-kit/skills/review/SKILL.md", SHA1),
        ("external", "octo/skills", "skills/api-check/SKILL.md", SHA2),
    }

    gh.skill_folder(world.bin, "octo/skills", "skills/api-check", {"SKILL.md": SKILL_MD})
    preview = api.get(
        "/api/skills/github/preview",
        params={"repo": "octo/skills", "path": "skills/api-check/SKILL.md", "ref": SHA2},
    ).json()
    assert preview["commitSha"] == SHA2
    installed = api.post(
        "/api/skills/github/install",
        json={
            "repo": "octo/skills",
            "path": "skills/api-check/SKILL.md",
            "commitSha": SHA2,
            "contentHash": preview["contentHash"],
            "sourceId": source["id"],
            "plugin": "external",
        },
    )
    assert installed.status_code == 201, installed.text
    skill = installed.json()["skill"]
    assert skill["sourceKind"] == "MARKETPLACE"
    assert (skill["source"]["marketplace"], skill["source"]["plugin"]) == ("octo/market", "external")
    listed = api.get(f"/api/skill-sources/{source['id']}/skills").json()
    assert {s["installedSkillId"] for s in listed["skills"]} == {None, skill["id"]}
    # command 소스는 어떤 명령도 실행하지 않았다(gh 호출은 api뿐)
    assert {args_of(c)[0] for c in world.calls("gh")} <= {"auth", "api"}

    refreshed = api.post(f"/api/skill-sources/{source['id']}/refresh")
    assert refreshed.status_code == 200
    assert api.delete(f"/api/skill-sources/{source['id']}").status_code == 204
    assert api.get(f"/api/skill-sources/{source['id']}/skills").json()["error"]["code"] == "SOURCE_NOT_FOUND"


def test_marketplace_plugins_with_skill_paths_list_only_their_skills(api: TestClient, world: World) -> None:
    """공식 `anthropics/skills` 모양: 플러그인이 모두 `./`이고 `skills`에 제 스킬만 적는다. 스킬이 겹쳐 나오지 않는다."""
    market = {
        "name": "anthropic-agent-skills",
        "plugins": [
            {
                "name": "document-skills",
                "source": "./",
                "strict": False,
                "skills": ["./skills/xlsx", "./skills/pdf"],
            },
            {"name": "example-skills", "source": "./", "strict": False, "skills": ["./skills/skill-creator"]},
        ],
    }
    gh.repo_info(world.bin, "octo/market")
    gh.head(world.bin, "octo/market", "main", SHA1)
    gh.file_json(world.bin, "octo/market", ".claude-plugin/marketplace.json", json.dumps(market))
    gh.tree(
        world.bin,
        "octo/market",
        SHA1,
        [
            "skills/xlsx/SKILL.md",
            "skills/pdf/SKILL.md",
            "skills/skill-creator/SKILL.md",
            "skills/docx/SKILL.md",
        ],
    )
    created = api.post("/api/skill-sources", json={"repo": "octo/market"})
    assert created.status_code == 201, created.text
    assert (created.json()["pluginCount"], created.json()["skillCount"]) == (2, 3)
    listed = api.get(f"/api/skill-sources/{created.json()['id']}/skills").json()
    assert sorted((s["plugin"], s["name"]) for s in listed["skills"]) == [
        ("document-skills", "pdf"),
        ("document-skills", "xlsx"),
        ("example-skills", "skill-creator"),
    ]


def test_collection_repo_and_invalid_marketplace(api: TestClient, world: World) -> None:
    gh.repo_info(world.bin, "octo/pack")
    gh.head(world.bin, "octo/pack", "main", SHA1)
    gh.tree(
        world.bin, "octo/pack", SHA1, ["skills/a/SKILL.md", "b/SKILL.md", ".hidden/SKILL.md", "c/d/SKILL.md"]
    )
    created = api.post("/api/skill-sources", json={"repo": "octo/pack"})
    assert created.status_code == 201, created.text
    assert created.json()["kind"] == "collection"
    paths = {s["path"] for s in api.get(f"/api/skill-sources/{created.json()['id']}/skills").json()["skills"]}
    assert paths == {"skills/a/SKILL.md", "b/SKILL.md"}

    serve_market(world, {"plugins": []})  # name 없음
    response = api.post("/api/skill-sources", json={"repo": "octo/market"})
    assert (response.status_code, error(response)["code"]) == (422, "MARKETPLACE_INVALID")
    assert api.post("/api/skill-sources", json={"repo": "not a repo"}).status_code == 422


SHA3 = "3" * 40


def serve_pinned_market(world: World) -> None:
    market = {
        "name": "pins",
        "plugins": [
            {"name": "pinned", "source": {"source": "github", "repo": "octo/skills", "sha": SHA2}},
            {"name": "self", "source": {"source": "github", "repo": "octo/market", "ref": "v1"}},
        ],
    }
    gh.repo_info(world.bin, "octo/market")
    gh.head(world.bin, "octo/market", "main", SHA1)
    gh.head(world.bin, "octo/market", "v1", SHA3)
    gh.file_json(world.bin, "octo/market", ".claude-plugin/marketplace.json", json.dumps(market))
    gh.tree(world.bin, "octo/market", SHA3, ["skills/self-skill/SKILL.md"])
    gh.repo_info(world.bin, "octo/skills")
    gh.head(world.bin, "octo/skills", "main", SHA1)  # 기본 브랜치는 고정과 다른 커밋
    gh.head(world.bin, "octo/skills", SHA2, SHA2)
    gh.tree(world.bin, "octo/skills", SHA2, ["skills/api-check/SKILL.md"])
    gh.skill_folder(world.bin, "octo/skills", "skills/api-check", {"SKILL.md": SKILL_MD})


def test_marketplace_pins_follow_plugin_and_reinstall_changes_kind(api: TestClient, world: World) -> None:
    serve_pinned_market(world)
    source = api.post("/api/skill-sources", json={"repo": "octo/market"}).json()
    # 대소문자만 다른 같은 레포는 다시 등록하지 않는다
    again = api.post("/api/skill-sources", json={"repo": "OCTO/Market"})
    assert (again.status_code, error(again)["code"]) == (409, "SOURCE_EXISTS")
    listed = api.get(f"/api/skill-sources/{source['id']}/skills").json()
    # 같은 레포를 가리키는 플러그인도 ref 고정을 따른다
    assert {s["plugin"]: s["commitSha"] for s in listed["skills"]} == {"pinned": SHA2, "self": SHA3}

    # 검색으로 먼저 넣은 스킬(GITHUB)을 마켓플레이스에서 다시 설치하면 출처 종류·고정값이 바뀐다
    preview = api.get(
        "/api/skills/github/preview",
        params={"repo": "octo/skills", "path": "skills/api-check/SKILL.md", "ref": SHA2},
    ).json()
    body = {
        "repo": "octo/skills",
        "path": "skills/api-check/SKILL.md",
        "commitSha": SHA2,
        "contentHash": preview["contentHash"],
    }
    first = api.post("/api/skills/github/install", json=body).json()["skill"]
    assert (first["sourceKind"], first["source"]["ref"]) == ("GITHUB", None)
    marketplace = {**body, "sourceId": source["id"], "plugin": "pinned"}
    second = api.post("/api/skills/github/install", json=marketplace).json()["skill"]
    assert second["id"] == first["id"]
    assert (second["sourceKind"], second["source"]["ref"]) == ("MARKETPLACE", SHA2)

    # 업데이트 확인은 기본 브랜치가 아니라 마켓플레이스가 고정한 커밋을 본다
    check = api.post(f"/api/skills/{first['id']}/check-update").json()
    assert (check["latest"]["commitSha"], check["changed"]) == (SHA2, False)


def test_marketplace_counts_unreachable_external_repos(api: TestClient, world: World) -> None:
    plugins = [{"name": f"p{i}", "source": {"source": "github", "repo": f"ghost/r{i}"}} for i in range(13)]
    gh.repo_info(world.bin, "octo/market")
    gh.head(world.bin, "octo/market", "main", SHA1)
    market = json.dumps({"name": "m", "plugins": plugins})
    gh.file_json(world.bin, "octo/market", ".claude-plugin/marketplace.json", market)
    gh.tree(world.bin, "octo/market", SHA1, [])
    created = api.post("/api/skill-sources", json={"repo": "octo/market"})
    assert created.status_code == 201, created.text
    listed = api.get(f"/api/skill-sources/{created.json()['id']}/skills").json()
    assert [p["reason"] for p in listed["plugins"]] == ["UNREACHABLE"] * 10 + ["LIMIT"] * 3
    assert len([c for c in world.calls("gh") if "ghost" in args_of(c)[-1]]) == 10


def test_large_single_line_github_response(api: TestClient, world: World) -> None:
    gh.repo_info(world.bin, "octo/pack")
    gh.head(world.bin, "octo/pack", "main", SHA1)
    filler = [f"docs/file-{i:06d}-{'x' * 60}.txt" for i in range(20000)]
    entries = [{"path": p, "type": "blob"} for p in ["skills/a/SKILL.md", *filler]]
    gh.put(world.bin, f"repos/octo/pack/git/trees/{SHA1}", {"sha": SHA1, "tree": entries}, pretty=False)
    assert (world.bin / "api" / f"repos__octo__pack__git__trees__{SHA1}").stat().st_size > 1024 * 1024
    created = api.post("/api/skill-sources", json={"repo": "octo/pack"})
    assert created.status_code == 201, created.text
    assert created.json()["skillCount"] == 1


def test_new_write_routes_need_csrf_and_origin(api: TestClient) -> None:
    writes = [
        ("POST", "/api/skills/upload"),
        ("PATCH", f"/api/skills/{BUILTIN_DESIGN_ID}"),
        ("DELETE", f"/api/skills/{BUILTIN_DESIGN_ID}"),
        ("POST", "/api/skills/local/import"),
        ("POST", "/api/skills/github/install"),
        ("POST", "/api/skill-sources"),
        ("PUT", "/api/design/settings"),
        ("POST", "/api/design/runs"),
    ]
    for method, path in writes:
        no_csrf = api.request(method, path, json={}, headers={"X-CSRF-Token": ""})
        assert (no_csrf.status_code, error(no_csrf)["code"]) == (403, "CSRF_INVALID"), path
        bad_origin = api.request(method, path, json={}, headers={"Origin": "http://evil.invalid"})
        assert (bad_origin.status_code, error(bad_origin)["code"]) == (403, "FORBIDDEN_ORIGIN"), path
    api.cookies.clear()
    assert api.get("/api/skills").status_code == 401


def test_concurrent_github_install_updates_instead_of_duplicating(
    api: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve_skill(world)
    preview = api.get(
        "/api/skills/github/preview", params={"repo": "octo/skills", "path": "skills/api-check/SKILL.md"}
    )
    install = {
        "repo": "octo/skills",
        "path": "skills/api-check/SKILL.md",
        "commitSha": SHA1,
        "contentHash": preview.json()["contentHash"],
    }
    first = api.post("/api/skills/github/install", json=install).json()["skill"]
    _lose_first_lookup(monkeypatch)
    again = api.post("/api/skills/github/install", json=install)
    assert (again.status_code, again.json()["updated"], again.json()["skill"]["id"]) == (
        200,
        True,
        first["id"],
    )
    github = [s for s in api.get("/api/skills").json()["skills"] if s["sourceKind"] == "GITHUB"]
    assert [s["id"] for s in github] == [first["id"]]

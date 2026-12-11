"""시작하기(P2 API 3장): 순서대로 묶은 항목, 레포 미리 점검(가짜 gh)."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.runtime import setup
from autoco_agent.runtime.environment import gh_scopes
from autoco_agent.runtime.github_api import GitHubApiError
from autoco_agent.runtime.runners import get_runner
from tests.conftest import BASE_URL, login
from tests.fakes import github as gh
from tests.fakes.world import World, make_world
from tests.test_p1_label_trigger import create, label_flow

REPO = "octo/hello"
CONFIG = "version: 1\nsetup:\n  - name: deps\n    run: [npm, ci]\n    network: [registry.npmjs.org]\nchecks:\n  - name: test\n    run: npm test\n"


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, settings)


@pytest.fixture
def api(world: World, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def identity(_settings: Settings) -> setup.GitIdentity:
        return setup.GitIdentity(name=True, email=False)

    monkeypatch.setattr(setup, "git_identity", identity)
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def serve_repo(world: World, push: bool = True, config: str | None = CONFIG) -> None:
    gh.put(
        world.bin,
        f"repos/{REPO}",
        {
            "full_name": REPO,
            "default_branch": "trunk",
            "permissions": {"admin": False, "maintain": False, "push": push, "triage": True, "pull": True},
        },
    )
    path = "repos/octo/hello/contents/.autoco-agent.yml"
    if config is None:
        gh.remove(world.bin, path)
        return
    raw = config.encode()
    gh.put(
        world.bin,
        path,
        {"type": "file", "size": len(raw), "encoding": "base64", "content": base64.encodebytes(raw).decode()},
    )


def checks_of(body: dict[str, Any]) -> dict[str, tuple[bool | None, str | None]]:
    return {c["key"]: (c["passed"], c["detail"]) for c in body["checks"]}


def items_of(api: TestClient) -> dict[str, dict[str, Any]]:
    return {item["key"]: item for item in api.get("/api/setup").json()["items"]}


def test_setup_lists_items_in_order(api: TestClient) -> None:
    body = api.get("/api/setup").json()
    keys = [item["key"] for item in body["items"]]
    assert keys == ["claude", "codex", "gh", "sandbox", "gitIdentity", "repoCheck", "notifications"]
    items = {item["key"]: item for item in body["items"]}
    assert items["claude"]["status"] == items["codex"]["status"] == "ok"
    assert items["gh"]["status"] == "ok"
    assert items["gitIdentity"]["status"] == "optional"
    assert items["gitIdentity"]["fix"] == 'git config --global user.email "me@example.com"'
    assert items["repoCheck"]["status"] == "action"
    assert items["notifications"]["status"] == "optional"
    assert body["done"] is False


def test_repo_check_passes_and_is_remembered(api: TestClient, world: World) -> None:
    serve_repo(world)
    response = api.post("/api/setup/repo-check", json={"repo": REPO})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["passed"] is True
    assert body["setupHosts"] == ["registry.npmjs.org"]
    assert checks_of(body) == {
        "exists": (True, None),
        "push": (True, "write"),
        "defaultBranch": (True, "trunk"),
        "checksConfig": (True, "setup 1개, checks 1개"),
        "label": (None, setup.NO_LABEL_TRIGGER),
    }
    item = items_of(api)["repoCheck"]
    assert (item["status"], item["detail"]) == ("ok", REPO)


def test_repo_check_failures_are_not_remembered(api: TestClient, world: World) -> None:
    serve_repo(world, push=False, config=None)
    body = api.post("/api/setup/repo-check", json={"repo": REPO}).json()
    assert body["passed"] is False
    checks = checks_of(body)
    assert checks["push"] == (False, "triage")
    assert checks["checksConfig"] == (False, "CHECKS_NOT_CONFIGURED")

    serve_repo(world, config="version: 1\nchecks: []\n")
    checks = checks_of(api.post("/api/setup/repo-check", json={"repo": REPO}).json())
    passed, detail = checks["checksConfig"]
    assert passed is False
    assert detail is not None and detail.startswith("CHECKS_CONFIG_INVALID: checks")

    missing = api.post("/api/setup/repo-check", json={"repo": "octo/nope"}).json()
    assert checks_of(missing)["exists"] == (False, None)
    assert checks_of(missing)["push"] == (None, setup.SKIPPED)
    assert items_of(api)["repoCheck"]["status"] == "action"


def test_repo_check_reads_labels_of_active_label_triggers(api: TestClient, world: World) -> None:
    serve_repo(world)
    flow = create(api, label_flow(REPO))
    assert api.post(f"/api/flows/{flow['id']}/activate").status_code == 200
    checks = checks_of(api.post("/api/setup/repo-check", json={"repo": REPO}).json())
    assert checks["label"] == (False, "레포에 없는 라벨: autoco")

    gh.put(world.bin, f"repos/{REPO}/labels/autoco", {"name": "autoco"})
    body = api.post("/api/setup/repo-check", json={"repo": REPO}).json()
    assert checks_of(body)["label"] == (True, "autoco")
    assert body["passed"] is True


def test_repo_check_rejects_bad_names_and_reports_gh_errors(api: TestClient, world: World) -> None:
    for bad in ("octo", "octo/hello/x", "-octo/hello", "octo/.."):
        response = api.post("/api/setup/repo-check", json={"repo": bad})
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "INVALID_REPO"
    assert api.post("/api/setup/repo-check", json={"repo": 5}).status_code == 422

    (world.bin / "token").unlink()
    response = api.post("/api/setup/repo-check", json={"repo": REPO})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "GITHUB_UNAVAILABLE"


class FakeApi:
    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.paths: list[str] = []

    async def get(self, path: str) -> Any:
        self.paths.append(path)
        value = self.responses.get(path.split("?", 1)[0])
        if value is None:
            raise GitHubApiError("not_found")
        if isinstance(value, GitHubApiError):
            raise value
        return value


async def test_repo_check_encodes_labels_and_reraises_failures() -> None:
    fake = FakeApi(
        {
            "repos/a/b": {"full_name": "A/b", "default_branch": "main", "permissions": {"admin": True}},
            "repos/a/b/labels/needs%2Fai%20work": {"name": "needs/ai work"},
        }
    )
    body = await setup.repo_check(fake, "a/b", ["needs/ai work"])
    assert body["repo"] == "A/b"
    assert dict((c["key"], c["passed"]) for c in body["checks"])["label"] is True
    assert "repos/a/b/contents/.autoco-agent.yml?ref=main" in fake.paths

    failing = FakeApi({"repos/a/b": GitHubApiError("rate_limited")})
    with pytest.raises(GitHubApiError):
        await setup.repo_check(failing, "a/b", [])


def test_gh_scopes_and_items() -> None:
    text = "github.com\n  ✓ Logged in to github.com\n  - Token scopes: 'gist', 'read:org', 'workflow'\n"
    assert gh_scopes(text) == ["gist", "read:org", "workflow"]
    assert gh_scopes("  - Token: gho_***") is None
    tool = {"installed": True, "loggedIn": True, "version": "gh 2.60.0", "scopes": ["gist"]}
    item = setup.gh_item(tool, None)
    assert (item["status"], item["fix"]) == ("action", "gh auth refresh -s repo")
    assert setup.gh_item({**tool, "scopes": None}, None)["status"] == "ok"
    assert setup.gh_item({**tool, "scopes": ["repo"]}, "ghe.example.com")["status"] == "ok"
    assert (
        setup.gh_item({**tool, "loggedIn": False}, "ghe.example.com")["fix"]
        == "gh auth login -h ghe.example.com"
    )
    claude, codex = get_runner("claude"), get_runner("codex")
    assert (
        setup.runner_item(claude, {"installed": True, "outdated": True, "hint": "old"})["fix"]
        == "claude update"
    )
    assert setup.runner_item(codex, {"installed": True, "loggedIn": False})["fix"] == "codex login"
    assert setup.git_item({"installed": True}, None)["status"] == "optional"
    assert setup.git_item({"installed": True}, setup.GitIdentity(True, True))["status"] == "ok"


def test_done_ignores_optional_items(settings: Settings) -> None:
    snapshot = {
        "tools": [
            {"name": "claude", "installed": True, "loggedIn": True, "version": "2.1.340"},
            {"name": "gh", "installed": True, "loggedIn": True, "version": "gh", "scopes": None},
            {"name": "git", "installed": True},
        ],
        "sandbox": {"available": True, "kind": "sandbox-exec", "version": None},
    }
    off = {"desktop": None, "desktop_on": True, "slack": False, "slack_on": True}
    report = setup.setup_report(settings, snapshot, None, [REPO], off)
    assert report["done"] is True
    assert setup.setup_report(settings, snapshot, None, [], off)["done"] is False
    on = {**off, "desktop": "osascript"}
    items = setup.setup_report(settings, snapshot, None, [REPO], on)["items"]
    assert items[-1]["status"] == "ok" and items[-1]["detail"] == "osascript"


async def test_git_identity_reads_presence_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text("[user]\n\tname = Someone\n\temail = someone@example.invalid\n")
    monkeypatch.setenv("HOME", str(home))
    assert await setup.git_identity(settings) == setup.GitIdentity(name=True, email=True)
    missing = replace(settings, git_command="autoco-no-such-git")
    assert await setup.git_identity(missing) is None


def test_one_ready_runner_is_enough() -> None:
    """실행기는 하나 이상 준비되면 된다(설계 P3 2장): 나머지는 선택, 하나도 없으면 모두 할 일."""
    codex_only = {"tools": [{"name": "codex", "installed": True, "loggedIn": True, "version": "codex 1"}]}
    items = {i["key"]: i for i in setup.runner_items(codex_only)}
    assert (items["codex"]["status"], items["claude"]["status"]) == ("ok", "optional")
    assert items["claude"]["detail"].endswith("(Codex를 쓸 수 있어 없어도 됩니다)")
    logged_out = {"tools": [{"name": "claude", "installed": True, "loggedIn": False}]}
    items = {i["key"]: i for i in setup.runner_items(logged_out)}
    assert (items["claude"]["status"], items["claude"]["fix"]) == ("action", "claude")
    assert items["codex"]["status"] == "action"

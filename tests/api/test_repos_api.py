"""레포 등록 API(설계 P4 4장): 등록·목록·지우기, 로컬 폴더 읽기, 폴더 고르기, 점검(로컬 검사 설정 줄)."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.runtime import setup
from tests.conftest import BASE_URL, login
from tests.fakes import github as gh
from tests.fakes.world import World, make_world

REPO = "octo/hello"
CONFIG = "version: 1\nchecks:\n  - name: test\n    run: npm test\n"


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, settings)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """홈 폴더를 시험 폴더로(데이터 폴더 `tmp/data`도 그 아래)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path.resolve()


@pytest.fixture
def api(world: World, home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def identity(_settings: Settings) -> setup.GitIdentity:
        return setup.GitIdentity(name=True, email=True)

    monkeypatch.setattr(setup, "git_identity", identity)
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def local_repo(world: World, home: Path, name: str = "hello", repo: str = REPO) -> Path:
    """origin이 가짜 GitHub(file://)를 가리키는 로컬 폴더. git은 돌리지 않고 파일만 만든다."""
    folder = home / "code" / name
    (folder / ".git").mkdir(parents=True)
    (folder / ".git" / "config").write_text(
        f'[remote "origin"]\n\turl = {world.settings.github_url}/{repo}.git\n'
    )
    (folder / ".git" / "HEAD").write_text("ref: refs/heads/dev\n")
    return folder


def serve_repo(world: World, config: str | None = CONFIG) -> None:
    gh.put(
        world.bin,
        f"repos/{REPO}",
        {"full_name": REPO, "default_branch": "main", "permissions": {"push": True}},
    )
    path = f"repos/{REPO}/contents/.autoco-agent.yml"
    if config is None:
        gh.remove(world.bin, path)
        return
    raw = config.encode()
    gh.put(
        world.bin,
        path,
        {"type": "file", "size": len(raw), "encoding": "base64", "content": base64.encodebytes(raw).decode()},
    )


def code(response: Any) -> str:
    return str(response.json()["error"]["code"])


def test_register_by_name_and_by_folder(api: TestClient, world: World, home: Path) -> None:
    assert api.get("/api/repos").json() == {"repos": []}
    created = api.post("/api/repos", json={"repo": "octo/other", "title": "다른 레포"})
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["repo"], body["title"], body["localPath"], body["created"]) == (
        "octo/other",
        "다른 레포",
        None,
        True,
    )
    assert body["lastCheckedAt"] is None and body["lastCheck"] is None

    folder = local_repo(world, home)
    inspected = api.post("/api/repos/inspect", json={"path": str(folder)})
    assert inspected.json() == {"path": str(folder), "repo": REPO, "branch": "dev"}
    from_folder = api.post("/api/repos", json={"path": str(folder)})
    assert from_folder.status_code == 201
    assert (from_folder.json()["repo"], from_folder.json()["localPath"]) == (REPO, str(folder))

    # 같은 레포(대소문자 달라도)는 새로 만들지 않고 바꾼다
    again = api.post("/api/repos", json={"repo": "OCTO/Other", "path": None})
    assert (again.status_code, again.json()["created"], again.json()["title"]) == (200, False, "다른 레포")
    listed = api.get("/api/repos").json()["repos"]
    assert [r["repo"] for r in listed] == ["octo/hello", "octo/other"]

    hello = next(r for r in listed if r["repo"] == REPO)
    assert api.delete(f"/api/repos/{hello['id']}").status_code == 204
    assert code(api.delete(f"/api/repos/{hello['id']}")) == "REPO_NOT_FOUND"
    assert [r["repo"] for r in api.get("/api/repos").json()["repos"]] == ["octo/other"]


def test_register_errors(api: TestClient, world: World, home: Path, tmp_path: Path) -> None:
    assert code(api.post("/api/repos", json={"repo": "nope"})) == "INVALID_REPO"
    assert code(api.post("/api/repos", json={})) == "INVALID_REQUEST"
    folder = local_repo(world, home)
    assert code(api.post("/api/repos", json={"repo": "octo/other", "path": str(folder)})) == "REPO_MISMATCH"
    assert api.post("/api/repos", json={"repo": "Octo/Hello", "path": str(folder)}).status_code == 201

    data = world.settings.data_dir
    response = api.post("/api/repos/inspect", json={"path": str(data)})
    assert (response.status_code, code(response)) == (422, "PATH_NOT_ALLOWED")
    response = api.post("/api/repos/inspect", json={"path": "/"})
    assert code(response) == "PATH_NOT_ALLOWED"
    response = api.post("/api/repos/inspect", json={"path": str(home / "missing")})
    assert (response.status_code, code(response)) == (404, "PATH_NOT_FOUND")
    (home / "plain").mkdir()
    assert code(api.post("/api/repos/inspect", json={"path": str(home / "plain")})) == "NOT_GIT_REPO"
    other = home / "code" / "gitlab"
    (other / ".git").mkdir(parents=True)
    (other / ".git" / "config").write_text('[remote "origin"]\n url = https://gitlab.com/o/r.git\n')
    assert code(api.post("/api/repos/inspect", json={"path": str(other)})) == "NOT_GITHUB_REPO"
    # 오류에는 경로를 되풀이하지 않는다
    assert str(other) not in api.post("/api/repos/inspect", json={"path": str(other)}).text


def test_folder_listing(api: TestClient, world: World, home: Path) -> None:
    local_repo(world, home)
    (home / ".secret").mkdir()
    listing = api.get("/api/fs/folders").json()
    names = [f["name"] for f in listing["folders"]]
    # 데이터 폴더(data)·숨김 폴더는 빠진다. 가짜 세계의 다른 폴더는 보인다
    assert "code" in names and "data" not in names and ".secret" not in names
    assert listing["path"] == str(home) and listing["parent"] is None
    code_dir = api.get("/api/fs/folders", params={"path": str(home / "code")}).json()
    assert code_dir["folders"] == [{"name": "hello", "path": str(home / "code" / "hello"), "isRepo": True}]
    assert code_dir["parent"] == str(home)
    assert code(api.get("/api/fs/folders", params={"path": "/"})) == "PATH_NOT_ALLOWED"


def test_check_adds_local_config_line_and_records_result(api: TestClient, world: World, home: Path) -> None:
    serve_repo(world)
    folder = local_repo(world, home)
    repo_id = api.post("/api/repos", json={"path": str(folder)}).json()["id"]

    def local_line() -> tuple[str, bool | None]:
        body = api.post(f"/api/repos/{repo_id}/check").json()
        line = next(c for c in body["result"]["checks"] if c["key"] == "localChecksConfig")
        return line["state"], line["passed"]

    assert local_line() == ("missing", None)
    (folder / ".autoco-agent.yml").write_text(CONFIG)
    assert local_line() == ("same", True)
    (folder / ".autoco-agent.yml").write_text(CONFIG.replace("npm test", "npm run test:all"))
    assert local_line() == ("differs", None)
    (folder / ".autoco-agent.yml").write_text("version: 1\nchecks: []\n")
    body = api.post(f"/api/repos/{repo_id}/check").json()
    # 로컬 파일이 틀려도 점검 통과는 기본 브랜치 기준(미리 보기)
    assert body["result"]["passed"] is True
    assert body["repo"]["lastPassed"] is True and body["repo"]["lastCheckedAt"] is not None
    assert body["repo"]["lastCheck"]["checks"][-1]["state"] == "invalid"
    serve_repo(world, config=None)
    assert local_line() == ("invalid", False)
    (folder / ".autoco-agent.yml").write_text(CONFIG)
    assert local_line() == ("localOnly", None)
    assert code(api.post("/api/repos/" + "0" * 32 + "/check")) == "REPO_NOT_FOUND"

    # 시작하기 점검도 같은 줄을 보이고, 시작하기 항목은 등록한 레포 표를 본다
    serve_repo(world)
    setup_body = api.post("/api/setup/repo-check", json={"repo": REPO}).json()
    assert setup_body["checks"][-1]["key"] == "localChecksConfig"
    item = next(i for i in api.get("/api/setup").json()["items"] if i["key"] == "repoCheck")
    assert (item["status"], item["detail"]) == ("ok", REPO)


def test_setup_check_registers_passed_repos_only(api: TestClient, world: World) -> None:
    serve_repo(world, config=None)
    assert api.post("/api/setup/repo-check", json={"repo": REPO}).json()["passed"] is False
    assert api.get("/api/repos").json()["repos"] == []
    serve_repo(world)
    body = api.post("/api/setup/repo-check", json={"repo": REPO}).json()
    assert body["passed"] is True and all(c["key"] != "localChecksConfig" for c in body["checks"])
    [row] = api.get("/api/repos").json()["repos"]
    assert (row["repo"], row["lastPassed"], row["localPath"]) == (REPO, True, None)
    # 등록한 레포가 실패하면 결과는 적지만 시작하기 항목은 다시 "해야 할 일"
    serve_repo(world, config=None)
    api.post("/api/setup/repo-check", json={"repo": REPO})
    assert api.get("/api/repos").json()["repos"][0]["lastPassed"] is False
    item = next(i for i in api.get("/api/setup").json()["items"] if i["key"] == "repoCheck")
    assert item["status"] == "action"


def test_local_folder_that_became_a_link_is_not_read(
    api: TestClient, world: World, home: Path, tmp_path: Path
) -> None:
    serve_repo(world)
    folder = local_repo(world, home)
    repo_id = api.post("/api/repos", json={"path": str(folder)}).json()["id"]
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / ".autoco-agent.yml").write_text(CONFIG)
    folder.rename(home / "code" / "moved")
    folder.symlink_to(outside)
    body = api.post(f"/api/repos/{repo_id}/check").json()
    assert body["result"]["checks"][-1]["state"] == "unreadable"

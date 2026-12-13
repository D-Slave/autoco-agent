"""앱에 저장한 검사 설정: 저장·형식 검사·초안(package.json)·레포 점검이 받아들이는지."""

from __future__ import annotations

import base64
import json
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.nodes.checks_config import ChecksConfigError, parse_config
from autoco_agent.runtime import app_checks
from tests.conftest import BASE_URL, login
from tests.fakes import github as gh
from tests.fakes.world import World, make_world

REPO = "octo/hello"
CONFIG = "version: 1\nchecks:\n  - name: 린트\n    run: npm run lint\n"


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, settings)


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def file_body(text: str) -> dict[str, Any]:
    raw = text.encode()
    return {
        "type": "file",
        "size": len(raw),
        "encoding": "base64",
        "content": base64.encodebytes(raw).decode(),
    }


def serve_package(world: World, scripts: dict[str, str], lock: str = "pnpm-lock.yaml") -> None:
    gh.put(world.bin, f"repos/{REPO}/contents", [{"name": "package.json"}, {"name": lock}, {"name": "src"}])
    gh.put(world.bin, f"repos/{REPO}/contents/package.json", file_body(json.dumps({"scripts": scripts})))


def test_suggest_from_package_scripts() -> None:
    package = json.dumps({"scripts": {"dev": "next dev", "test": "vitest", "lint": "eslint ."}}).encode()
    text = app_checks.suggest(package, {"package.json", "yarn.lock"})
    assert text is not None
    config = parse_config(text.encode())
    assert [s.run for s in config.setup] == ["yarn install --frozen-lockfile"]
    assert config.setup[0].network == ["registry.yarnpkg.com"]
    assert [(s.name, s.run) for s in config.checks] == [("lint", "yarn run lint"), ("test", "yarn run test")]
    assert app_checks.suggest(json.dumps({"scripts": {"dev": "x"}}).encode(), set()) is None
    assert app_checks.suggest(b"{not json", set()) is None
    assert app_checks.suggest(None, set()) is None


def test_write_checks_format_and_keeps_file_private(settings: Settings) -> None:
    with pytest.raises(ChecksConfigError):
        app_checks.write_config(settings, REPO, "version: 1\nchecks: []\n")
    assert not app_checks.has_config(settings, REPO)
    with pytest.raises(ChecksConfigError):
        app_checks.config_path(settings, "../etc")
    app_checks.write_config(settings, "Octo/Hello", CONFIG)
    path = settings.data_dir / "checks" / "octo" / "hello.yml"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert app_checks.read_config(settings, REPO) == CONFIG.encode()
    assert app_checks.delete_config(settings, REPO) is True
    assert app_checks.read_config(settings, REPO) is None


def test_checks_config_api_and_repo_check(api: TestClient, world: World) -> None:
    repo_id = api.post("/api/repos", json={"repo": REPO}).json()["id"]
    serve_package(world, {"lint": "eslint .", "test": "vitest"})

    # 저장한 게 없으면 package.json으로 만든 초안
    body = api.get(f"/api/repos/{repo_id}/checks-config").json()
    assert body["text"] is None and body["file"] == ".autoco-agent.yml"
    assert "pnpm install --frozen-lockfile" in body["suggestion"] and "pnpm run lint" in body["suggestion"]
    assert api.get("/api/repos").json()["repos"][0]["appChecks"] is False

    # 형식이 틀리면 400과 이유, 아무것도 저장하지 않음
    bad = api.put(f"/api/repos/{repo_id}/checks-config", json={"text": "version: 2\nchecks: []\n"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "CHECKS_CONFIG_INVALID"
    assert bad.json()["error"]["detail"]
    assert api.get(f"/api/repos/{repo_id}/checks-config").json()["text"] is None

    saved = api.put(f"/api/repos/{repo_id}/checks-config", json={"text": CONFIG})
    assert saved.status_code == 200 and saved.json()["summary"] == "setup 0개, checks 1개"
    body = api.get(f"/api/repos/{repo_id}/checks-config").json()
    assert body["text"] == CONFIG and body["suggestion"] is None
    assert api.get("/api/repos").json()["repos"][0]["appChecks"] is True

    # 레포 점검: 레포에 파일이 없어도 앱 설정이 있으면 통과
    gh.put(
        world.bin,
        f"repos/{REPO}",
        {"full_name": REPO, "default_branch": "main", "permissions": {"push": True}},
    )
    gh.remove(world.bin, f"repos/{REPO}/contents/.autoco-agent.yml")
    result = api.post(f"/api/repos/{repo_id}/check").json()["result"]
    config = next(c for c in result["checks"] if c["key"] == "checksConfig")
    assert config == {
        "key": "checksConfig",
        "passed": True,
        "detail": "앱에 저장한 설정: setup 0개, checks 1개",
    }

    assert api.delete(f"/api/repos/{repo_id}/checks-config").status_code == 204
    result = api.post(f"/api/repos/{repo_id}/check").json()["result"]
    config = next(c for c in result["checks"] if c["key"] == "checksConfig")
    assert (config["passed"], config["detail"]) == (False, "CHECKS_NOT_CONFIGURED")
    assert api.get("/api/repos/nope/checks-config").status_code == 404

"""git credential helper는 https + 설정한 호스트에만 토큰을 준다. GH_HOST는 AUTOCO_AGENT_GITHUB_URL 하나가 기준."""

from __future__ import annotations

import os
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from autoco_agent.config import Settings, load_settings
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.github import CREDENTIAL_HELPER, HOST_MISMATCH, GitHub, GitHubError

TOKEN = "gho_" + "T0k3n" * 8


def _fill(request: str, host_env: str) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": "/nonexistent",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "AUTOCO_GIT_HOST": host_env,
        "AUTOCO_GIT_TOKEN": TOKEN,
    }
    return subprocess.run(
        [
            "git",
            "-c",
            "credential.helper=",
            "-c",
            f"credential.helper={CREDENTIAL_HELPER}",
            "credential",
            "fill",
        ],
        input=request,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_helper_answers_configured_https_host() -> None:
    out = _fill("protocol=https\nhost=github.com\npath=octo/hello.git\n", "github.com")
    assert out.returncode == 0
    assert f"password={TOKEN}" in out.stdout
    assert "username=x-access-token" in out.stdout


@pytest.mark.parametrize(
    ("request_text", "host_env"),
    [
        ("protocol=https\nhost=evil.example\n", "github.com"),
        ("protocol=https\nhost=github.com.evil.example\n", "github.com"),
        ("protocol=http\nhost=github.com\n", "github.com"),
        ("protocol=https\nhost=github.com\n", ""),  # 설정한 호스트가 없으면(file:// 테스트 원격) 아무에게도
    ],
)
def test_helper_refuses_other_hosts(request_text: str, host_env: str) -> None:
    out = _fill(request_text, host_env)
    assert TOKEN not in out.stdout + out.stderr
    assert out.returncode != 0  # 질문이 꺼져 있어 git이 실패한다


def test_helper_argv_has_no_secret() -> None:
    assert TOKEN not in CREDENTIAL_HELPER and "gho_" not in CREDENTIAL_HELPER


def test_github_host_from_url(settings: Settings) -> None:
    assert replace(settings, github_url="https://github.com").github_host == "github.com"
    assert replace(settings, github_url="https://ghe.example:8443").github_host == "ghe.example:8443"
    assert replace(settings, github_url="file:///tmp/remotes").github_host is None
    assert replace(settings, github_url="http://github.com").github_host is None


def test_load_settings_rejects_insecure_github_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOCO_AGENT_GITHUB_URL", "http://github.com")
    with pytest.raises(ValueError, match="https"):
        load_settings()
    monkeypatch.setenv("AUTOCO_AGENT_GITHUB_URL", "https://user:pw@github.com")
    with pytest.raises(ValueError):
        load_settings()
    monkeypatch.setenv("AUTOCO_AGENT_GITHUB_URL", "https://GitHub.COM/")
    assert load_settings().github_host == "github.com"


def _ctx(settings: Settings, tmp_path: Path) -> StepContext:
    return StepContext(
        settings=settings,
        run_id="r" * 32,
        step_id="s" * 32,
        node_id="n",
        work_dir=tmp_path,
        run_inputs={},
        permissions=frozenset(),
        _sink=lambda *_: None,
    )


async def test_gh_host_mismatch_is_refused(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    github = GitHub(_ctx(replace(settings, github_url="https://github.com"), tmp_path))
    monkeypatch.setenv("GH_HOST", "ghe.example")
    with pytest.raises(GitHubError) as caught:
        await github.token()
    assert (caught.value.kind, caught.value.detail) == ("not_configured", HOST_MISMATCH)
    monkeypatch.setenv("GH_HOST", "GitHub.com")
    assert github._gh_env({})["GH_HOST"] == "github.com"
    monkeypatch.delenv("GH_HOST")
    assert github._gh_env({})["GH_HOST"] == "github.com"


def test_test_sandbox_write_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("AUTOCO_AGENT_TEST_SANDBOX_WRITE", raising=False)
    assert load_settings().sandbox_extra_write == ()
    monkeypatch.setenv("AUTOCO_AGENT_TEST_SANDBOX_WRITE", str(tmp_path))
    assert load_settings().sandbox_extra_write == (tmp_path,)
    for bad in ("relative/dir", "/", str(Path.home()), str(tmp_path / "missing")):
        monkeypatch.setenv("AUTOCO_AGENT_TEST_SANDBOX_WRITE", bad)
        with pytest.raises(ValueError, match="AUTOCO_AGENT_TEST_SANDBOX_WRITE"):
            load_settings()

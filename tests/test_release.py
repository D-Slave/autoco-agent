"""배포 준비(P2 태스크 4): 버전 하나, 설치 형태, 해시 잠금, 묶음 스크립트의 태그 확인."""

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import autoco_agent
from tests.conftest import ORIGIN

ROOT = Path(__file__).resolve().parent.parent
REQUIREMENT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+)")


def pyproject_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as f:
        version: str = tomllib.load(f)["project"]["version"]
    return version


def test_version_comes_from_pyproject() -> None:
    assert autoco_agent.__version__ == pyproject_version()


def test_install_kind_follows_release_marker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert autoco_agent.install_kind() == "git"
    marker = tmp_path / "RELEASE"
    monkeypatch.setattr(autoco_agent, "RELEASE_MARKER", marker)
    assert autoco_agent.install_kind() == "git"
    marker.write_text("0.2.0\n")
    assert autoco_agent.install_kind() == "release"


def test_app_endpoint_needs_session(client: TestClient, authed: TestClient) -> None:
    body = authed.get("/api/app").json()
    assert body == {"version": pyproject_version(), "install": "git"}
    authed.cookies.clear()
    assert authed.get("/api/app", headers={"Origin": ORIGIN}).status_code == 401


def locked(name: str) -> dict[str, tuple[str, int]]:
    """잠금 파일의 패키지마다 (버전, 해시 수)."""
    result: dict[str, tuple[str, int]] = {}
    current = ""
    for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
        match = REQUIREMENT.match(line)
        if match:
            current = match.group(1).lower().replace("_", "-")
            result[current] = (match.group(2), 0)
        elif line.strip().startswith("--hash=sha256:") and current:
            version, count = result[current]
            result[current] = (version, count + 1)
    return result


@pytest.mark.parametrize("name", ["requirements.lock", "requirements-dev.lock"])
def test_lock_files_pin_every_package_with_hashes(name: str) -> None:
    packages = locked(name)
    assert {"fastapi", "uvicorn", "setuptools", "wheel"} <= set(packages)
    assert all(count > 0 for _version, count in packages.values()), packages


def test_runtime_and_dev_locks_agree() -> None:
    runtime, dev = locked("requirements.lock"), locked("requirements-dev.lock")
    assert set(runtime) <= set(dev)
    assert {name: runtime[name][0] for name in runtime} == {name: dev[name][0] for name in runtime}


def test_run_sh_installs_with_hashes() -> None:
    text = (ROOT / "run.sh").read_text(encoding="utf-8")
    assert text.count("--require-hashes -r requirements.lock") == 2
    assert text.count("--no-deps --no-build-isolation -e .") == 2
    assert "uv.lock" not in text


def test_package_script_rejects_tag_that_differs_from_version(tmp_path: Path) -> None:
    result = subprocess.run(
        [str(ROOT / "scripts" / "package.sh"), "--tag", "v999.0.0", str(tmp_path / "out")],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 1
    assert f"v{pyproject_version()}" in result.stderr
    assert not (tmp_path / "out").exists()


def run_script(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(ROOT / "scripts" / args[0]), *args[1:]],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        cwd=ROOT,
    )


def test_changelog_section_is_the_release_notes(tmp_path: Path) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# 변경 기록\n\n## [1.2.0] - 2026-01-02\n\n- 새것\n\n### 고침\n- 하나\n\n## [1.1.0]\n\n- 옛것\n\n## [1.0.0]\n\n",
        encoding="utf-8",
    )
    result = run_script("changelog.sh", "1.2.0", str(changelog))
    assert result.returncode == 0, result.stderr
    assert result.stdout == "- 새것\n\n### 고침\n- 하나\n"
    assert run_script("changelog.sh", "1.1.0", str(changelog)).stdout == "- 옛것\n"
    for missing in ("1.0.0", "1.2", "9.9.9"):
        failed = run_script("changelog.sh", missing, str(changelog))
        assert failed.returncode == 1 and failed.stdout == "", missing


def test_current_version_has_a_changelog_section() -> None:
    version = pyproject_version()
    result = run_script("package.sh", "--tag", f"v{version}", "--check-only")
    assert result.returncode == 0, result.stderr
    assert f"v{version}" in result.stdout

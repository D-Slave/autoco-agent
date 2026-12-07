"""환경 점검의 OS 표시와 설치 안내(macOS·Linux)."""

from __future__ import annotations

import pytest

from autoco_agent.runtime import environment


def test_os_info_macos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(environment.sys, "platform", "darwin")
    monkeypatch.setattr(environment.platform, "mac_ver", lambda: ("26.1", ("", "", ""), "arm64"))
    assert environment.os_info() == {"name": "macOS", "version": "26.1", "supported": True}
    assert "brew install gh" in environment.install_hint("gh")
    assert "xcode-select" in environment.install_hint("git")


def test_os_info_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(environment.sys, "platform", "linux")
    monkeypatch.setattr(
        environment.platform, "freedesktop_os_release", lambda: {"PRETTY_NAME": "Ubuntu 24.04.3 LTS"}
    )
    assert environment.os_info() == {"name": "Linux", "version": "Ubuntu 24.04.3 LTS", "supported": True}
    assert "apt" in environment.install_hint("gh") and "apt" in environment.install_hint("git")

    def missing() -> dict[str, str]:
        raise OSError("no os-release")

    monkeypatch.setattr(environment.platform, "freedesktop_os_release", missing)
    monkeypatch.setattr(environment.platform, "release", lambda: "6.8.0")
    assert environment.os_info()["version"] == "6.8.0"


def test_os_info_other(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(environment.sys, "platform", "win32")
    monkeypatch.setattr(environment.platform, "system", lambda: "Windows")
    assert environment.os_info() == {"name": "Windows", "version": None, "supported": False}

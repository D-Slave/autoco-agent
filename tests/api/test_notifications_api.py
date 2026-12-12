"""알림 설정·시험 보내기 API와 실행 → 데스크톱 알림(P2 API 2장)."""

from __future__ import annotations

import shutil
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.runtime.notify import channels
from autoco_agent.runtime.notify.envfile import SLACK_ENV
from tests.conftest import BASE_URL, login
from tests.fakes.nodes import chain, fake_registry

FAKES = Path(__file__).resolve().parents[1] / "fakes" / "bin"
URL = "https://hooks.slack.com/services/T000/B000/abcdefghijklmnopqrstWXYZ"


@pytest.fixture
def fake_bin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shutil.copy2(FAKES / "osascript", bin_dir / "osascript")
    tool = channels.DesktopTool("osascript", str(bin_dir / "osascript"))
    monkeypatch.setattr(channels, "find_desktop_tool", lambda *_a, **_k: tool)
    return bin_dir


@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings, registry=fake_registry()), base_url=BASE_URL) as client:
        login(client, settings)
        yield client


def calls(bin_dir: Path) -> list[list[str]]:
    root = bin_dir / "notify"
    if not root.exists():
        return []
    return [
        (p / "args").read_bytes().decode().split("\0")[:-1]
        for p in sorted(root.iterdir(), key=lambda p: int(p.name))
        if (p / "args").exists()  # 가짜가 아직 쓰는 중인 호출은 세지 않는다
    ]


def write_env(settings: Settings, text: str, mode: int = 0o600) -> None:
    path = settings.data_dir / "env"
    path.write_text(text)
    path.chmod(mode)


def test_defaults_without_tools_or_slack(api: TestClient) -> None:
    body = api.get("/api/notifications/settings").json()
    assert body["events"] == {
        "waitingHuman": True,
        "failed": True,
        "succeeded": True,
        "rejectedOrCancelled": False,
        "labelTriggered": False,
        "budgetExceeded": True,
        "budgetWarning": True,
    }
    desktop = body["channels"]["desktop"]
    assert desktop["enabled"] is True
    assert desktop["available"] is False
    assert desktop["hint"]
    slack = body["channels"]["slack"]
    assert slack == {
        "enabled": True,
        "configured": False,
        "source": None,
        "suffix": None,
        "problem": None,
        "envFile": slack["envFile"],
    }
    assert slack["envFile"].endswith("/env")
    assert body["lastFailure"] is None


def test_update_is_partial_and_strict(api: TestClient) -> None:
    updated = api.put(
        "/api/notifications/settings",
        json={"events": {"succeeded": False}, "channels": {"slack": {"enabled": False}}},
    ).json()
    assert updated["events"]["succeeded"] is False
    assert updated["events"]["waitingHuman"] is True
    assert updated["channels"]["slack"]["enabled"] is False
    assert updated["channels"]["desktop"]["enabled"] is True
    assert api.get("/api/notifications/settings").json()["events"]["succeeded"] is False

    assert api.put("/api/notifications/settings", json={"events": {"nope": True}}).status_code == 422
    assert (
        api.put("/api/notifications/settings", json={"channels": {"slack": {"url": URL}}}).status_code == 422
    )
    assert api.put("/api/notifications/settings", json={"events": {"failed": "yes"}}).status_code == 422


def test_slack_status_shows_source_and_suffix_but_never_the_url(
    api: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_env(settings, f"{SLACK_ENV}={URL}\n")
    response = api.get("/api/notifications/settings")
    slack = response.json()["channels"]["slack"]
    assert (slack["configured"], slack["source"], slack["suffix"]) == (True, "file", "WXYZ")
    assert URL not in response.text
    assert "abcdefghijkl" not in response.text

    write_env(settings, f"{SLACK_ENV}={URL}\n", 0o644)
    slack = api.get("/api/notifications/settings").json()["channels"]["slack"]
    assert (slack["configured"], slack["problem"]) == (False, "bad_permissions")

    monkeypatch.setenv(SLACK_ENV, URL.replace("WXYZ", "ENV1"))
    slack = api.get("/api/notifications/settings").json()["channels"]["slack"]
    assert (slack["source"], slack["suffix"]) == ("env", "ENV1")


def test_test_send_desktop_and_errors(api: TestClient, settings: Settings, fake_bin: Path) -> None:
    assert api.post("/api/notifications/test", json={"channel": "desktop"}).status_code == 204
    assert calls(fake_bin)[0][-2:] == ["autoco-agent 알림 시험", "알림이 이렇게 보입니다."]

    (fake_bin / "notify-fail").write_text("denied\n")
    failed = api.post("/api/notifications/test", json={"channel": "desktop"})
    assert failed.status_code == 502
    assert failed.json()["error"]["code"] == "NOTIFY_FAILED"
    assert failed.json()["error"]["channel"] == "desktop"
    assert failed.json()["error"]["detail"] == "osascript 종료 코드 1: denied"
    assert api.get("/api/notifications/settings").json()["lastFailure"]["channel"] == "desktop"

    missing = api.post("/api/notifications/test", json={"channel": "slack"})
    assert missing.status_code == 409
    assert missing.json()["error"] == {
        "code": "SLACK_NOT_CONFIGURED",
        "message": missing.json()["error"]["message"],
        "reason": "missing",
    }
    write_env(settings, f"{SLACK_ENV}={URL}\n", 0o640)
    assert api.post("/api/notifications/test", json={"channel": "slack"}).json()["error"]["reason"] == (
        "bad_permissions"
    )
    assert api.post("/api/notifications/test", json={"channel": "email"}).status_code == 422


def test_slack_test_send_posts_to_the_webhook(
    api: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_env(settings, f"{SLACK_ENV}={URL}\n")
    sent: list[str] = []

    def fake_post(url: str, payload: bytes) -> int:
        sent.append(url)
        return 500

    monkeypatch.setattr(channels, "_post", fake_post)
    failed = api.post("/api/notifications/test", json={"channel": "slack"})
    assert failed.status_code == 502
    assert failed.json()["error"]["detail"] == "Slack 응답 HTTP 500"
    assert sent == [URL]
    assert URL not in failed.text


def test_waiting_run_sends_a_desktop_notification(api: TestClient, fake_bin: Path) -> None:
    flow_id = api.post("/api/flows", json={"name": "승인 흐름", "graph": chain("t.human")}).json()["id"]
    run_id = api.post(
        f"/api/flows/{flow_id}/runs", json={"inputs": {"repo": "octo/hello", "issue": 3}}
    ).json()["id"]
    for _ in range(250):
        if calls(fake_bin):
            break
        time.sleep(0.02)
    first = calls(fake_bin)
    assert len(first) == 1
    assert first[0][-2] == "autoco-agent · 승인 대기"
    assert first[0][-1] == f"승인 흐름 · octo/hello#3\nhttp://127.0.0.1:7357/runs/detail/?id={run_id}"

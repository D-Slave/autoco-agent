"""업데이트 안내(P2 설계 6.3, API 4장): 태그 읽기·비교, 꺼지는 경우, 하루 한 번·실패 뒤 다시, API(가짜 gh)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import autoco_agent
from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.db.engine import create_db_engine, migrate
from autoco_agent.runtime import update
from autoco_agent.runtime.github_api import GitHubApiError
from autoco_agent.runtime.notify.notifier import put_value
from tests.conftest import BASE_URL, login
from tests.fakes import github as gh
from tests.fakes.world import World, make_world

LATEST = f"repos/{update.UPDATE_REPO}/releases/latest"


class FakeApi:
    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.calls: list[str] = []

    async def get(self, path: str) -> Any:
        self.calls.append(path)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, GitHubApiError):
            raise answer
        return answer


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture(autouse=True)
def _no_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(update.NO_UPDATE_CHECK_ENV, raising=False)


@pytest.fixture
def release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """릴리스 묶음처럼(표시 파일이 있음)."""
    marker = tmp_path / "RELEASE"
    marker.write_text("0.2.0\n")
    monkeypatch.setattr(autoco_agent, "RELEASE_MARKER", marker)


@pytest.fixture
def db(settings: Settings) -> Any:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = create_db_engine(settings.db_path)
    migrate(engine)
    yield engine
    engine.dispose()


def test_tags_and_comparison() -> None:
    assert update.version_of_tag("v0.2.1") == "0.2.1"
    assert update.version_of_tag("v01.2.3") == "1.2.3"
    for bad in ("0.2.1", "v0.2", "v0.2.1-rc.1", "v0.2.1\n", "https://x/v1.0.0", None, 3):
        assert update.version_of_tag(bad) is None
    assert update.is_newer("0.10.0", "0.9.9") is True
    assert update.is_newer("0.2.0", "0.2.0") is False
    assert update.is_newer("0.1.9", "0.2.0") is False
    assert update.is_newer("0.3.0", "0.0.0+dev") is False
    assert update.is_newer(None, "0.2.0") is False


def test_disabled_reasons(
    settings: Settings, db: Any, monkeypatch: pytest.MonkeyPatch, release: None
) -> None:
    assert update.disabled_reason(settings, db) is None
    ghe = replace(settings, github_url="https://ghe.example.com")
    assert update.disabled_reason(ghe, db) == "host"
    monkeypatch.setenv(update.NO_UPDATE_CHECK_ENV, "1")
    assert update.disabled_reason(settings, db) == "env"
    put_value(db, update.ENABLED_KEY, False)
    assert update.disabled_reason(settings, db) == "setting"


def test_git_checkout_is_off_until_turned_on(settings: Settings, db: Any) -> None:
    assert autoco_agent.install_kind() == "git"
    assert update.disabled_reason(settings, db) == "git"
    put_value(db, update.ENABLED_KEY, True)
    assert update.disabled_reason(settings, db) is None


async def test_check_once_a_day_and_report(settings: Settings, db: Any, release: None) -> None:
    clock = Clock()
    api = FakeApi({"tag_name": "v0.2.1", "html_url": "https://evil.example/x"})
    checker = update.UpdateChecker(settings, db, api=api, clock=clock, current="0.2.0")
    await checker.check()
    report = checker.report()
    assert report == {
        "current": "0.2.0",
        "latest": "0.2.1",
        "newer": True,
        "url": "https://github.com/D-Slave/autoco-agent/releases/tag/v0.2.1",
        "checkedAt": clock.now.isoformat(),
        "enabled": True,
        "disabledReason": None,
        "dismissed": False,
    }
    assert api.calls == [LATEST]

    clock.now += timedelta(hours=23)
    await checker.check()
    assert len(api.calls) == 1
    await checker.check(force=True)
    assert len(api.calls) == 2
    clock.now += timedelta(hours=25)
    await checker.check()
    assert len(api.calls) == 3

    checker.dismiss("0.2.1")
    assert checker.report()["dismissed"] is True
    checker.dismiss("0.2.0")
    assert checker.report()["dismissed"] is False


async def test_failures_keep_last_answer_and_retry_after_an_hour(
    settings: Settings, db: Any, release: None
) -> None:
    clock = Clock()
    api = FakeApi(
        {"tag_name": "v0.3.0"}, GitHubApiError("rate_limited"), {"tag_name": "nope"}, {"tag_name": "v0.3.1"}
    )
    checker = update.UpdateChecker(settings, db, api=api, clock=clock, current="0.2.0")
    await checker.check()
    clock.now += timedelta(days=2)
    await checker.check()
    assert checker.report()["latest"] == "0.3.0"
    clock.now += timedelta(minutes=30)
    await checker.check()
    assert len(api.calls) == 2
    clock.now += timedelta(minutes=31)
    await checker.check()  # 모양이 틀린 태그도 실패로 친다
    assert len(api.calls) == 3
    assert checker.report()["latest"] == "0.3.0"
    clock.now += timedelta(hours=1)
    await checker.check()
    assert checker.report()["latest"] == "0.3.1"


async def test_no_release_yet_and_disabled(settings: Settings, db: Any, release: None) -> None:
    api = FakeApi(GitHubApiError("not_found"))
    checker = update.UpdateChecker(settings, db, api=api, clock=Clock(), current="0.2.0")
    await checker.check()
    report = checker.report()
    assert (report["latest"], report["newer"], report["url"], report["enabled"]) == (None, None, None, True)
    assert report["checkedAt"] is not None

    checker.set_enabled(False)
    await checker.check(force=True)
    assert len(api.calls) == 1
    off = checker.report()
    assert (off["enabled"], off["disabledReason"], off["checkedAt"]) == (False, "setting", None)


async def test_loop_checks_after_start_and_on_kick(settings: Settings, db: Any, release: None) -> None:
    api = FakeApi({"tag_name": "v0.2.1"})
    checker = update.UpdateChecker(settings, db, api=api, current="0.2.0")
    await checker.start(first_delay=0.01)
    try:
        for _ in range(200):
            if api.calls:
                break
            await asyncio.sleep(0.01)
        assert len(api.calls) == 1
        checker.kick()  # 환경 점검 새로고침: 하루가 안 지났어도 다시
        for _ in range(200):
            if len(api.calls) == 2:
                break
            await asyncio.sleep(0.01)
        assert len(api.calls) == 2
    finally:
        await checker.stop()


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, settings)


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def test_update_api_with_fake_gh(api: TestClient, world: World) -> None:
    body = api.get("/api/update").json()
    assert (body["enabled"], body["disabledReason"], body["latest"]) == (False, "git", None)
    assert body["current"] == autoco_agent.__version__

    gh.put(world.bin, LATEST, {"tag_name": "v999.0.0"})
    on = api.put("/api/update/settings", json={"enabled": True})
    assert on.status_code == 200 and on.json()["enabled"] is True
    checker = api.app.state.services.updater  # type: ignore[attr-defined]
    api.portal.call(checker.check, True)  # type: ignore[union-attr]
    body = api.get("/api/update").json()
    assert (body["latest"], body["newer"], body["dismissed"]) == ("999.0.0", True, False)

    assert api.post("/api/update/dismiss", json={"version": "999.0.0"}).json()["dismissed"] is True
    for bad in (
        {"version": "v999.0.0"},
        {"version": "1.2"},
        {"version": "1.2.3\n"},
        {"version": 1},
        {"version": "1.2.3", "x": 1},
    ):
        assert api.post("/api/update/dismiss", json=bad).status_code == 422
    assert api.put("/api/update/settings", json={"enabled": "no"}).status_code == 422
    assert api.put("/api/update/settings", json={"enabled": False}).json()["latest"] is None

"""알림(P2 설계 3장): 환경변수 파일, 알림 글, 보내는 길, 알림기(한 번만·묶기·실패 기록)."""

from __future__ import annotations

import asyncio
import http.server
import json
import os
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine
from sqlmodel import Session

from autoco_agent.config import Settings
from autoco_agent.db.engine import create_db_engine, migrate
from autoco_agent.db.flows import new_id
from autoco_agent.db.models import RunEventRow, RunRow, StepRow
from autoco_agent.runtime.notify import channels
from autoco_agent.runtime.notify.envfile import (
    SLACK_ENV,
    parse_env_file,
    slack_config,
    valid_slack_url,
)
from autoco_agent.runtime.notify.message import Message, Notice, grouped, single, slack_escape
from autoco_agent.runtime.notify.notifier import (
    Channel,
    Notifier,
    last_failure,
    save_preferences,
)

FAKES = Path(__file__).resolve().parents[1] / "fakes" / "bin"
URL = "https://hooks.slack.com/services/T000/B000/abcdefghijklmnopqrstWXYZ"


# ── 환경변수 파일 ──────────────────────────────────────────────────────────────


def write_env(data_dir: Path, text: str, mode: int = 0o600) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "env"
    path.write_text(text)
    path.chmod(mode)
    return path


def test_slack_url_shape() -> None:
    assert valid_slack_url(URL)
    for bad in (
        "http://hooks.slack.com/services/T/B/x",
        "https://hooks.slack.com.evil.example/services/T/B/x",
        "https://user@hooks.slack.com/services/T/B/x",
        "https://hooks.slack.com:8443/services/T/B/x",
        "https://hooks.slack.com/services/",
        "https://hooks.slack.com/services/T/B/x?redirect=1",
        "https://example.com/services/T/B/x",
        URL + " ",
    ):
        assert not valid_slack_url(bad), bad


def test_parse_env_file_lines() -> None:
    text = "# 주석\n\nexport A=1\nB = 'two'\nC=\"three\"\nD=a=b\nnoequals\nB=again\nE='mismatch\"\n"
    assert parse_env_file(text) == {"A": "1", "B": "again", "C": "three", "D": "a=b", "E": "'mismatch\""}


def test_env_var_wins_over_file(tmp_path: Path) -> None:
    write_env(tmp_path, f"{SLACK_ENV}={URL}\n")
    other = URL.replace("WXYZ", "QQQQ")
    config = slack_config(tmp_path, {SLACK_ENV: other})
    assert (config.url, config.source, config.suffix) == (other, "env", "QQQQ")
    assert slack_config(tmp_path, {SLACK_ENV: "https://evil.example/x"}).problem == "bad_url"


def test_env_file_is_read_each_time_and_only_its_key(tmp_path: Path) -> None:
    assert slack_config(tmp_path, {}).problem == "missing"
    write_env(tmp_path, f"OTHER=1\n{SLACK_ENV}='{URL}'\n")
    config = slack_config(tmp_path, {})
    assert (config.url, config.source, config.problem) == (URL, "file", None)
    write_env(tmp_path, "OTHER=1\n")
    assert slack_config(tmp_path, {}).problem == "missing"
    write_env(tmp_path, f"{SLACK_ENV}=https://example.com/hook\n")
    assert slack_config(tmp_path, {}).problem == "bad_url"


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o660, 0o666])
def test_env_file_with_wide_permissions_is_not_read(tmp_path: Path, mode: int) -> None:
    write_env(tmp_path, f"{SLACK_ENV}={URL}\n", mode)
    config = slack_config(tmp_path, {})
    assert (config.url, config.problem) == (None, "bad_permissions")


def test_env_file_symlink_and_size_are_refused(tmp_path: Path) -> None:
    real = write_env(tmp_path / "real", f"{SLACK_ENV}={URL}\n")
    tmp_path.joinpath("data").mkdir()
    (tmp_path / "data" / "env").symlink_to(real)
    assert slack_config(tmp_path / "data", {}).problem == "symlink"
    write_env(tmp_path / "big", "#" * (64 * 1024 + 1))
    assert slack_config(tmp_path / "big", {}).problem == "too_large"


def test_env_file_owned_by_someone_else_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_env(tmp_path, f"{SLACK_ENV}={URL}\n")
    monkeypatch.setattr(os, "getuid", lambda: os.stat(tmp_path).st_uid + 1)
    assert slack_config(tmp_path, {}).problem == "not_owner"


# ── 알림 글 ──────────────────────────────────────────────────────────────────


def test_message_has_only_safe_fields_and_escapes_flow_name() -> None:
    notice = Notice(
        kind="failed",
        run_id="r1",
        flow_name="<!channel> & <https://evil|클릭>",
        repo="octo/hello",
        issue=3,
        pr=7,
        error_title="검사가 실패했습니다",
    )
    message = single(notice, 7357)
    assert message.title == "autoco-agent · 실패: 검사가 실패했습니다"
    assert message.lines == (
        "<!channel> & <https://evil|클릭> · octo/hello#3 · PR #7",
        "http://127.0.0.1:7357/runs/detail/?id=r1",
    )
    assert "<!channel>" not in message.slack
    assert "&lt;!channel&gt; &amp; &lt;https://evil|클릭&gt;" in message.slack
    assert message.slack.endswith("<http://127.0.0.1:7357/runs/detail/?id=r1|실행 보기>")
    assert slack_escape("a<b>&") == "a&lt;b&gt;&amp;"


def test_long_flow_names_are_cut_and_groups_list_five() -> None:
    long = single(Notice(kind="succeeded", run_id="r", flow_name="가" * 150), 1)
    assert len(long.lines[0]) == 100
    notices = [Notice(kind="succeeded", run_id=f"r{i}", flow_name=f"흐름{i}") for i in range(7)]
    message = grouped(notices, 7357)
    assert message.title == "autoco-agent · 성공 7건"
    assert message.lines[0] == "흐름0, 흐름1, 흐름2, 흐름3, 흐름4 외 2개"


# ── 보내는 길 ─────────────────────────────────────────────────────────────────


def fake_tool(tmp_path: Path, name: str = "osascript") -> channels.DesktopTool:
    target = tmp_path / "bin"
    target.mkdir(exist_ok=True)
    shutil.copy2(FAKES / name, target / name)
    return channels.DesktopTool(name, str(target / name))


def recorded(bin_dir: Path) -> list[list[str]]:
    root = bin_dir / "notify"
    if not root.exists():
        return []
    calls = sorted((p for p in root.iterdir() if (p / "args").exists()), key=lambda p: int(p.name))
    return [(call / "args").read_bytes().decode().split("\0")[:-1] for call in calls]


def test_desktop_passes_text_only_as_arguments(tmp_path: Path) -> None:
    message = Message("autoco-agent · 승인 대기", ('" & do shell script "touch /tmp/x" & "', "주소"), "")
    osa = fake_tool(tmp_path, "osascript")
    asyncio.run(channels.send_desktop(osa, message, os.environ["PATH"]))
    args = recorded(tmp_path / "bin")[0]
    assert args[:6] == ["-e", "on run argv", "-e", channels.APPLESCRIPT[1], "-e", "end run"]
    assert args[6:] == [message.title, message.body]

    linux = fake_tool(tmp_path, "notify-send")
    asyncio.run(channels.send_desktop(linux, Message("t", ("-u critical",), ""), os.environ["PATH"]))
    assert recorded(tmp_path / "bin")[1] == ["--app-name=autoco-agent", "--", "t", "-u critical"]


def test_desktop_failure_is_reported(tmp_path: Path) -> None:
    tool = fake_tool(tmp_path)
    (tmp_path / "bin" / "notify-fail").write_text("not allowed\n")
    with pytest.raises(channels.NotifyError) as error:
        asyncio.run(channels.send_desktop(tool, Message("t", ("b",), ""), os.environ["PATH"]))
    assert error.value.detail == "osascript 종료 코드 1: not allowed"


def test_desktop_tool_name_by_platform() -> None:
    assert channels.desktop_tool_name("darwin") == "osascript"
    assert channels.desktop_tool_name("linux") == "notify-send"
    assert channels.desktop_tool_name("win32") is None
    assert "libnotify" in channels.desktop_hint("linux")


@pytest.fixture
def slack_server() -> Iterator[tuple[str, list[dict[str, Any]]]]:
    received: list[dict[str, Any]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append({"path": self.path, "body": json.loads(body)})
            if self.path.startswith("/redirect"):
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
            else:
                self.send_response(404 if self.path.startswith("/gone") else 200)
            self.end_headers()

        def log_message(self, *_args: Any) -> None:
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", received
    server.shutdown()


def test_slack_post_does_not_follow_redirects(slack_server: tuple[str, list[dict[str, Any]]]) -> None:
    base, received = slack_server
    assert channels._post(f"{base}/ok", b'{"text": "hi"}') == 200
    assert channels._post(f"{base}/redirect", b'{"text": "hi"}') == 302
    assert channels._post(f"{base}/gone", b'{"text": "hi"}') == 404
    assert [r["path"] for r in received] == ["/ok", "/redirect", "/gone"]


def test_send_slack_checks_url_and_hides_it(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, bytes]] = []

    def fake_post(url: str, payload: bytes) -> int:
        sent.append((url, payload))
        return 404

    monkeypatch.setattr(channels, "_post", fake_post)
    with pytest.raises(channels.NotifyError) as bad:
        asyncio.run(channels.send_slack("https://example.com/services/x", Message("t", ("b",), "s")))
    assert "example.com" not in bad.value.detail
    assert sent == []
    with pytest.raises(channels.NotifyError) as failed:
        asyncio.run(channels.send_slack(URL, Message("t", ("b",), "slack text")))
    assert failed.value.detail == "Slack 응답 HTTP 404"
    assert json.loads(sent[0][1]) == {"text": "slack text"}

    def broken(url: str, payload: bytes) -> int:
        raise OSError(f"cannot reach {url}")

    monkeypatch.setattr(channels, "_post", broken)
    with pytest.raises(channels.NotifyError) as offline:
        asyncio.run(channels.send_slack(URL, Message("t", ("b",), "s")))
    assert URL not in offline.value.detail


# ── 알림기 ──────────────────────────────────────────────────────────────────


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Engine]:
    engine = create_db_engine(tmp_path / "data.db")
    migrate(engine)
    yield engine
    engine.dispose()


def add_run(
    db: Engine,
    status: str,
    *,
    steps: list[dict[str, Any]] | None = None,
    trigger: dict[str, Any] | None = None,
    name: str = "예제 흐름",
    inputs: dict[str, Any] | None = None,
) -> str:
    run = RunRow(
        id=new_id(),
        flow_id="f",
        flow_name=name,
        flow_version=1,
        graph_json="{}",
        inputs_json=json.dumps(inputs if inputs is not None else {"repo": "octo/hello", "issue": 3}),
        status=status,
        trigger_json=json.dumps(trigger) if trigger else None,
    )
    rows = [
        StepRow(
            id=step.get("id", new_id()),
            run_id=run.id,
            node_id=step.get("node", f"n{i}"),
            node_type="t",
            type_version=1,
            position=i,
            status=step["status"],
            error_code=step.get("error"),
            outputs_json=json.dumps(step["outputs"]) if "outputs" in step else None,
        )
        for i, step in enumerate(steps or [])
    ]
    with Session(db, expire_on_commit=False) as session:
        session.add(run)
        session.add_all(rows)
        session.commit()
    emit(db, run.id, status)
    return run.id


def emit(db: Engine, run_id: str, status: str) -> None:
    with Session(db) as session:
        session.add(
            RunEventRow(
                run_id=run_id, kind="run", data_json=json.dumps({"run": {"id": run_id, "status": status}})
            )
        )
        session.commit()


def set_status(db: Engine, run_id: str, status: str) -> None:
    with Session(db) as session:
        run = session.get(RunRow, run_id)
        assert run is not None
        run.status = status
        session.add(run)
        session.commit()
    emit(db, run_id, status)


class Recorder:
    def __init__(self) -> None:
        self.sent: list[tuple[Channel, Message]] = []
        self.fail: set[Channel] = set()

    async def __call__(self, channel: Channel, message: Message) -> None:
        if channel in self.fail:
            raise channels.NotifyError(f"{channel} down")
        self.sent.append((channel, message))

    def titles(self, channel: Channel = "desktop") -> list[str]:
        return [m.title for c, m in self.sent if c == channel]


def make_notifier(db: Engine, tmp_path: Path, recorder: Recorder, clock: Clock) -> Notifier:
    settings = Settings(data_dir=tmp_path, port=7357, seed_example_flow=False)
    notifier = Notifier(settings, db, sender=recorder, clock=clock)
    return notifier


def run_pass(notifier: Notifier) -> None:
    asyncio.run(notifier.process())


def started(notifier: Notifier) -> None:
    async def go() -> None:
        await notifier.start()
        await notifier.stop()

    asyncio.run(go())


def test_skips_history_then_notifies_each_event_once(db: Engine, tmp_path: Path) -> None:
    add_run(db, "SUCCEEDED")  # 처음 켜기 전의 사건은 알리지 않는다
    recorder, clock = Recorder(), Clock()
    notifier = make_notifier(db, tmp_path, recorder, clock)
    started(notifier)
    run_pass(notifier)
    assert recorder.sent == []

    waiting_step = new_id()
    run_id = add_run(
        db,
        "WAITING_HUMAN",
        steps=[
            {"status": "SUCCEEDED", "outputs": {"pr": {"number": 7, "url": "u"}}},
            {"id": waiting_step, "status": "WAITING_HUMAN"},
        ],
    )
    emit(db, run_id, "WAITING_HUMAN")  # 같은 사건이 또 와도 한 번
    run_pass(notifier)
    assert recorder.titles() == ["autoco-agent · 승인 대기"]
    assert recorder.titles("slack") == ["autoco-agent · 승인 대기"]
    message = recorder.sent[0][1]
    assert message.lines[0] == "예제 흐름 · octo/hello#3 · PR #7"
    assert message.lines[1] == f"http://127.0.0.1:7357/runs/detail/?id={run_id}"

    # 서버를 다시 켜도(새 알림기) 이미 보낸 것은 다시 보내지 않는다
    again = make_notifier(db, tmp_path, recorder, clock)
    started(again)
    emit(db, run_id, "WAITING_HUMAN")
    run_pass(again)
    assert len(recorder.titles()) == 1


def test_failed_message_uses_error_title_not_detail(db: Engine, tmp_path: Path) -> None:
    recorder, clock = Recorder(), Clock()
    notifier = make_notifier(db, tmp_path, recorder, clock)
    started(notifier)
    add_run(
        db,
        "FAILED",
        steps=[{"status": "FAILED", "error": "CHECKS_FAILED"}],
        inputs={"repo": "octo/hello", "issue": 3, "title": "이슈 제목 비밀"},
    )
    run_pass(notifier)
    (_, message), _slack = recorder.sent
    assert message.title.startswith("autoco-agent · 실패: ")
    assert "이슈 제목 비밀" not in message.body + message.slack + message.title


def test_event_and_channel_switches(db: Engine, tmp_path: Path) -> None:
    recorder, clock = Recorder(), Clock()
    notifier = make_notifier(db, tmp_path, recorder, clock)
    started(notifier)
    add_run(db, "CANCELLED")  # 기본은 끔
    add_run(db, "QUEUED", trigger={"kind": "label", "label": "autoco"})  # 기본은 끔
    run_pass(notifier)
    assert recorder.sent == []

    save_preferences(
        db, {"rejectedOrCancelled": True, "labelTriggered": True, "succeeded": False}, {"slack": False}
    )
    add_run(db, "REJECTED")
    add_run(db, "QUEUED", trigger={"kind": "label", "label": "autoco"})
    add_run(db, "QUEUED")  # 수동 실행의 시작은 알리지 않는다
    add_run(db, "SUCCEEDED")
    run_pass(notifier)
    assert recorder.titles() == ["autoco-agent · 반려됨", "autoco-agent · 라벨로 시작"]
    assert recorder.titles("slack") == []


def test_bursts_within_a_minute_are_grouped(db: Engine, tmp_path: Path) -> None:
    recorder, clock = Recorder(), Clock()
    notifier = make_notifier(db, tmp_path, recorder, clock)
    started(notifier)
    save_preferences(db, {}, {"slack": False})
    add_run(db, "SUCCEEDED", name="A")
    run_pass(notifier)
    assert recorder.titles() == ["autoco-agent · 성공"]  # 처음 것은 바로

    clock.now += 10
    for name in ("B", "C", "D"):
        add_run(db, "SUCCEEDED", name=name)
    add_run(db, "FAILED", name="E")  # 다른 사건은 따로 바로
    run_pass(notifier)
    assert recorder.titles() == ["autoco-agent · 성공", "autoco-agent · 실패"]

    clock.now += 51  # 첫 알림에서 1분
    run_pass(notifier)
    assert recorder.titles()[-1] == "autoco-agent · 성공 3건"
    assert recorder.sent[-1][1].lines[0] == "B, C, D"

    clock.now += 61
    add_run(db, "SUCCEEDED", name="F")
    run_pass(notifier)
    assert recorder.titles()[-1] == "autoco-agent · 성공"


def test_send_failure_is_recorded_and_other_channel_still_sends(db: Engine, tmp_path: Path) -> None:
    recorder, clock = Recorder(), Clock()
    recorder.fail.add("slack")
    notifier = make_notifier(db, tmp_path, recorder, clock)
    started(notifier)
    add_run(db, "SUCCEEDED")
    run_pass(notifier)
    assert recorder.titles() == ["autoco-agent · 성공"]
    failure = last_failure(db)
    assert failure is not None
    assert failure["channel"] == "slack"
    assert failure["detail"] == "slack down"


def test_real_channels_skip_slack_without_url(
    db: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = fake_tool(tmp_path)
    monkeypatch.setattr(channels, "find_desktop_tool", lambda *_a, **_k: tool)
    settings = Settings(data_dir=tmp_path / "data", port=7357, seed_example_flow=False)
    notifier = Notifier(settings, db, clock=Clock())
    started(notifier)
    add_run(db, "SUCCEEDED")
    run_pass(notifier)
    calls = recorded(tmp_path / "bin")
    assert len(calls) == 1
    assert calls[0][-2] == "autoco-agent · 성공"
    assert last_failure(db) is None  # Slack 주소가 없으면 보내지 않고 실패도 아니다

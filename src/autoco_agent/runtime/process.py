"""자식 프로세스 실행(claude·codex·gh·git 공통).

- argv 목록으로만 실행한다(셸 없음). 비밀값은 argv에 넣지 않는다(환경변수·stdin으로만).
- 환경변수는 허용 목록으로 새로 만든다(`child_env`). 서버 자신의 환경을 통째로 물려주지 않는다.
- 새 세션(프로세스 그룹)으로 시작해 취소·시간 초과 때 그룹 전체에 SIGTERM → 유예 → SIGKILL을 보낸다.
  자식이 스스로 setsid로 빠져나가면 잡지 못한다(P0 노드는 읽기 전용 모델·git·gh만 실행한다).
- stdout은 줄 단위로 넘기고, 한 줄이 상한을 넘으면 내용 없이 길이만 알린다. stderr는 앞부분만 보관한다.
- 단계의 프로세스 그룹 목록이 바뀌면 `ProcessGroup.on_change`로 알린다(실행기가 DB에 적는다). 서버가 갑자기 죽은 뒤
  다시 켜지면 `kill_orphan`이 그 기록으로 남은 그룹을 찾아 멈춘다(그룹 리더가 살아 있고, 명령·시작 시각이 기록과 맞을 때만).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import subprocess
import time
from collections.abc import Callable, Coroutine, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_MAX_LINE = 1024 * 1024
STDERR_LIMIT = 4 * 1024
CHUNK = 64 * 1024
EXIT_GRACE = 5.0
# 기록한 시작 시각과 실제 프로세스 시작 시각의 허용 차이(ps lstart는 초 단위)
ORPHAN_START_TOLERANCE = 5.0

# 모든 자식에 넘기는 이름(값은 서버를 띄운 셸에서). PATH는 설정값으로 따로 넣는다
BASE_ENV_NAMES = (
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "https_proxy",
    "http_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "NODE_EXTRA_CA_CERTS",
)


@dataclass(frozen=True)
class Oversize:
    """상한을 넘어 버린 줄(내용은 보관하지 않는다)."""

    size: int


@dataclass
class ProcessResult:
    exit_code: int
    stderr: str


class ProcessStartError(Exception):
    """실행 파일이 없거나 시작하지 못했다(경로는 메시지에 넣지 않는다)."""


ProcessRecord = dict[str, Any]  # {"pgid": int, "exe": str, "startedAt": float(유닉스 초)}


@dataclass
class ProcessGroup:
    """한 단계가 띄운 프로세스들. 취소 때 남은 것을 모두 멈춘다. 목록이 바뀌면 on_change(기록 목록)."""

    grace: float = 5.0
    on_change: Callable[[list[ProcessRecord]], None] | None = None
    _pids: dict[int, ProcessRecord] = field(default_factory=dict)

    def add(self, pid: int, exe: str = "") -> None:
        self._pids[pid] = {"pgid": pid, "exe": exe, "startedAt": time.time()}
        self._notify()

    def discard(self, pid: int) -> None:
        if self._pids.pop(pid, None) is not None:
            self._notify()

    def records(self) -> list[ProcessRecord]:
        return list(self._pids.values())

    def _notify(self) -> None:
        if self.on_change is None:
            return
        try:
            self.on_change(self.records())
        except Exception:
            log.exception("could not record child processes")

    async def kill_all(self) -> None:
        for pid in list(self._pids):
            await kill_tree(pid, self.grace)
            self.discard(pid)


def child_env(
    path: str, pass_names: Iterable[str] = (), fixed: Mapping[str, str] | None = None
) -> dict[str, str]:
    env = {"PATH": path}
    for name in (*BASE_ENV_NAMES, *pass_names):
        value = os.environ.get(name)
        if value:
            env[name] = value
    env.update(fixed or {})
    return env


def _signal_group(pgid: int, sig: int) -> bool:
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _group_alive(pgid: int) -> bool:
    return _signal_group(pgid, 0)


async def kill_tree(pgid: int, grace: float) -> None:
    """프로세스 그룹 전체: SIGTERM → grace 동안 기다림 → SIGKILL."""
    if not _signal_group(pgid, signal.SIGTERM):
        return
    deadline = asyncio.get_running_loop().time() + grace
    while asyncio.get_running_loop().time() < deadline:
        if not _group_alive(pgid):
            return
        await asyncio.sleep(0.05)
    _signal_group(pgid, signal.SIGKILL)


async def _feed_stdin(stream: asyncio.StreamWriter | None, data: bytes | None) -> None:
    if stream is None:
        return
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        if data:
            stream.write(data)
            await stream.drain()
        stream.close()


async def _read_head(stream: asyncio.StreamReader | None, limit: int) -> bytes:
    if stream is None:
        return b""
    kept = bytearray()
    while chunk := await stream.read(CHUNK):
        if len(kept) < limit:
            kept.extend(chunk[: limit - len(kept)])
    return bytes(kept)


async def _read_lines(
    stream: asyncio.StreamReader | None, on_line: Callable[[bytes | Oversize], None] | None, max_line: int
) -> None:
    if stream is None:
        return
    buffer = bytearray()
    dropped = 0  # 지금 줄에서 버린 바이트(0보다 크면 상한을 넘은 줄)
    while chunk := await stream.read(CHUNK):
        start = 0
        while (newline := chunk.find(b"\n", start)) >= 0:
            dropped = _append(buffer, chunk[start:newline], dropped, max_line)
            _emit(buffer, dropped, on_line)
            buffer.clear()
            dropped = 0
            start = newline + 1
        dropped = _append(buffer, chunk[start:], dropped, max_line)
    if buffer or dropped:
        _emit(buffer, dropped, on_line)


def _append(buffer: bytearray, piece: bytes, dropped: int, max_line: int) -> int:
    if dropped or len(buffer) + len(piece) > max_line:
        dropped += len(buffer) + len(piece)
        buffer.clear()
        return dropped
    buffer.extend(piece)
    return 0


def _emit(buffer: bytearray, dropped: int, on_line: Callable[[bytes | Oversize], None] | None) -> None:
    if on_line is None:
        return
    if dropped:
        on_line(Oversize(dropped))
    elif buffer.strip():
        on_line(bytes(buffer))


async def run_process(
    argv: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    stdin: bytes | None = None,
    on_line: Callable[[bytes | Oversize], None] | None = None,
    group: ProcessGroup | None = None,
    max_line: int = DEFAULT_MAX_LINE,
    stderr_limit: int = STDERR_LIMIT,
    kill_grace: float = 5.0,
) -> ProcessResult:
    """끝날 때까지 기다린다. 취소되면(시간 초과 포함) 프로세스 그룹을 멈추고 CancelledError를 그대로 던진다."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=env,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as exc:
        raise ProcessStartError(f"could not start process (errno {exc.errno})") from None
    if group is not None:
        group.add(proc.pid, argv[0])
    readers = asyncio.gather(
        _read_lines(proc.stdout, on_line, max_line),
        _read_head(proc.stderr, stderr_limit),
        _feed_stdin(proc.stdin, stdin),
    )
    try:
        exit_code = await proc.wait()
        stderr = await _finish_readers(readers)
    except BaseException:
        _drop(readers)
        await kill_tree(proc.pid, kill_grace)
        with contextlib.suppress(BaseException):
            await proc.wait()
        raise
    finally:
        if group is not None:
            group.discard(proc.pid)
    # 프로세스는 끝났다. 같은 그룹에 남은 자손(고아)이 있으면 멈춘다
    await kill_tree(proc.pid, kill_grace)
    return ProcessResult(exit_code=exit_code, stderr=stderr.decode("utf-8", "replace"))


async def _finish_readers(readers: asyncio.Future[tuple[None, bytes, None]]) -> bytes:
    # 자손이 stdout을 쥐고 있으면 EXIT_GRACE만 더 기다리고 받은 것으로 끝낸다
    try:
        _, stderr, _ = await asyncio.wait_for(asyncio.shield(readers), EXIT_GRACE)
    except TimeoutError:
        _drop(readers)
        return b""
    return stderr


def _drop(readers: asyncio.Future[tuple[None, bytes, None]]) -> None:
    """읽기 작업을 버린다. 결과(취소 오류)를 꺼내 두어 asyncio가 "exception was never retrieved"를 남기지 않게 한다."""
    readers.cancel()
    readers.add_done_callback(_retrieve)


def _retrieve(future: asyncio.Future[tuple[None, bytes, None]]) -> None:
    if not future.cancelled():
        future.exception()


async def run_until_stopped(
    coro: Coroutine[object, object, ProcessResult], stop: asyncio.Event
) -> ProcessResult | None:
    """프로세스를 돌리다 stop이 켜지면(예: 도구 위반) 프로세스 그룹을 멈추고 None. 시작 실패는 ProcessStartError."""
    process = asyncio.create_task(coro)
    watcher = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait({process, watcher}, return_when=asyncio.FIRST_COMPLETED)
    except asyncio.CancelledError:
        await _cancel(process)
        raise
    finally:
        watcher.cancel()
    if stop.is_set():
        await _cancel(process)
        return None
    return process.result()


async def _cancel(task: asyncio.Task[ProcessResult]) -> None:
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError, ProcessStartError):
        await task


# 갑자기 죽은 서버가 남긴 프로세스 그룹 -------------------------------------------------------
def _ps(pid: int, column: str) -> str:
    try:
        out = subprocess.run(
            ["/bin/ps", "-ww", "-o", f"{column}=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=5,
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def _started_at(pid: int) -> float | None:
    raw = _ps(pid, "lstart")
    try:
        return time.mktime(time.strptime(" ".join(raw.split()), "%a %b %d %H:%M:%S %Y"))
    except ValueError:
        return None


def owned_orphan(record: ProcessRecord) -> bool:
    """기록한 그룹이 아직 있고 우리가 띄운 그것으로 보이면 True(최선의 확인).

    그룹 리더(pid = pgid)가 살아 있고, 명령줄 앞부분에 기록한 실행 파일 이름이 있고, 시작 시각이 기록과
    ORPHAN_START_TOLERANCE 안일 때만. pid가 다른 프로그램에 다시 쓰였으면 시작 시각이 달라 건드리지 않는다.
    리더가 이미 끝났고 자손만 남은 그룹은 확인할 수 없어 건드리지 않는다.
    """
    pgid, exe, started = record.get("pgid"), record.get("exe"), record.get("startedAt")
    if not isinstance(pgid, int) or pgid <= 1 or pgid == os.getpgrp():
        return False
    if not isinstance(exe, str) or not exe or not isinstance(started, int | float):
        return False
    if not _group_alive(pgid):
        return False
    actual = _started_at(pgid)
    if actual is None or abs(actual - float(started)) > ORPHAN_START_TOLERANCE:
        return False
    name = os.path.basename(exe)
    words = _ps(pgid, "command").split()[:3]
    return any(os.path.basename(word) == name for word in words)


def kill_orphan(record: ProcessRecord, grace: float) -> bool:
    """owned_orphan이면 그룹 전체에 SIGTERM → grace → SIGKILL(동기, 시작 때 한 번). 멈췄으면 True."""
    if not owned_orphan(record):
        return False
    pgid = int(record["pgid"])
    if not _signal_group(pgid, signal.SIGTERM):
        return False
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        if not _group_alive(pgid):
            return True
        time.sleep(0.05)
    _signal_group(pgid, signal.SIGKILL)
    return True

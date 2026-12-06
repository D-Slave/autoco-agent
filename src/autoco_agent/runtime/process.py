"""자식 프로세스 실행(claude·codex·gh·git 공통).

- argv 목록으로만 실행한다(셸 없음). 비밀값은 argv에 넣지 않는다(환경변수·stdin으로만).
- 환경변수는 허용 목록으로 새로 만든다(`child_env`). 서버 자신의 환경을 통째로 물려주지 않는다.
- 새 세션(프로세스 그룹)으로 시작해 취소·시간 초과 때 그룹 전체에 SIGTERM → 유예 → SIGKILL을 보낸다.
  자식이 스스로 setsid로 빠져나가면 잡지 못한다(P0 노드는 읽기 전용 모델·git·gh만 실행한다).
- stdout은 줄 단위로 넘기고, 한 줄이 상한을 넘으면 내용 없이 길이만 알린다. stderr는 앞부분만 보관한다.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
from collections.abc import Callable, Coroutine, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_MAX_LINE = 1024 * 1024
STDERR_LIMIT = 4 * 1024
CHUNK = 64 * 1024
EXIT_GRACE = 5.0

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


@dataclass
class ProcessGroup:
    """한 단계가 띄운 프로세스들. 취소 때 남은 것을 모두 멈춘다."""

    grace: float = 5.0
    _pids: set[int] = field(default_factory=set)

    def add(self, pid: int) -> None:
        self._pids.add(pid)

    def discard(self, pid: int) -> None:
        self._pids.discard(pid)

    async def kill_all(self) -> None:
        for pid in list(self._pids):
            await kill_tree(pid, self.grace)
            self._pids.discard(pid)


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
        group.add(proc.pid)
    readers = asyncio.gather(
        _read_lines(proc.stdout, on_line, max_line),
        _read_head(proc.stderr, stderr_limit),
        _feed_stdin(proc.stdin, stdin),
    )
    try:
        exit_code = await proc.wait()
        stderr = await _finish_readers(readers)
    except BaseException:
        readers.cancel()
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
        readers.cancel()
        return b""
    return stderr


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

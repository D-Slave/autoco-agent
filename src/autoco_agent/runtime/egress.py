"""허용 목록 프록시(설계 P1 4.1). 샌드박스 안 프로세스가 바깥으로 나가는 유일한 길이다.

- HTTP `CONNECT host:port`만 받는다(HTTPS 터널). 평문 HTTP 요청·다른 메서드는 403.
- 호스트 이름이 허용 목록에 있을 때만 잇는다. `*.example.com`은 한 단계 하위 이름만(예 `a.example.com`).
  IP 주소로 가는 요청은 허용 목록에 그 글자 그대로 있지 않으면 거부한다(이름 검사를 피해 가지 못하게).
- 포트는 443만(설정으로 넓히지 않는다).
- 단계마다 하나 띄우고(127.0.0.1 임의 포트, Linux는 유닉스 소켓도) 단계가 끝나면 닫는다.
- 거부·연결 기록은 `on_event`로 알린다(로그에 호스트 이름만, 경로·본문은 보지 않는다).
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

HEADER_LIMIT = 8 * 1024
ALLOWED_PORT = 443
CONNECT_TIMEOUT = 15.0
IDLE_TIMEOUT = 600.0
_HOST = re.compile(
    r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$"
)
_PATTERN = re.compile(
    r"^(\*\.)?([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


def valid_host_pattern(value: str) -> bool:
    """허용 목록 항목: 소문자 호스트 이름(점 하나 이상), 앞에 `*.` 한 번까지."""
    return bool(_PATTERN.match(value))


def host_allowed(host: str, allowed: Iterable[str]) -> bool:
    host = host.lower().rstrip(".")
    if not _HOST.match(host):
        return False
    for pattern in allowed:
        if pattern.startswith("*."):
            suffix = pattern[1:]
            head = host[: -len(suffix)] if host.endswith(suffix) else ""
            if head and "." not in head:
                return True
        elif host == pattern:
            return True
    return False


def parse_connect(head: bytes) -> tuple[str, int] | None:
    """`CONNECT host:port HTTP/1.x` 첫 줄에서 (호스트, 포트). 모양이 틀리면 None."""
    try:
        line = head.split(b"\r\n", 1)[0].decode("ascii")
    except UnicodeDecodeError:
        return None
    parts = line.split(" ")
    if len(parts) != 3 or parts[0] != "CONNECT" or not parts[2].startswith("HTTP/1."):
        return None
    host, sep, port = parts[1].rpartition(":")
    if not sep or not port.isdigit() or host.startswith("["):
        return None
    return host.lower(), int(port)


@dataclass
class EgressProxy:
    allowed: frozenset[str]
    on_event: Callable[[str, str], None] | None = None
    unix_path: Path | None = None
    allowed_port: int = ALLOWED_PORT  # 시험에서만 바꾼다
    port: int = 0
    _servers: list[asyncio.base_events.Server] = field(default_factory=list)
    _tasks: set[asyncio.Task[None]] = field(default_factory=set)

    async def start(self) -> None:
        tcp = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self._servers.append(tcp)
        self.port = tcp.sockets[0].getsockname()[1]
        if self.unix_path is not None:
            self._servers.append(await asyncio.start_unix_server(self._handle, str(self.unix_path)))

    async def close(self) -> None:
        for server in self._servers:
            server.close()
        for task in list(self._tasks):
            task.cancel()
        for server in self._servers:
            with contextlib.suppress(Exception):
                await server.wait_closed()
        self._servers.clear()
        if self.unix_path is not None:
            with contextlib.suppress(FileNotFoundError):
                self.unix_path.unlink()

    async def __aenter__(self) -> EgressProxy:
        await self.start()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _event(self, kind: str, host: str) -> None:
        if self.on_event is not None:
            self.on_event(kind, host)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        try:
            await self._serve(reader, writer)
        except (ConnectionError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            if task is not None:
                self._tasks.discard(task)
            writer.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), CONNECT_TIMEOUT)
        if len(head) > HEADER_LIMIT:
            return await _reply(writer, 431)
        target = parse_connect(head)
        if target is None:
            self._event("denied", "?")
            return await _reply(writer, 403)
        host, port = target
        if port != self.allowed_port or not host_allowed(host, self.allowed):
            self._event("denied", host if _HOST.match(host) else "?")
            return await _reply(writer, 403)
        try:
            up_reader, up_writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), CONNECT_TIMEOUT
            )
        except (OSError, TimeoutError):
            self._event("failed", host)
            return await _reply(writer, 502)
        self._event("connected", host)
        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await writer.drain()
        try:
            await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))
        finally:
            up_writer.close()


async def _reply(writer: asyncio.StreamWriter, status: int) -> None:
    reason = {403: "Forbidden", 431: "Request Header Fields Too Large", 502: "Bad Gateway"}[status]
    writer.write(f"HTTP/1.1 {status} {reason}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
    with contextlib.suppress(ConnectionError):
        await writer.drain()


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await asyncio.wait_for(reader.read(64 * 1024), IDLE_TIMEOUT)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    finally:
        with contextlib.suppress(Exception):
            writer.write_eof()

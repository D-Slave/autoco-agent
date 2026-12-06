from __future__ import annotations

import asyncio

import pytest

from autoco_agent.runtime.egress import EgressProxy, host_allowed, parse_connect, valid_host_pattern


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("api.anthropic.com", True),
        ("API.Anthropic.com.", True),
        ("registry.npmjs.org", True),
        ("a.npmjs.org", True),
        ("npmjs.org", False),  # *.npmjs.org는 하위 이름만
        ("a.b.npmjs.org", False),  # 한 단계만
        ("evilanthropic.com", False),
        ("api.anthropic.com.evil.io", False),
        ("1.1.1.1", False),
        ("", False),
        ("bad host", False),
    ],
)
def test_host_allowed(host: str, expected: bool) -> None:
    assert host_allowed(host, ["api.anthropic.com", "registry.npmjs.org", "*.npmjs.org"]) is expected


def test_host_patterns() -> None:
    assert valid_host_pattern("api.anthropic.com") and valid_host_pattern("*.npmjs.org")
    for bad in ("localhost", "*.*.x.com", "**.x.com", "x.com/", "X.com", "*", "a..b"):
        assert not valid_host_pattern(bad), bad


def test_parse_connect() -> None:
    assert parse_connect(b"CONNECT api.anthropic.com:443 HTTP/1.1\r\nHost: x\r\n\r\n") == (
        "api.anthropic.com",
        443,
    )
    for bad in (
        b"GET http://x.com/ HTTP/1.1\r\n\r\n",
        b"CONNECT x.com HTTP/1.1\r\n\r\n",
        b"CONNECT [::1]:443 HTTP/1.1\r\n\r\n",
        b"CONNECT x.com:443 SPDY\r\n\r\n",
        b"CONNECT \xff:443 HTTP/1.1\r\n\r\n",
    ):
        assert parse_connect(bad) is None


async def _ask(port: int, request: bytes) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(request)
    await writer.drain()
    line = await reader.readline()
    writer.close()
    return line


async def test_proxy_tunnels_only_allowed_hosts() -> None:
    async def echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(await reader.read(100))
        await writer.drain()
        writer.close()

    upstream = await asyncio.start_server(echo, "127.0.0.1", 0)
    port = upstream.sockets[0].getsockname()[1]
    events: list[tuple[str, str]] = []
    async with EgressProxy(
        frozenset({"localhost"}), on_event=lambda k, h: events.append((k, h)), allowed_port=port
    ) as proxy:
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(f"CONNECT localhost:{port} HTTP/1.1\r\n\r\n".encode())
        await writer.drain()
        assert (await reader.readline()).startswith(b"HTTP/1.1 200")
        await reader.readline()
        writer.write(b"ping")
        await writer.drain()
        assert await reader.read(4) == b"ping"
        writer.close()

        assert (await _ask(proxy.port, f"CONNECT example.com:{port} HTTP/1.1\r\n\r\n".encode())).startswith(
            b"HTTP/1.1 403"
        )
        assert (await _ask(proxy.port, b"CONNECT localhost:80 HTTP/1.1\r\n\r\n")).startswith(b"HTTP/1.1 403")
        assert (await _ask(proxy.port, b"GET http://localhost/ HTTP/1.1\r\n\r\n")).startswith(b"HTTP/1.1 403")
    upstream.close()
    assert ("connected", "localhost") in events
    assert ("denied", "example.com") in events

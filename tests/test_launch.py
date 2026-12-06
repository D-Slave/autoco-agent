"""run.sh 도우미: 포트 확인, 준비 확인(이번 서버인지), 열쇠 주소를 여는 짧은 수명 HTML."""

from __future__ import annotations

import json
import socket
import stat
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from autoco_agent.__main__ import remove_stale_open_pages, write_open_page
from autoco_agent.config import Settings
from autoco_agent.health import FOREIGN, NOT_READY, OURS, check, port_in_use, proof
from autoco_agent.runtime.datadir import read_key

NONCE = "ab" * 32


def _serve(handler: type[BaseHTTPRequestHandler]) -> Iterator[int]:
    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


class _Answer(BaseHTTPRequestHandler):
    nonce = NONCE

    def do_GET(self) -> None:
        query = parse_qs(urlsplit(self.path).query)
        challenge = query.get("challenge", [""])[0]
        body = json.dumps({"ok": True, "instance": proof(self.nonce, challenge)}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        return


class _WrongNonce(_Answer):
    nonce = "cd" * 32


class _Plain(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args: object) -> None:
        return


class _OkWithoutProof(_Plain):
    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"ok": true, "instance": null}')


@pytest.fixture
def ours() -> Iterator[int]:
    yield from _serve(_Answer)


def test_check_accepts_only_matching_proof(ours: int) -> None:
    assert check(ours, NONCE) == OURS
    assert check(ours, "ef" * 32) == FOREIGN
    assert check(ours, "") == FOREIGN


@pytest.mark.parametrize("handler", [_WrongNonce, _Plain, _OkWithoutProof])
def test_check_flags_foreign_listener(handler: type[BaseHTTPRequestHandler]) -> None:
    for port in _serve(handler):
        assert check(port, NONCE) == FOREIGN


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


def test_check_not_ready_and_port_in_use() -> None:
    port = _free_port()
    assert check(port, NONCE) == NOT_READY
    assert port_in_use(port) is False
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", port))
        listener.listen()
        assert port_in_use(port) is True


def test_open_page_is_private_and_redirects(settings: Settings) -> None:
    path = Path(write_open_page(settings))
    key = read_key(settings)
    assert key
    assert path.parent == settings.data_dir
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    html = path.read_text()
    assert f"http://127.0.0.1:{settings.port}/#key={key}" in html
    assert 'name="referrer" content="no-referrer"' in html
    # 오래된 페이지는 지우고 새 페이지는 남긴다
    remove_stale_open_pages(settings, now=time.time())
    assert path.exists()
    remove_stale_open_pages(settings, now=time.time() + 3600)
    assert not path.exists()

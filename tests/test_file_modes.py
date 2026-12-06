"""데이터 폴더의 파일 권한: 서버가 umask 077로 돌아 DB WAL·SHM·로그·작업 폴더까지 600·700이다."""

from __future__ import annotations

import os
import secrets
import socket
import stat
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from autoco_agent.config import Settings
from autoco_agent.health import OURS, check
from autoco_agent.runtime.datadir import ensure_data_dir

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def _loose_umask() -> None:
    os.umask(0o022)  # 보통 셸의 기본값: 이것으로 띄워도 서버가 077로 바꿔야 한다


def _modes(root: Path) -> dict[str, int]:
    found = {str(root): stat.S_IMODE(root.lstat().st_mode)}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in [*dirnames, *filenames]:
            path = Path(dirpath) / name
            found[str(path.relative_to(root))] = stat.S_IMODE(path.lstat().st_mode)
    return found


def test_server_creates_private_files_even_with_loose_umask(tmp_path: Path) -> None:
    home = tmp_path / "home"
    port = _free_port()
    nonce = secrets.token_hex(32)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(tmp_path),
        "AUTOCO_AGENT_HOME": str(home),
        "AUTOCO_AGENT_PORT": str(port),
        "AUTOCO_AGENT_INSTANCE_NONCE": nonce,
    }
    server = subprocess.Popen(
        [sys.executable, "-m", "autoco_agent", "serve"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        preexec_fn=_loose_umask,
    )
    try:
        deadline = time.monotonic() + 30
        while check(port, nonce) != OURS:
            assert server.poll() is None, "server exited"
            assert time.monotonic() < deadline, "server not ready"
            time.sleep(0.1)
        # 정적 화면 요청 한 번(DB는 시작 때 마이그레이션·예제 흐름으로 이미 썼다)
        request = urllib.request.Request(f"http://127.0.0.1:{port}/", headers={"Host": f"127.0.0.1:{port}"})
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 (로컬 주소)
            assert response.status == 200
        modes = _modes(home)
        assert "data.db" in modes and "data.db-wal" in modes, sorted(modes)
        loose = {path: oct(mode) for path, mode in modes.items() if mode & 0o077}
        assert loose == {}
        assert modes["data.db-wal"] == 0o600
        assert modes["runs"] == 0o700
    finally:
        server.terminate()
        server.wait(timeout=15)


def test_ensure_data_dir_tightens_existing_db_files(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data")
    settings.data_dir.mkdir(mode=0o700)
    for name in ("data.db", "data.db-wal", "data.db-shm"):
        path = settings.data_dir / name
        path.write_bytes(b"")
        path.chmod(0o644)
    ensure_data_dir(settings)
    for name in ("data.db", "data.db-wal", "data.db-shm"):
        assert stat.S_IMODE((settings.data_dir / name).stat().st_mode) == 0o600

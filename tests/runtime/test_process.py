from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from autoco_agent.runtime.process import Oversize, ProcessStartError, child_env, run_process
from autoco_agent.runtime.scrub import MASK, Scrubber


async def test_lines_oversize_and_stderr(tmp_path: Path) -> None:
    lines: list[bytes | Oversize] = []
    script = (
        "printf 'a\\n\\nbb\\n'; head -c 3000 /dev/zero | tr '\\0' x; printf '\\nlast'; echo err >&2; exit 3"
    )
    result = await run_process(
        ["/bin/sh", "-c", script],
        cwd=tmp_path,
        env=child_env("/usr/bin:/bin"),
        on_line=lines.append,
        max_line=100,
    )
    assert result.exit_code == 3
    assert result.stderr.strip() == "err"
    assert lines == [b"a", b"bb", Oversize(3000), b"last"]


async def test_stdin_is_passed(tmp_path: Path) -> None:
    lines: list[bytes | Oversize] = []
    await run_process(
        ["/bin/cat"], cwd=tmp_path, env=child_env("/usr/bin:/bin"), stdin=b"hello\n", on_line=lines.append
    )
    assert lines == [b"hello"]


async def test_env_is_allowlisted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_FOR_TEST", "leak-me")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/tmp/cfg")
    env = child_env("/usr/bin:/bin", pass_names=("CLAUDE_CONFIG_DIR",), fixed={"X": "1"})
    assert "SECRET_FOR_TEST" not in env
    assert env["CLAUDE_CONFIG_DIR"] == "/tmp/cfg"
    assert env["PATH"] == "/usr/bin:/bin"
    lines: list[bytes | Oversize] = []
    await run_process(["/usr/bin/env"], cwd=tmp_path, env=env, on_line=lines.append)
    names = {line.split(b"=", 1)[0] for line in lines if isinstance(line, bytes)}
    assert b"SECRET_FOR_TEST" not in names
    assert b"X" in names


async def test_missing_executable(tmp_path: Path) -> None:
    with pytest.raises(ProcessStartError) as caught:
        await run_process([str(tmp_path / "nope")], cwd=tmp_path, env={})
    assert str(tmp_path) not in str(caught.value)


async def test_cancel_kills_group(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    task = asyncio.create_task(
        run_process(
            ["/bin/sh", "-c", f"sleep 600 & echo $! > {pid_file}; wait"],
            cwd=tmp_path,
            env=child_env("/usr/bin:/bin"),
            kill_grace=0.5,
        )
    )
    for _ in range(200):
        if pid_file.exists() and pid_file.read_text().strip():
            break
        await asyncio.sleep(0.02)
    child = int(pid_file.read_text())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    for _ in range(100):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        await asyncio.sleep(0.02)
    raise AssertionError("grandchild survived")


def test_scrubber_masks_secrets_and_paths(tmp_path: Path) -> None:
    scrubber = Scrubber(work_dir=tmp_path / "w", secrets=["supersecretvalue"], home=tmp_path)
    text = (
        f"token ghp_{'a' * 30} and supersecretvalue at {tmp_path}/w/src/x.py "
        f"in {tmp_path}/notes Authorization: Bearer abc.def"
    )
    cleaned = scrubber.clean(text)
    assert "ghp_" not in cleaned
    assert "supersecretvalue" not in cleaned
    assert "abc.def" not in cleaned
    assert "./src/x.py" in cleaned
    assert "~/notes" in cleaned
    assert cleaned.count(MASK) == 3
    assert scrubber.head("가" * 2000, limit=10).endswith("…")

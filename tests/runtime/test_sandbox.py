"""샌드박스: 프로필·인자 생성(어디서나), 실제 경계 시험(샌드박스가 있는 OS에서만)."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

from autoco_agent.runtime import sandbox
from autoco_agent.runtime.process import child_env, run_process
from autoco_agent.runtime.sandbox import (
    ProxyRoute,
    SandboxPolicy,
    SandboxUnavailable,
    bwrap_args,
    default_deny_read,
    keychain_paths,
    macos_profile,
    probe,
    sandbox_kind,
    sandbox_session,
)

needs_sandbox = pytest.mark.skipif(sandbox_kind() is None, reason="no sandbox on this system")


def test_macos_profile_escapes_and_limits(tmp_path: Path) -> None:
    odd = tmp_path / 'a "q" \\ b'
    odd.mkdir()
    profile = macos_profile(
        SandboxPolicy(write_paths=(odd,), deny_read=(tmp_path / "s",), proxy=ProxyRoute(4321))
    )
    assert '\\"q\\" \\\\ b' in profile
    assert "(deny network-outbound)" in profile
    assert '(allow network-outbound (remote ip "localhost:4321"))' in profile
    assert "(allow network-outbound" not in macos_profile(SandboxPolicy(write_paths=(odd,)))
    with pytest.raises(SandboxUnavailable):
        macos_profile(SandboxPolicy(write_paths=(Path("/tmp/x\ny"),)))
    plain = tmp_path / "plain"
    plain.mkdir()
    locked = macos_profile(SandboxPolicy(write_paths=(plain,), deny_write=(plain / ".git",)))
    assert f'(deny file-write* (subpath "{os.path.realpath(plain)}/.git"))' in locked


def test_macos_profile_blocks_the_keychain_only_when_asked(tmp_path: Path) -> None:
    plain = macos_profile(SandboxPolicy(write_paths=(tmp_path,)))
    assert "mach-lookup" not in plain
    locked = macos_profile(SandboxPolicy(write_paths=(tmp_path,), deny_keychain=True))
    assert '(deny mach-lookup (global-name "com.apple.SecurityServer")' in locked
    assert '(global-name "com.apple.securityd.xpc")' in locked


def test_keychain_paths_are_the_existing_ones(tmp_path: Path) -> None:
    (tmp_path / "Library" / "Keychains").mkdir(parents=True)
    (tmp_path / ".local" / "share" / "keyrings").mkdir(parents=True)
    assert keychain_paths(tmp_path) == (
        tmp_path / "Library" / "Keychains",
        tmp_path / ".local" / "share" / "keyrings",
    )


def test_bwrap_args(tmp_path: Path) -> None:
    secret_dir, secret_file = tmp_path / "sd", tmp_path / "sf"
    secret_dir.mkdir()
    secret_file.write_text("x")
    work = tmp_path / "work"
    work.mkdir()
    args = bwrap_args(
        SandboxPolicy(
            write_paths=(work,),
            deny_read=(secret_dir, secret_file, tmp_path / "gone"),
            deny_write=(secret_dir, tmp_path / "missing"),
        ),
        "bwrap",
    )
    joined = " ".join(args)
    real = os.path.realpath
    assert "--unshare-net" in args and "--die-with-parent" in args
    assert f"--bind {real(work)} {real(work)}" in joined
    assert f"--tmpfs {real(secret_dir)}" in joined
    assert f"--ro-bind /dev/null {real(secret_file)}" in joined
    assert "gone" not in joined and "missing" not in joined
    assert f"--ro-bind {real(secret_dir)} {real(secret_dir)}" in joined


def test_default_deny_read_keeps_work_folder_readable(tmp_path: Path) -> None:
    data = tmp_path / "data"
    (data / "runs").mkdir(parents=True)
    (data / "key").write_text("k")
    (tmp_path / ".ssh").mkdir()
    denied = default_deny_read(tmp_path, data)
    assert data / "key" in denied and tmp_path / ".ssh" in denied
    assert data not in denied and data / "runs" not in denied


@needs_sandbox
async def test_probe_passes_here() -> None:
    status = await probe(os.environ.get("PATH", "/usr/bin:/bin"))
    assert status.available, status
    assert {c.name for c in status.checks} == {"workWrite", "secretRead", "outsideWrite", "network"}


@needs_sandbox
async def test_session_blocks_secrets_and_reaches_only_the_proxy(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id").write_text("secret")
    data, work, step = tmp_path / "data", tmp_path / "data" / "runs" / "r1", tmp_path / "step"
    work.mkdir(parents=True)
    (data / "key").write_text("k")
    events: list[tuple[str, str]] = []
    script = (
        "import os, socket, sys\n"
        "out = []\n"
        "for p in (sys.argv[1], sys.argv[2]):\n"
        "    try: open(p).read(); out.append('read')\n"
        "    except OSError: out.append('blocked')\n"
        "open('made.txt', 'w').write('x')\n"
        "open(os.environ['TMPDIR'] + '/t', 'w').write('x')\n"
        "port = int(os.environ['HTTPS_PROXY'].rsplit(':', 1)[1])\n"
        "s = socket.create_connection(('127.0.0.1', port), timeout=5)\n"
        "s.sendall(b'CONNECT example.com:443 HTTP/1.1\\r\\n\\r\\n')\n"
        "out.append(s.recv(12).decode())\n"
        "print(' '.join(out))\n"
    )
    async with sandbox_session(
        work_dir=work,
        step_tmp=step,
        home=home,
        data_dir=data,
        allowed_hosts=["api.anthropic.com"],
        on_event=lambda k, h: events.append((k, h)),
    ) as box:
        lines: list[str] = []
        result = await asyncio.wait_for(
            run_process(
                box.wrap([sys.executable, "-I", "-c", script, str(home / ".ssh" / "id"), str(data / "key")]),
                cwd=work,
                env=child_env(os.environ.get("PATH", "/usr/bin:/bin"), fixed=box.env),
                on_line=lambda line: lines.append(line.decode()) if isinstance(line, bytes) else None,
            ),
            30,
        )
    assert result.exit_code == 0, result.stderr
    assert lines[-1] == "blocked blocked HTTP/1.1 403"
    assert (work / "made.txt").exists()
    assert ("denied", "example.com") in events


def test_wrap_without_sandbox_refuses(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sandbox, "sandbox_kind", lambda: None)
    with pytest.raises(SandboxUnavailable):
        sandbox.wrap(["true"], SandboxPolicy(write_paths=(tmp_path,)), tmp_path)


def test_hints_name_the_linux_fix(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    flag = tmp_path / "flag"
    assert sandbox.apparmor_restricts_userns(flag) is False
    flag.write_text("1\n")
    assert sandbox.apparmor_restricts_userns(flag) is True
    flag.write_text("0\n")
    assert sandbox.apparmor_restricts_userns(flag) is False

    monkeypatch.setattr(sandbox.platform, "system", lambda: "Linux")
    assert "sudo apt install bubblewrap" in sandbox._hint(None)
    monkeypatch.setattr(sandbox, "apparmor_restricts_userns", lambda: True)
    assert "AppArmor" in sandbox._hint("bubblewrap")
    monkeypatch.setattr(sandbox, "apparmor_restricts_userns", lambda: False)
    assert "AppArmor" not in sandbox._hint("bubblewrap")


async def test_linux_proxy_socket_stays_short_under_deep_work_dirs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # 실제 작업 폴더(runs/<실행 id>/steps/<단계 id>/sandbox/)는 유닉스 소켓 경로 상한(108바이트)을 넘기 쉽다
    monkeypatch.setattr(sandbox, "sandbox_kind", lambda: "bubblewrap")
    deep = tmp_path / ("r" * 32) / "steps" / ("s" * 32)
    work = tmp_path / "work"
    work.mkdir()
    async with sandbox_session(
        work_dir=work, step_tmp=deep, home=tmp_path, data_dir=tmp_path, allowed_hosts=["example.com"]
    ) as session:
        route = session.policy.proxy
        assert route is not None and route.unix_path is not None
        assert route.unix_path.exists()
        assert len(os.fsencode(route.unix_path)) <= sandbox.UNIX_PATH_MAX
        assert (route.unix_path.parent.stat().st_mode & 0o777) == 0o700
        folder = route.unix_path.parent
    assert not folder.exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS keychain")
async def test_session_can_block_the_keychain(tmp_path: Path) -> None:
    """검사 명령의 샌드박스(deny_keychain)에서는 키체인 목록조차 읽지 못한다. 모델 단계(기본)는 읽는다."""
    work, data = tmp_path / "work", tmp_path / "data"
    work.mkdir()
    data.mkdir()

    async def keychains(deny: bool, index: int) -> str:
        async with sandbox_session(
            work_dir=work,
            step_tmp=tmp_path / f"step{index}",
            home=Path.home(),
            data_dir=data,
            deny_keychain=deny,
        ) as box:
            lines: list[str] = []
            await asyncio.wait_for(
                run_process(
                    box.wrap(["/usr/bin/security", "list-keychains"]),
                    cwd=work,
                    env=child_env(os.environ.get("PATH", "/usr/bin:/bin"), fixed=box.env),
                    on_line=lambda line: lines.append(line.decode()) if isinstance(line, bytes) else None,
                ),
                30,
            )
            return "\n".join(lines)

    open_list = await keychains(False, 0)
    if ".keychain" not in open_list:
        pytest.skip("no keychain on this machine")
    assert ".keychain" not in await keychains(True, 1)

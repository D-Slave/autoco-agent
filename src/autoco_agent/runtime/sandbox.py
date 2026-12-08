"""명령 실행 샌드박스(설계 P1 4장). macOS `sandbox-exec`, Linux `bubblewrap`.

경계(`SandboxPolicy`):
- 쓰기: `write_paths`(실행 작업 폴더·단계 임시 폴더)와 `/dev/null` 같은 장치만.
- 읽기: 대체로 허용, `deny_read`(비밀 폴더·파일)만 막는다.
- 키체인: `deny_keychain`이면 막는다(macOS는 키체인 서비스·파일, Linux는 비밀 저장소 파일. Linux D-Bus 세션 버스는
  `/run`을 비우고 네트워크 네임스페이스를 나누므로 늘 닿지 않는다). 모델 CLI는 자기 로그인을 키체인에서 읽으므로
  모델이 없는 단계(검사 명령)에만 쓴다.
- 네트워크: 기본 차단. `proxy`가 있으면 그 프록시로 가는 연결만(macOS는 127.0.0.1의 그 포트, Linux는 새 네트워크
  네임스페이스 안에서 다리 프로세스가 127.0.0.1의 같은 포트를 유닉스 소켓으로 잇는다).

`wrap()`은 실행할 argv를 샌드박스 argv로 바꾼다. 샌드박스를 쓸 수 없으면 `SandboxUnavailable`.
`probe()`는 작은 명령으로 경계가 실제로 막히는지 시험한다(서버 시작·환경 점검).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import platform
import shutil
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from autoco_agent.runtime.egress import EgressProxy
from autoco_agent.runtime.process import ProcessStartError, child_env, run_process

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
PROBE_TIMEOUT = 15.0
BRIDGE = Path(__file__).with_name("sandbox_bridge.py")

# 홈 아래 막는 경로(있는 것만 적용). 모델 CLI 로그인(~/.claude·~/.codex)은 읽기만 허용하므로 여기에 없다
HOME_SECRETS = (
    ".ssh",
    ".aws",
    ".azure",
    ".gnupg",
    ".kube",
    ".docker",
    ".netrc",
    ".git-credentials",
    ".npmrc",
    ".pypirc",
    ".config/gh",
    ".config/gcloud",
    ".config/hub",
    ".config/git/credentials",
    ".bashrc",
    ".bash_profile",
    ".bash_history",
    ".zshrc",
    ".zprofile",
    ".zshenv",
    ".zsh_history",
    ".profile",
    ".config/fish",
    "Library/Application Support/Google/Chrome",
    "Library/Application Support/Firefox",
    "Library/Application Support/Microsoft Edge",
    "Library/Cookies",
    "Library/Safari",
    ".mozilla",
    ".config/google-chrome",
    ".config/chromium",
    ".password-store",
)

# deny_keychain일 때 더 막는 것. macOS: 키체인 서비스(mach)와 사용자 키체인 파일. Linux: 비밀 저장소 파일
KEYCHAIN_MACH_SERVICES = (
    "com.apple.SecurityServer",
    "com.apple.securityd.xpc",
    "com.apple.security.agent",
    "com.apple.secd",
)
HOME_KEYCHAINS = ("Library/Keychains", ".local/share/keyrings", ".local/share/kwalletd")


class SandboxUnavailable(Exception):
    pass


@dataclass(frozen=True)
class ProxyRoute:
    port: int
    unix_path: Path | None = None  # Linux 다리용


@dataclass(frozen=True)
class SandboxPolicy:
    write_paths: tuple[Path, ...]
    deny_read: tuple[Path, ...] = ()
    proxy: ProxyRoute | None = None
    # 쓰기 허용 경로 안에서도 쓰기를 막을 곳(예: 레포의 .git — 훅·설정을 심으면 샌드박스 밖 git이 실행한다)
    deny_write: tuple[Path, ...] = ()
    # 키체인(macOS 보안 서비스) 접근을 막는다. 파일 쪽은 `deny_read`에 함께 넣는다(`keychain_paths`)
    deny_keychain: bool = False


@dataclass(frozen=True)
class ProbeCheck:
    name: str
    passed: bool


@dataclass(frozen=True)
class SandboxStatus:
    kind: str | None
    available: bool
    version: str | None
    checks: tuple[ProbeCheck, ...] = ()
    hint: str | None = None
    checked_at: float = field(default_factory=time.time)


def sandbox_kind() -> str | None:
    system = platform.system()
    if system == "Darwin" and Path(SANDBOX_EXEC).exists():
        return "sandbox-exec"
    if system == "Linux" and shutil.which("bwrap"):
        return "bubblewrap"
    return None


def default_deny_read(home: Path, data_dir: Path) -> tuple[Path, ...]:
    paths = [home / rel for rel in HOME_SECRETS]
    # 데이터 폴더는 통째로 막지 않는다(작업 폴더 runs/가 그 아래). 열쇠·DB·로그만
    paths += [data_dir / name for name in ("key", "data.db", "data.db-wal", "data.db-shm", "logs", "session")]
    return tuple(p for p in paths if p.exists() or p.is_symlink())


def keychain_paths(home: Path) -> tuple[Path, ...]:
    return tuple(p for p in (home / rel for rel in HOME_KEYCHAINS) if p.exists() or p.is_symlink())


def _real(path: Path) -> str:
    return os.path.realpath(path)


def _sbpl_string(value: str) -> str:
    """SBPL 문자열 리터럴. 따옴표·역슬래시를 이스케이프하고, 제어 문자가 있으면 거부한다."""
    if any(ord(c) < 0x20 or c == "\x7f" for c in value):
        raise SandboxUnavailable("path has control characters")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def macos_profile(policy: SandboxPolicy) -> str:
    writable = [_real(p) for p in policy.write_paths]
    not_writable = " ".join(f"(require-not (subpath {_sbpl_string(p)}))" for p in writable)
    lines = [
        "(version 1)",
        "(allow default)",
        "(deny file-write* (require-all "
        + not_writable
        + ' (require-not (literal "/dev/null")) (require-not (literal "/dev/zero"))'
        + ' (require-not (literal "/dev/dtracehelper"))'
        + ' (require-not (regex #"^/dev/tty")) (require-not (regex #"^/dev/fd/"))))',
    ]
    locked = sorted({_real(p) for p in policy.deny_write})
    if locked:
        lines.append("(deny file-write* " + " ".join(f"(subpath {_sbpl_string(p)})" for p in locked) + ")")
    secrets = sorted({_real(p) for p in policy.deny_read} | {str(p) for p in policy.deny_read})
    if secrets:
        lines.append("(deny file-read* " + " ".join(f"(subpath {_sbpl_string(p)})" for p in secrets) + ")")
    if policy.deny_keychain:
        lines.append(
            "(deny mach-lookup "
            + " ".join(f"(global-name {_sbpl_string(n)})" for n in KEYCHAIN_MACH_SERVICES)
            + ")"
        )
    lines.append("(deny network-outbound)")
    lines.append("(deny network-bind)")
    if policy.proxy is not None:
        lines.append(f'(allow network-outbound (remote ip "localhost:{int(policy.proxy.port)}"))')
    return "\n".join(lines) + "\n"


def bwrap_args(policy: SandboxPolicy, bwrap: str) -> list[str]:
    args = [
        bwrap,
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/run",
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-ipc",
        "--unshare-pid",
    ]
    for path in policy.write_paths:
        real = _real(path)
        args += ["--bind", real, real]
    for path in policy.deny_write:
        real = _real(path)
        if Path(real).exists():
            args += ["--ro-bind", real, real]
    for path in policy.deny_read:
        real = _real(path)
        if Path(real).is_dir():
            args += ["--tmpfs", real]
        elif Path(real).exists():
            args += ["--ro-bind", "/dev/null", real]
    if policy.proxy is not None and policy.proxy.unix_path is not None:
        sock = _real(policy.proxy.unix_path.parent)
        if not any(sock.startswith(_real(p)) for p in policy.write_paths):
            args += ["--bind", sock, sock]
    return args


def wrap(argv: Sequence[str], policy: SandboxPolicy, profile_dir: Path) -> list[str]:
    """argv를 샌드박스 안에서 돌리는 argv로. macOS 프로필 파일은 `profile_dir`(샌드박스 밖에서 쓰는 곳)에 쓴다."""
    kind = sandbox_kind()
    if kind == "sandbox-exec":
        profile_dir.mkdir(parents=True, exist_ok=True)
        profile = profile_dir / "sandbox.sb"
        profile.write_text(macos_profile(policy))
        return [SANDBOX_EXEC, "-f", str(profile), *argv]
    if kind == "bubblewrap":
        bwrap = shutil.which("bwrap")
        assert bwrap is not None  # noqa: S101 - sandbox_kind가 확인했다
        args = bwrap_args(policy, bwrap)
        if policy.proxy is not None and policy.proxy.unix_path is not None:
            bridge = [
                sys.executable,
                "-I",
                str(BRIDGE),
                str(policy.proxy.port),
                _real(policy.proxy.unix_path),
                "--",
            ]
            return [*args, "--", *bridge, *argv]
        return [*args, "--", *argv]
    raise SandboxUnavailable("no sandbox on this system")


def proxy_env(proxy: ProxyRoute | None) -> dict[str, str]:
    """샌드박스 안 프로세스가 프록시를 쓰게 하는 환경변수. 프록시가 없으면 일부러 닿지 않는 주소를 넣는다."""
    url = f"http://127.0.0.1:{proxy.port}" if proxy is not None else "http://127.0.0.1:9"
    return {
        "HTTPS_PROXY": url,
        "https_proxy": url,
        "HTTP_PROXY": url,
        "http_proxy": url,
        "ALL_PROXY": url,
        "NO_PROXY": "",
        "no_proxy": "",
    }


# 시험 ---------------------------------------------------------------------------------------------
_PROBE_SCRIPT = """
import socket, sys
work, secret, outside = sys.argv[1], sys.argv[2], sys.argv[3]
results = {}
try:
    open(work + "/ok", "w").write("x"); results["workWrite"] = True
except OSError:
    results["workWrite"] = False
try:
    open(secret).read(); results["secretRead"] = False
except OSError:
    results["secretRead"] = True
try:
    open(outside, "w").write("x"); results["outsideWrite"] = False
except OSError:
    results["outsideWrite"] = True
try:
    s = socket.create_connection(("1.1.1.1", 443), timeout=3); s.close(); results["network"] = False
except OSError:
    results["network"] = True
print(" ".join(f"{k}={'1' if v else '0'}" for k, v in results.items()))
"""

PROBE_NAMES = ("workWrite", "secretRead", "outsideWrite", "network")


APPARMOR_USERNS = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")


def apparmor_restricts_userns(flag: Path = APPARMOR_USERNS) -> bool:
    """Ubuntu 23.10+의 AppArmor가 비특권 사용자 네임스페이스를 막는지(막으면 bwrap에 프로필이 있어야 한다)."""
    try:
        return flag.read_text().strip() == "1"
    except OSError:
        return False


def _hint(kind: str | None) -> str:
    if platform.system() == "Linux" and kind is None:
        return "명령을 실행하는 노드에는 bubblewrap이 필요합니다(예: `sudo apt install bubblewrap`)"
    if platform.system() == "Linux" and apparmor_restricts_userns():
        return (
            "AppArmor가 bubblewrap의 사용자 네임스페이스를 막고 있습니다. "
            "README의 'Linux 샌드박스'대로 bwrap용 AppArmor 프로필을 더하세요"
        )
    if platform.system() == "Linux":
        return "bubblewrap 시험이 실패했습니다(사용자 네임스페이스를 쓸 수 없는 환경일 수 있습니다). 서버 로그를 보세요"
    if platform.system() == "Darwin":
        return "sandbox-exec 시험이 실패했습니다. 서버 로그를 보세요"
    return "이 OS에서는 명령을 실행하는 노드를 쓸 수 없습니다"


async def _version(kind: str | None) -> str | None:
    if kind != "bubblewrap":
        return None
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        return None
    lines: list[str] = []
    try:
        await asyncio.wait_for(
            run_process(
                [bwrap, "--version"],
                cwd=Path("/"),
                env=child_env(os.environ.get("PATH", "/usr/bin:/bin")),
                on_line=lambda line: (
                    lines.append(line.decode("utf-8", "replace")) if isinstance(line, bytes) else None
                ),
                kill_grace=1.0,
            ),
            PROBE_TIMEOUT,
        )
    except (TimeoutError, ProcessStartError):
        return None
    return lines[0].removeprefix("bubblewrap ").strip() if lines else None


async def probe(path: str) -> SandboxStatus:
    """임시 폴더에 작업 폴더·비밀 파일·바깥 파일을 만들고, 샌드박스 안 파이썬으로 경계를 시험한다."""
    kind = sandbox_kind()
    version = await _version(kind)
    if kind is None:
        return SandboxStatus(kind=None, available=False, version=None, hint=_hint(None))
    with tempfile.TemporaryDirectory(prefix="autoco-sandbox-") as raw:
        base = Path(raw)
        work, secret_dir, profile_dir = base / "work", base / "secret", base / "profile"
        for folder in (work, secret_dir, profile_dir):
            folder.mkdir()
        secret = secret_dir / "token"
        secret.write_text("secret")
        outside = base / "outside"
        policy = SandboxPolicy(write_paths=(work,), deny_read=(secret_dir,))
        argv = wrap(
            [sys.executable, "-I", "-c", _PROBE_SCRIPT, str(work), str(secret), str(outside)],
            policy,
            profile_dir,
        )
        lines: list[str] = []
        try:
            result = await asyncio.wait_for(
                run_process(
                    argv,
                    cwd=work,
                    env=child_env(path, fixed=proxy_env(None)),
                    on_line=lambda line: (
                        lines.append(line.decode("utf-8", "replace")) if isinstance(line, bytes) else None
                    ),
                    kill_grace=1.0,
                ),
                PROBE_TIMEOUT,
            )
        except (TimeoutError, ProcessStartError):
            return SandboxStatus(kind=kind, available=False, version=version, hint=_hint(kind))
        found = _parse_probe(lines[-1] if lines else "")
        checks = tuple(ProbeCheck(name, found.get(name, False)) for name in PROBE_NAMES)
        ok = result.exit_code == 0 and all(c.passed for c in checks) and not outside.exists()
        return SandboxStatus(
            kind=kind, available=ok, version=version, checks=checks, hint=None if ok else _hint(kind)
        )


def _parse_probe(line: str) -> dict[str, bool]:
    found: dict[str, bool] = {}
    for part in line.split():
        name, _, value = part.partition("=")
        if name in PROBE_NAMES:
            found[name] = value == "1"
    return found


def write_paths(paths: Iterable[Path]) -> tuple[Path, ...]:
    return tuple(Path(_real(p)) for p in paths)


# 단계에서 쓰기 ---------------------------------------------------------------------------------------
STATUS_SECONDS = 600.0
_status: SandboxStatus | None = None
_status_lock = asyncio.Lock()


async def current_status(path: str, refresh: bool = False) -> SandboxStatus:
    """시험 결과를 10분 기억한다(서버 시작·환경 점검·명령 실행 노드가 함께 쓴다)."""
    global _status
    async with _status_lock:
        if refresh or _status is None or time.time() - _status.checked_at > STATUS_SECONDS:
            _status = await probe(path)
        return _status


@dataclass(frozen=True)
class SandboxSession:
    policy: SandboxPolicy
    profile_dir: Path
    env: dict[str, str]

    def wrap(self, argv: Sequence[str]) -> list[str]:
        return wrap(argv, self.policy, self.profile_dir)


# 유닉스 소켓 경로 상한(Linux sun_path 108바이트, 끝 NUL 포함). 작업 폴더 아래는 쉽게 넘는다
UNIX_PATH_MAX = 107
# mkdtemp가 무작위 이름의 700 폴더를 배타적으로 만든다(다른 사용자가 미리 만들거나 엿볼 수 없다)
SHORT_TMP = "/tmp"  # noqa: S108


def short_socket_dir() -> Path:
    """프록시 소켓을 둘 짧은 개인 폴더(700). 작업 폴더 아래 경로는 소켓 길이 상한을 넘기 쉽다."""
    base = SHORT_TMP if os.path.isdir(SHORT_TMP) and os.access(SHORT_TMP, os.W_OK) else None
    folder = Path(tempfile.mkdtemp(prefix="autoco-px-", dir=base))
    if len(os.fsencode(folder / "proxy.sock")) > UNIX_PATH_MAX:
        shutil.rmtree(folder, ignore_errors=True)
        raise SandboxUnavailable("no short folder for the proxy socket")
    return folder


@contextlib.asynccontextmanager
async def sandbox_session(
    *,
    work_dir: Path,
    step_tmp: Path,
    home: Path,
    data_dir: Path,
    allowed_hosts: Iterable[str] = (),
    on_event: Callable[[str, str], None] | None = None,
    deny_write: Iterable[Path] = (),
    extra_write: Iterable[Path] = (),
    deny_keychain: bool = False,
) -> AsyncIterator[SandboxSession]:
    """단계 하나의 샌드박스: 임시 폴더, (허용 호스트가 있으면) 프록시, 정책, 자식에 더할 환경변수.

    `step_tmp`는 샌드박스 밖에서 만든 단계 전용 폴더다. 그 안에 `tmp/`(쓰기 허용)와 `sandbox/`(프로필, 쓰기 막음)를 둔다.
    `deny_keychain`이면 키체인도 막는다(모델 CLI를 돌리지 않는 단계만).
    Linux 프록시 소켓은 경로 길이 상한 때문에 짧은 개인 폴더(`/tmp/autoco-px-*`)에 두고 끝나면 지운다.
    """
    tmp = step_tmp / "tmp"
    private = step_tmp / "sandbox"
    for folder in (tmp, private):
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    hosts = frozenset(allowed_hosts)
    proxy: EgressProxy | None = None
    route: ProxyRoute | None = None
    socket_dir: Path | None = None
    try:
        if hosts:
            unix: Path | None = None
            if sandbox_kind() == "bubblewrap":
                socket_dir = short_socket_dir()
                unix = socket_dir / "proxy.sock"
            proxy = EgressProxy(hosts, on_event=on_event, unix_path=unix)
            await proxy.start()
            route = ProxyRoute(proxy.port, unix)
        policy = SandboxPolicy(
            write_paths=write_paths((work_dir, tmp, *extra_write)),
            deny_read=(
                *default_deny_read(home, data_dir),
                *(keychain_paths(home) if deny_keychain else ()),
                private,
            ),
            proxy=route,
            deny_write=write_paths(deny_write),
            deny_keychain=deny_keychain,
        )
        env = {
            **proxy_env(route),
            "TMPDIR": str(tmp),
            "TMP": str(tmp),
            "TEMP": str(tmp),
            # Claude Code는 TMPDIR 대신 이 값 아래에 작업용 임시 폴더를 만든다(P1 설계 15장)
            "CLAUDE_CODE_TMPDIR": str(tmp),
        }
        yield SandboxSession(policy=policy, profile_dir=private, env=env)
    finally:
        if proxy is not None:
            await proxy.close()
        if socket_dir is not None:
            shutil.rmtree(socket_dir, ignore_errors=True)

"""환경 점검(`GET /api/environment`, 계약 5장). 결과는 30초 기억한다.

로그인 상태는 각 CLI에 물어 참·거짓만 남긴다(계정 이름·토큰은 읽지 않는다).
"""

from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import shutil
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from autoco_agent import __version__, install_kind
from autoco_agent.config import Settings
from autoco_agent.runtime.claude import parse_version
from autoco_agent.runtime.process import ProcessStartError, child_env, run_process
from autoco_agent.runtime.runners import RUNNERS, RunnerSpec
from autoco_agent.runtime.sandbox import SandboxStatus, current_status

PROBE_TIMEOUT = 10.0
CACHE_SECONDS = 30.0
SIZE_LIMIT_FILES = 200_000
_SCOPES = re.compile(r"Token scopes:\s*(.*)")
_QUOTED = re.compile(r"'([^']{1,100})'")


@dataclass(frozen=True)
class ToolCheck:
    name: str
    command: str
    required: bool
    login_args: list[str] | None
    hint_missing: str
    hint_logged_out: str | None
    pass_env: tuple[str, ...] = ()
    fixed_env: tuple[tuple[str, str], ...] = ()
    # 실행기(등록부). 실행기는 하나 이상 준비되면 되므로 하나하나는 필수가 아니다(설계 P3 2장)
    runner: bool = False


async def _run(command: str, args: list[str], settings: Settings, tool: ToolCheck) -> tuple[int, str]:
    code, out, _ = await _run_both(command, args, settings, tool)
    return code, out


async def _run_both(
    command: str, args: list[str], settings: Settings, tool: ToolCheck
) -> tuple[int, str, str]:
    """(종료 코드, stdout, stderr 앞부분). 없으면 127, 시간 초과·시작 실패면 124."""
    executable = shutil.which(command, path=settings.child_path)
    if executable is None:
        return 127, "", ""
    lines: list[str] = []

    def on_line(line: object) -> None:
        if isinstance(line, bytes) and len(lines) < 200:
            lines.append(line.decode("utf-8", "replace"))

    try:
        result = await asyncio.wait_for(
            run_process(
                [executable, *args],
                cwd=Path.home(),
                env=child_env(settings.child_path, tool.pass_env, dict(tool.fixed_env)),
                on_line=on_line,
                kill_grace=1.0,
            ),
            PROBE_TIMEOUT,
        )
    except (TimeoutError, ProcessStartError):
        return 124, "", ""
    return result.exit_code, "\n".join(lines), result.stderr


def gh_scopes(output: str) -> list[str] | None:
    """`gh auth status`의 "Token scopes: 'repo', ..." 줄. 줄이 없으면(세분화 토큰 등) None."""
    match = _SCOPES.search(output)
    if match is None:
        return None
    return _QUOTED.findall(match.group(1))[:50]


def _claude_logged_in(output: str) -> bool | None:
    try:
        value = json.loads(output).get("loggedIn")
    except (ValueError, AttributeError):
        return None
    return value if isinstance(value, bool) else None


def os_info() -> dict[str, Any]:
    """OS 이름·버전·지원 여부. Linux는 배포판 이름(`/etc/os-release`)을 버전으로 보인다."""
    if sys.platform == "darwin":
        return {"name": "macOS", "version": platform.mac_ver()[0] or None, "supported": True}
    if sys.platform.startswith("linux"):
        try:
            release = platform.freedesktop_os_release()
        except OSError:
            release = {}
        version = release.get("PRETTY_NAME") or platform.release() or None
        return {"name": "Linux", "version": version[:100] if version else None, "supported": True}
    return {"name": platform.system() or sys.platform, "version": None, "supported": False}


def install_hint(tool: str) -> str:
    """설치 안내(OS마다 다른 명령)."""
    linux = sys.platform.startswith("linux")
    if tool == "gh":
        if linux:
            return "gh CLI를 설치하세요: 배포판 패키지(예: `sudo apt install gh`) 또는 cli.github.com의 안내"
        return "gh CLI를 설치하세요: brew install gh"
    if tool == "git":
        return (
            "git을 설치하세요: sudo apt install git" if linux else "git을 설치하세요: xcode-select --install"
        )
    raise ValueError(tool)


class EnvironmentProbe:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._cached: tuple[float, dict[str, Any]] | None = None
        self._lock = asyncio.Lock()
        # 라벨 트리거 폴러 상태(앱이 넣는다). 캐시하지 않고 부를 때마다 읽는다
        self.poller_status: Callable[[], dict[str, Any]] | None = None

    def tools(self) -> list[ToolCheck]:
        s = self.settings
        # 실행기는 등록부에서(설계 P3 2장), 그 뒤에 gh·git
        runners = [_runner_check(spec, s) for spec in RUNNERS.values()]
        return [
            *runners,
            ToolCheck(
                "gh",
                s.gh_command,
                True,
                ["auth", "status"],
                install_hint("gh"),
                "터미널에서 `gh auth login`을 실행하세요",
                ("GH_CONFIG_DIR",),
                # GitHub 호스트는 AUTOCO_AGENT_GITHUB_URL 하나가 기준(runtime.github와 같다)
                (("GH_HOST", s.github_host),) if s.github_host else (),
            ),
            ToolCheck("git", s.git_command, True, None, install_hint("git"), None),
        ]

    async def check_runner(self, spec: RunnerSpec) -> dict[str, Any]:
        """실행기 하나의 설치·버전·로그인(실행기 노드가 실행 때 부른다, 설계 P3 3.1). 기억하지 않는다."""
        return await self._check(_runner_check(spec, self.settings))

    async def snapshot(self, refresh: bool = False) -> dict[str, Any]:
        async with self._lock:
            now = time.monotonic()
            if refresh or not self._cached or now - self._cached[0] >= CACHE_SECONDS:
                self._cached = (time.monotonic(), await self._collect())
            result = self._cached[1]
        poller = self.poller_status() if self.poller_status is not None else None
        return {
            **result,
            "poller": poller or {"activeFlows": 0, "lastPollAt": None, "rateLimitedUntil": None},
        }

    async def _collect(self) -> dict[str, Any]:
        tools = await asyncio.gather(*(self._check(t) for t in self.tools()))
        sandbox = await current_status(self.settings.child_path)
        return {
            "os": os_info(),
            "python": {"version": platform.python_version()},
            "app": {
                "version": __version__,
                "install": install_kind(),
                "port": self.settings.port,
                "concurrency": self.settings.concurrency,
                "retentionDays": self.settings.retention_days,
            },
            "dataDir": {
                "path": str(self.settings.data_dir),
                "sizeBytes": await asyncio.to_thread(self._size),
            },
            "tools": list(tools),
            "sandbox": _sandbox_json(sandbox),
        }

    async def _check(self, tool: ToolCheck) -> dict[str, Any]:
        code, output = await _run(tool.command, ["--version"], self.settings, tool)
        if code == 127:
            return self._tool_json(tool, False, None, None, None, tool.hint_missing)
        version = output.strip().splitlines()[0][:100] if code == 0 and output.strip() else None
        runner = RUNNERS.get(tool.name)
        outdated = runner.too_old(parse_version(version or "")) if runner is not None else None
        logged_in, scopes = await self._logged_in(tool)
        hint = tool.hint_logged_out if logged_in is False else None
        if outdated and runner is not None and runner.hint_outdated:
            hint = runner.hint_outdated
        return self._tool_json(tool, True, version, logged_in, outdated, hint, scopes)

    async def _logged_in(self, tool: ToolCheck) -> tuple[bool | None, list[str] | None]:
        """(로그인 여부, gh 토큰 범위). 범위는 gh만 본다(계정 이름·토큰은 남기지 않는다)."""
        if tool.login_args is None:
            return None, None
        code, output, errors = await _run_both(tool.command, tool.login_args, self.settings, tool)
        if code == 124:
            return None, None
        if tool.name == "claude":
            return _claude_logged_in(output), None
        # gh는 버전에 따라 상태를 stdout이나 stderr에 쓴다
        scopes = gh_scopes(output + "\n" + errors) if tool.name == "gh" and code == 0 else None
        return code == 0, scopes

    @staticmethod
    def _tool_json(
        tool: ToolCheck,
        installed: bool,
        version: str | None,
        logged_in: bool | None,
        outdated: bool | None,
        hint: str | None,
        scopes: list[str] | None = None,
    ) -> dict[str, Any]:
        return {
            "name": tool.name,
            "required": tool.required,
            "runner": tool.runner,
            "installed": installed,
            "version": version,
            "loggedIn": logged_in,
            "outdated": outdated,
            "hint": hint,
            "scopes": scopes,
        }

    def _size(self) -> int:
        total = 0
        seen = 0
        for root, _dirs, files in os.walk(self.settings.data_dir):
            for name in files:
                seen += 1
                if seen > SIZE_LIMIT_FILES:
                    return total
                try:
                    total += os.lstat(os.path.join(root, name)).st_size
                except OSError:
                    continue
        return total


def _runner_check(spec: RunnerSpec, settings: Settings) -> ToolCheck:
    return ToolCheck(
        spec.id,
        spec.command(settings),
        False,
        list(spec.login_args),
        spec.hint_missing,
        spec.hint_logged_out,
        spec.probe_env,
        runner=True,
    )


def _sandbox_json(status: SandboxStatus) -> dict[str, Any]:
    return {
        "kind": status.kind,
        "available": status.available,
        "version": status.version,
        "checkedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(status.checked_at)),
        "checks": [{"name": c.name, "passed": c.passed} for c in status.checks],
        "hint": status.hint,
    }

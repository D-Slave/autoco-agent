"""gh·git 실행(설계 1장 GitHub).

- GitHub 토큰은 쓸 때마다 `gh auth token`으로 받아 이 단계 메모리에서만 쓴다. 저장·로그 금지(받자마자 가림 목록에 넣는다).
- 토큰은 argv에 넣지 않는다: gh에는 `GH_TOKEN` 환경변수로, git에는 값 없이 변수 이름만 적힌 credential helper +
  `AUTOCO_GIT_TOKEN` 환경변수로 넘긴다.
- credential helper는 `protocol=https`이고 `host`가 설정한 GitHub 호스트(`AUTOCO_AGENT_GITHUB_URL`의 호스트)와 같을 때만
  토큰을 준다(리다이렉트·서브모듈·다른 원격으로 토큰이 새지 않게).
- GitHub 호스트는 `AUTOCO_AGENT_GITHUB_URL` 하나가 기준이다. gh에는 그 호스트를 `GH_HOST`로 넘기고, 사용자 환경의
  `GH_HOST`가 다르면 고정 문구로 거절한다.
- git은 훅을 끄고(`core.hooksPath=/dev/null`) 터미널 질문을 끈다(`GIT_TERMINAL_PROMPT=0`).
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.process import Oversize, ProcessStartError, child_env, run_process

GH_PASS_ENV = ("GH_CONFIG_DIR",)
GH_FIXED_ENV = {
    "GH_PROMPT_DISABLED": "1",
    "GH_NO_UPDATE_NOTIFIER": "1",
    "NO_COLOR": "1",
    "GH_SPINNER_DISABLED": "1",
}
GIT_FIXED_ENV = {"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
TOKEN_ENV = "AUTOCO_GIT_TOKEN"  # noqa: S105 (환경변수 이름, 값 아님)
HOST_ENV = "AUTOCO_GIT_HOST"
HOST_MISMATCH = "GH_HOST가 AUTOCO_AGENT_GITHUB_URL의 호스트와 다릅니다(하나로 맞추세요)"
# 값 없이 환경변수 이름만 적는다(argv에 비밀값 없음). git이 stdin으로 주는 protocol·host를 보고
# https + 설정한 호스트일 때만 답한다. 그 밖에는 아무것도 출력하지 않는다(git은 다음 방법으로 넘어가고, 질문은 꺼져 있다)
CREDENTIAL_HELPER = (
    '!f() { test "$1" = get || exit 0; p=; h=; '
    'while IFS= read -r l; do case "$l" in protocol=*) p="${l#protocol=}";; '
    "host=*) h=\"${l#host=}\";; '') break;; esac; done; "
    f'test "$p" = https && test -n "${{{HOST_ENV}}}" && test "$h" = "${{{HOST_ENV}}}" || exit 0; '
    f'echo username=x-access-token; echo "password=${{{TOKEN_ENV}}}"; }}; f'
)
OUTPUT_LINES = 2000


class GitHubError(Exception):
    """gh·git 실패. 메시지는 고정 문구 + 가린 앞부분."""

    def __init__(self, kind: str, detail: str | None = None) -> None:
        super().__init__(kind)
        self.kind = kind  # "not_configured" | "github" | "git"
        self.detail = detail


@dataclass
class CommandOutput:
    exit_code: int
    lines: list[str]
    stderr: str

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


async def _run(
    ctx: StepContext, argv: list[str], cwd: Path, env: dict[str, str], stdin: bytes | None = None
) -> CommandOutput:
    lines: list[str] = []

    def on_line(line: bytes | Oversize) -> None:
        if isinstance(line, bytes) and len(lines) < OUTPUT_LINES:
            lines.append(line.decode("utf-8", "replace"))

    result = await run_process(
        argv,
        cwd=cwd,
        env=env,
        stdin=stdin,
        on_line=on_line,
        group=ctx.processes,
        kill_grace=ctx.settings.kill_grace_seconds,
    )
    return CommandOutput(result.exit_code, lines, result.stderr)


class GitHub:
    def __init__(self, ctx: StepContext) -> None:
        self.ctx = ctx
        self._token: str | None = None

    def _executable(self, command: str, kind: str) -> str:
        found = shutil.which(command, path=self.ctx.settings.child_path)
        if found is None:
            raise GitHubError(
                "not_configured" if kind == "github" else "git", f"{command} 실행 파일이 없습니다"
            )
        return found

    def _host(self) -> str | None:
        """설정한 GitHub 호스트(https일 때). 사용자 환경의 GH_HOST가 다르면 거절한다."""
        host = self.ctx.settings.github_host
        user_host = os.environ.get("GH_HOST", "").strip().lower()
        if host is not None and user_host and user_host != host:
            raise GitHubError("not_configured", HOST_MISMATCH)
        return host

    def _gh_env(self, extra: dict[str, str]) -> dict[str, str]:
        host = self._host()
        fixed = {**GH_FIXED_ENV, **({"GH_HOST": host} if host else {}), **extra}
        return child_env(self.ctx.settings.child_path, GH_PASS_ENV, fixed)

    async def token(self) -> str:
        if self._token is not None:
            return self._token
        gh = self._executable(self.ctx.settings.gh_command, "github")
        env = self._gh_env({})
        try:
            out = await _run(self.ctx, [gh, "auth", "token"], self.ctx.work_dir, env)
        except ProcessStartError:
            raise GitHubError("not_configured", "gh를 시작할 수 없습니다") from None
        token = out.lines[0].strip() if out.exit_code == 0 and out.lines else ""
        if not token:
            raise GitHubError("not_configured", "gh auth token이 토큰을 주지 않았습니다(gh auth login 필요)")
        self.ctx.scrubber.add_secret(token)
        self._token = token
        return token

    async def gh(self, args: list[str], stdin: bytes | None = None) -> CommandOutput:
        gh = self._executable(self.ctx.settings.gh_command, "github")
        env = self._gh_env({"GH_TOKEN": await self.token()})
        try:
            out = await _run(self.ctx, [gh, *args], self.ctx.work_dir, env, stdin)
        except ProcessStartError:
            raise GitHubError("not_configured", "gh를 시작할 수 없습니다") from None
        if out.exit_code != 0:
            raise GitHubError("github", self.ctx.scrubber.head(out.stderr.strip() or out.text, 500))
        return out

    async def gh_capture(self, args: list[str], max_bytes: int) -> CommandOutput:
        """종료 코드와 상관없이 stdout 줄을 모두(합계 max_bytes까지) 돌려준다. 넘으면 GitHubError("github")."""
        gh = self._executable(self.ctx.settings.gh_command, "github")
        env = self._gh_env({"GH_TOKEN": await self.token()})
        lines: list[str] = []
        state = {"bytes": 0, "over": False}

        def on_line(line: bytes | Oversize) -> None:
            if isinstance(line, Oversize) or state["bytes"] + len(line) > max_bytes:
                state["over"] = True
                return
            state["bytes"] += len(line) + 1
            lines.append(line.decode("utf-8", "replace"))

        try:
            result = await run_process(
                [gh, *args],
                cwd=self.ctx.work_dir,
                env=env,
                on_line=on_line,
                group=self.ctx.processes,
                kill_grace=self.ctx.settings.kill_grace_seconds,
                # gh api는 TTY가 아니면 JSON을 한 줄로 내므로 한 줄 상한도 합계 상한과 같게 둔다
                max_line=max_bytes,
            )
        except ProcessStartError:
            raise GitHubError("not_configured", "gh를 시작할 수 없습니다") from None
        if state["over"]:
            raise GitHubError("github", "gh 출력이 너무 큽니다")
        return CommandOutput(result.exit_code, lines, result.stderr)

    async def gh_json(self, args: list[str]) -> Any:
        out = await self.gh(args)
        try:
            return json.loads(out.text)
        except ValueError:
            raise GitHubError("github", "gh 출력이 JSON이 아닙니다") from None

    async def git(self, args: list[str], cwd: Path, with_token: bool = False) -> CommandOutput:
        git = self._executable(self.ctx.settings.git_command, "git")
        fixed = dict(GIT_FIXED_ENV)
        config = ["-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
        if with_token:
            fixed[HOST_ENV] = self._host() or ""
            fixed[TOKEN_ENV] = await self.token()
            config += ["-c", "credential.helper=", "-c", f"credential.helper={CREDENTIAL_HELPER}"]
        env = child_env(self.ctx.settings.child_path, (), fixed)
        try:
            out = await _run(self.ctx, [git, *config, *args], cwd, env)
        except ProcessStartError:
            raise GitHubError("git", "git을 시작할 수 없습니다") from None
        if out.exit_code != 0:
            raise GitHubError("git", self.ctx.scrubber.head(out.stderr.strip() or out.text, 500))
        return out

    def clone_url(self, repo: str) -> str:
        return f"{self.ctx.settings.github_url}/{repo}.git"

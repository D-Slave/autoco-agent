"""`claude -p` 읽기 전용 실행기(설계 노드).

- 사용자 컴퓨터에 이미 로그인된 claude CLI를 쓴다. 토큰을 받거나 저장하지 않는다. 자식 환경은 허용 목록(HOME·USER 등)이라
  claude가 자기 로그인 정보(키체인·설정 폴더)를 찾을 수 있다.
- 인자: `-p --output-format stream-json --verbose --restricted --tools Read,Grep,Glob --allowedTools Read,Grep,Glob
  --permission-mode default --strict-mcp-config --no-session-persistence --json-schema <스키마> --append-system-prompt-file <스킬>`.
  프롬프트는 stdin. `--restricted`는 사용자·프로젝트 설정 파일(훅 포함)을 읽지 않는다.
- 실행 중 도구 목록 강제: `system/init`의 도구·권한 모드, `assistant`의 `tool_use`가 읽기 전용 밖이면 즉시 프로세스 트리를 멈춘다.
- 시작 전 `claude --version`을 본다. `--restricted`를 지원하는 최소 버전(MIN_CLAUDE_VERSION)보다 낮으면 실행하지 않고
  CLAUDE_TOO_OLD로 바로 실패한다(버전을 읽을 수 없으면 그대로 진행).
- 결과 판별: 인증 실패 → MODEL_AUTH_FAILED, 한도 → MODEL_RATE_LIMITED, 결과 없음·오류 → MODEL_FAILED,
  `structured_output` 없음 → INVALID_OUTPUT.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.process import (
    Oversize,
    ProcessStartError,
    child_env,
    run_process,
    run_until_stopped,
)
from autoco_agent.runtime.sandbox import SandboxSession, SandboxUnavailable
from autoco_agent.runtime.usage_meter import ModelCall, claude_tokens

READ_ONLY_TOOLS = ("Read", "Grep", "Glob")
# 구현 노드: 파일 고치기·명령(샌드박스 안). WebFetch·WebSearch·Task 등은 켜지 않는다
WRITE_TOOLS = ("Read", "Grep", "Glob", "Edit", "Write", "Bash")
STRUCTURED_OUTPUT = "StructuredOutput"
ALLOWED_INIT_TOOLS = frozenset((*READ_ONLY_TOOLS, STRUCTURED_OUTPUT))
PERMISSION_MODE = "default"
# 쓰기 노드는 허용 목록 밖 도구를 묻지 않고 거부한다(사람이 없는 실행)
WRITE_PERMISSION_MODE = "dontAsk"
# 모델 API만 프록시로 허용한다(설계 P1 15.1)
CLAUDE_HOSTS = ("api.anthropic.com",)
CLAUDE_PASS_ENV = ("CLAUDE_CONFIG_DIR", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
CLAUDE_FIXED_ENV = {"DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
DETAIL_BYTES = 500
# `--restricted`를 지원하는 가장 낮은 claude CLI 버전
MIN_CLAUDE_VERSION = (2, 1, 248)
VERSION_TIMEOUT = 10.0
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def parse_version(text: str) -> tuple[int, int, int] | None:
    """`2.1.250 (Claude Code)` 같은 글에서 첫 x.y.z. 없으면 None."""
    match = _VERSION.search(text)
    if match is None:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def version_text(version: tuple[int, int, int]) -> str:
    return ".".join(str(part) for part in version)


def claude_too_old(version: tuple[int, int, int] | None) -> bool | None:
    return None if version is None else version < MIN_CLAUDE_VERSION


@dataclass
class ModelRun:
    """모델 실행 결과. 성공이면 output, 실패면 error."""

    output: dict[str, Any] | None = None
    usage: dict[str, Any] | None = None
    error: StepErrorCode | None = None
    detail: str | None = None


@dataclass
class StreamState:
    init_seen: bool = False
    assistant_errors: list[str] = field(default_factory=list)
    rate_limit_status: str | None = None
    result: dict[str, Any] | None = None
    violation: str | None = None
    malformed: int = 0
    oversize: int = 0
    allowed: frozenset[str] = ALLOWED_INIT_TOOLS
    permission_mode: str = PERMISSION_MODE
    call: ModelCall | None = None


def claude_arguments(
    model: str,
    schema: dict[str, Any],
    skill: Path,
    tools_list: tuple[str, ...] = READ_ONLY_TOOLS,
    permission_mode: str = PERMISSION_MODE,
    max_turns: int | None = None,
) -> list[str]:
    tools = ",".join(tools_list)
    head = (
        ["-p"]
        + (["--model", model] if model else [])
        + (["--max-turns", str(max_turns)] if max_turns else [])
    )
    return [
        *head,
        "--output-format",
        "stream-json",
        "--verbose",
        "--restricted",
        "--tools",
        tools,
        "--allowedTools",
        tools,
        "--permission-mode",
        permission_mode,
        "--strict-mcp-config",
        "--no-session-persistence",
        "--json-schema",
        json.dumps(schema, separators=(",", ":")),
        "--append-system-prompt-file",
        str(skill.resolve()),
    ]


def check_tools(message: dict[str, Any], state: StreamState) -> str | None:
    """도구 목록 위반이면 고정 문구, 아니면 None."""
    kind = message.get("type")
    if kind == "system" and message.get("subtype") == "init":
        state.init_seen = True
        tools = message.get("tools")
        if not isinstance(tools, list):
            return "도구 목록을 확인할 수 없습니다"
        if any(not isinstance(t, str) or t not in state.allowed for t in tools):
            return "허용 밖의 도구가 켜져 있습니다"
        if message.get("permissionMode") != state.permission_mode:
            return "권한 모드가 기대와 다릅니다"
        return None
    if kind != "assistant":
        return None
    if not state.init_seen:
        return "도구 목록을 확인하기 전에 모델이 움직였습니다"
    for block in _content(message):
        if block.get("type") == "tool_use" and block.get("name") not in state.allowed:
            return "허용 밖의 도구를 부르려 했습니다"
    return None


def _content(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message.get("message", {}).get("content") if isinstance(message.get("message"), dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def log_message(ctx: StepContext, message: dict[str, Any], state: StreamState) -> None:
    """stream-json 한 줄 → 단계 로그(가림은 ctx.log가 한다), 판별용 값은 state에."""
    kind = message.get("type")
    if kind == "assistant":
        _log_assistant(ctx, message, state)
    elif kind == "user":
        _log_tool_results(ctx, message)
    elif kind == "system":
        _log_system(ctx, message)
    elif kind == "rate_limit_event":
        info = message.get("rate_limit_info")
        if isinstance(info, dict) and isinstance(info.get("status"), str):
            state.rate_limit_status = info["status"]
    elif kind == "result":
        state.result = message
        ctx.log("result", "모델 실행이 끝났습니다" + (" (오류)" if message.get("is_error") else ""))


def _log_assistant(ctx: StepContext, message: dict[str, Any], state: StreamState) -> None:
    body = message.get("message")
    usage = body.get("usage") if isinstance(body, dict) else None
    if state.call is not None and isinstance(body, dict) and isinstance(body.get("id"), str) and usage:
        state.call.message(body["id"], claude_tokens(usage))
    error = message.get("error")
    if isinstance(error, str):
        state.assistant_errors.append(error)
    for block in _content(message):
        if block.get("type") == "text" and isinstance(block.get("text"), str) and block["text"].strip():
            ctx.log("system" if error else "text", block["text"])
        elif block.get("type") == "tool_use":
            name = str(block.get("name", "?"))[:100]
            ctx.log("tool_call", _tool_target(name, block.get("input")), tool=name)


def _tool_target(name: str, raw: Any) -> str:
    if name == STRUCTURED_OUTPUT or not isinstance(raw, dict):
        return "결과 제출" if name == STRUCTURED_OUTPUT else ""
    if name == "Bash" and isinstance(raw.get("command"), str):
        return str(raw["command"])[:300]
    for key in ("file_path", "pattern", "path"):
        if isinstance(raw.get(key), str):
            return str(raw[key])
    return ""


def _log_tool_results(ctx: StepContext, message: dict[str, Any]) -> None:
    for block in _content(message):
        if block.get("type") != "tool_result":
            continue
        content = block.get("content")
        if isinstance(content, list):
            content = "\n".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
        ctx.log("tool_result", str(content or ""), is_error=bool(block.get("is_error")))


def _log_system(ctx: StepContext, message: dict[str, Any]) -> None:
    subtype = message.get("subtype")
    if subtype == "permission_denied":
        ctx.log("denied", str(message.get("message") or ""), tool=str(message.get("tool_name", "?"))[:100])
    elif subtype == "api_retry":
        ctx.log("system", f"API 재시도 {message.get('attempt', 0)}/{message.get('max_retries', 0)}")
    elif subtype == "init":
        ctx.log("worker", "모델 실행을 시작했습니다")


def usage_of(result: dict[str, Any]) -> dict[str, Any]:
    def number(value: Any) -> int:
        return int(value) if isinstance(value, int | float) else 0

    cost = result.get("total_cost_usd")
    return {
        **claude_tokens(result.get("usage")),
        "costUsd": float(cost) if isinstance(cost, int | float) else None,
        "durationMs": number(result.get("duration_ms")),
        "numTurns": number(result.get("num_turns")),
    }


def classify(state: StreamState, exit_code: int, stderr: str, ctx: StepContext) -> ModelRun:
    result = state.result
    detail = _detail(result, stderr, ctx)
    status = result.get("api_error_status") if result else None
    usage = usage_of(result) if result else None
    if "authentication_failed" in state.assistant_errors or status in (401, 403):
        return ModelRun(error=StepErrorCode.MODEL_AUTH_FAILED, detail=detail, usage=usage)
    failed = result is None or bool(result.get("is_error")) or exit_code != 0
    if (
        "rate_limit" in state.assistant_errors
        or status == 429
        or (failed and state.rate_limit_status == "rejected")
    ):
        return ModelRun(error=StepErrorCode.MODEL_RATE_LIMITED, detail=detail, usage=usage)
    if result is None and state.oversize and exit_code == 0:
        return ModelRun(error=StepErrorCode.INVALID_OUTPUT, detail="결과 줄이 너무 큽니다")
    if failed:
        return ModelRun(
            error=StepErrorCode.MODEL_FAILED, detail=detail or f"종료 코드 {exit_code}", usage=usage
        )
    structured = result.get("structured_output") if result else None
    if not isinstance(structured, dict):
        return ModelRun(
            error=StepErrorCode.INVALID_OUTPUT, detail="structured_output이 없습니다", usage=usage
        )
    return ModelRun(output=structured, usage=usage)


def _detail(result: dict[str, Any] | None, stderr: str, ctx: StepContext) -> str | None:
    text = result.get("result") if result else None
    raw = text if isinstance(text, str) and text.strip() else stderr
    if not raw.strip():
        return None
    return ctx.scrubber.head(raw.strip(), DETAIL_BYTES)


async def run_claude(
    ctx: StepContext,
    prompt: str,
    schema: dict[str, Any],
    skill: Path,
    model: str,
    *,
    tools: tuple[str, ...] = READ_ONLY_TOOLS,
    sandbox: SandboxSession | None = None,
    max_turns: int | None = None,
) -> ModelRun:
    """읽기 전용(기본) 또는 `tools`로 고른 도구로 claude를 돌린다. `sandbox`가 있으면 그 안에서(설계 P1 4.2)."""
    executable = shutil.which(ctx.settings.claude_command, path=ctx.settings.child_path)
    if executable is None:
        return ModelRun(
            error=StepErrorCode.MODEL_NOT_CONFIGURED, detail="claude 실행 파일을 찾을 수 없습니다"
        )
    version = await _claude_version(ctx, executable)
    if version is not None and claude_too_old(version):
        ctx.log("worker", f"claude CLI {version_text(version)}는 너무 오래됐습니다", is_error=True)
        return ModelRun(
            error=StepErrorCode.CLAUDE_TOO_OLD,
            detail=f"지금 {version_text(version)}, 필요 {version_text(MIN_CLAUDE_VERSION)} 이상",
        )
    writes = tools != READ_ONLY_TOOLS
    mode = WRITE_PERMISSION_MODE if writes else PERMISSION_MODE
    state = StreamState(
        allowed=frozenset((*tools, STRUCTURED_OUTPUT)),
        permission_mode=mode,
        call=ctx.usage.start("claude", model),
    )
    violated = asyncio.Event()

    def on_line(line: bytes | Oversize) -> None:
        if isinstance(line, Oversize):
            state.oversize += 1
            ctx.log("worker", f"모델 출력 한 줄({line.size}바이트)이 상한을 넘어 건너뛰었습니다")
            return
        message = _parse(line)
        if message is None:
            state.malformed += 1
            return
        violation = check_tools(message, state)
        if violation is not None and state.violation is None:
            state.violation = violation
            violated.set()
            return
        log_message(ctx, message, state)

    try:
        argv = [executable, *claude_arguments(model, schema, skill, tools, mode, max_turns)]
        fixed = {**CLAUDE_FIXED_ENV, **(sandbox.env if sandbox is not None else {})}
        finished = await run_until_stopped(
            run_process(
                sandbox.wrap(argv) if sandbox is not None else argv,
                cwd=ctx.work_dir / "repo",
                env=child_env(ctx.settings.child_path, CLAUDE_PASS_ENV, fixed),
                stdin=prompt.encode("utf-8"),
                on_line=on_line,
                group=ctx.processes,
                kill_grace=ctx.settings.kill_grace_seconds,
            ),
            violated,
        )
    except (ProcessStartError, SandboxUnavailable):
        return ModelRun(error=StepErrorCode.MODEL_NOT_CONFIGURED, detail="claude를 시작할 수 없습니다")
    if finished is None:
        ctx.log("worker", "허용되지 않은 도구 때문에 모델 실행을 멈췄습니다", is_error=True)
        return ModelRun(error=StepErrorCode.MODEL_TOOL_VIOLATION, detail=state.violation)
    outcome = classify(state, finished.exit_code, finished.stderr, ctx)
    if state.result is not None and state.call is not None:
        state.call.finish(usage_of(state.result))  # result 줄의 합계(비용 포함)가 흐름에서 센 값보다 정확하다
    return outcome


async def _claude_version(ctx: StepContext, executable: str) -> tuple[int, int, int] | None:
    lines: list[str] = []

    def on_line(line: bytes | Oversize) -> None:
        if isinstance(line, bytes) and len(lines) < 5:
            lines.append(line.decode("utf-8", "replace"))

    try:
        result = await asyncio.wait_for(
            run_process(
                [executable, "--version"],
                cwd=ctx.work_dir,
                env=child_env(ctx.settings.child_path, CLAUDE_PASS_ENV, CLAUDE_FIXED_ENV),
                on_line=on_line,
                group=ctx.processes,
                kill_grace=ctx.settings.kill_grace_seconds,
            ),
            VERSION_TIMEOUT,
        )
    except (TimeoutError, ProcessStartError):
        return None
    return parse_version("\n".join(lines)) if result.exit_code == 0 else None


def _parse(line: bytes) -> dict[str, Any] | None:
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None

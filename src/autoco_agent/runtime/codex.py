"""`codex exec` 읽기 전용 실행기(설계 노드의 선택 실행기).

- 사용자 컴퓨터에 로그인된 codex CLI를 쓴다(`CODEX_HOME`이 있으면 넘긴다). 토큰을 받거나 저장하지 않는다.
- 인자: `exec --json --sandbox read-only --skip-git-repo-check --ephemeral --output-schema <파일>
  --output-last-message <파일> -C <레포> -`. 프롬프트(스킬 + 요청)는 stdin.
- 이벤트(JSON Lines): agent_message → text, command_execution → tool_call/tool_result, file_change → 즉시 멈춤(읽기 전용),
  turn.completed → 토큰, turn.failed·error → 실패.
- 결과: 종료 코드 0이고 결과 파일이 JSON 객체면 성공. 스키마는 모든 칸이 required·additionalProperties false인 엄격 모양이어야 한다.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.runtime.claude import ModelRun
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.process import (
    Oversize,
    ProcessResult,
    ProcessStartError,
    child_env,
    run_process,
    run_until_stopped,
)
from autoco_agent.runtime.sandbox import SandboxSession, SandboxUnavailable
from autoco_agent.runtime.usage_meter import ModelCall, codex_tokens

CODEX_PASS_ENV = ("CODEX_HOME", "OPENAI_API_KEY")
# 구현 노드가 프록시로 허용하는 호스트(API 키·ChatGPT 로그인). 실제 Codex로 아직 확인하지 못했다(설계 P1 15.1)
CODEX_HOSTS = ("api.openai.com", "chatgpt.com", "auth.openai.com")
RESULT_LIMIT = 1024 * 1024


@dataclass
class CodexState:
    errors: list[str] = field(default_factory=list)
    changed_files: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    turns: int = 0
    call: ModelCall | None = None


def codex_arguments(
    repo: Path, schema_file: Path, result_file: Path, model: str, write: bool = False
) -> list[str]:
    args = [
        "exec",
        "--json",
        "--sandbox",
        "workspace-write" if write else "read-only",
        "--skip-git-repo-check",
        "--ephemeral",
        "--output-schema",
        str(schema_file),
        "--output-last-message",
        str(result_file),
        "-C",
        str(repo),
    ]
    return [*args, *(["-m", model] if model else []), "-"]


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def handle_event(ctx: StepContext, event: dict[str, Any], state: CodexState) -> None:
    kind = event.get("type")
    item = _dict(event.get("item"))
    if kind in ("item.started", "item.completed"):
        _item(ctx, kind, item, state)
    elif kind == "turn.completed":
        tokens = codex_tokens(event.get("usage"))
        state.turns += 1
        state.input_tokens += tokens["inputTokens"]
        state.cached_tokens += tokens["cacheReadInputTokens"]
        state.output_tokens += tokens["outputTokens"]
        if state.call is not None:
            state.call.turn(tokens)
    elif kind in ("turn.failed", "error"):
        error = _dict(event.get("error"))
        message = str(error.get("message") or event.get("message") or "")
        state.errors.append(message)
        ctx.log("system", "Codex 오류: " + message, is_error=True)


def _item(ctx: StepContext, kind: str, item: dict[str, Any], state: CodexState) -> None:
    item_type = item.get("type")
    if item_type == "file_change":
        state.changed_files = True
    elif item_type == "agent_message" and kind == "item.completed":
        ctx.log("text", str(item.get("text") or ""))
    elif item_type == "command_execution" and kind == "item.started":
        command = item.get("command")
        text = " ".join(map(str, command)) if isinstance(command, list) else str(command or "")
        ctx.log("tool_call", text[:300], tool="shell")
    elif item_type == "command_execution":
        output = str(item.get("aggregated_output") or "")
        ctx.log("tool_result", output, is_error=item.get("exit_code") not in (0, None))


def _usage(state: CodexState) -> dict[str, Any]:
    return {
        "inputTokens": state.input_tokens,
        "outputTokens": state.output_tokens,
        "cacheReadInputTokens": state.cached_tokens,
        "cacheCreationInputTokens": 0,
        "costUsd": None,
        "durationMs": 0,
        "numTurns": state.turns,
    }


def _read_result(path: Path) -> dict[str, Any] | None:
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size > RESULT_LIMIT:
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


async def run_codex(
    ctx: StepContext,
    prompt: str,
    schema: dict[str, Any],
    skill: Path,
    model: str,
    *,
    write: bool = False,
    sandbox: SandboxSession | None = None,
) -> ModelRun:
    """읽기 전용(기본) 또는 `write`(작업 폴더 쓰기, Codex 자체 샌드박스 workspace-write). `sandbox`가 있으면 그 안에서."""
    executable = shutil.which(ctx.settings.codex_command, path=ctx.settings.child_path)
    if executable is None:
        return ModelRun(error=StepErrorCode.MODEL_NOT_CONFIGURED, detail="codex 실행 파일을 찾을 수 없습니다")
    scratch = ctx.work_dir / "codex"
    scratch.mkdir(mode=0o700, exist_ok=True)
    schema_file, result_file = scratch / "schema.json", scratch / "result.json"
    schema_file.write_text(json.dumps(schema), encoding="utf-8")
    result_file.unlink(missing_ok=True)
    state = CodexState(call=ctx.usage.start("codex", model))
    changed = asyncio.Event()

    def on_line(line: bytes | Oversize) -> None:
        if isinstance(line, Oversize):
            return
        with contextlib.suppress(ValueError):
            event = json.loads(line)
            if isinstance(event, dict):
                handle_event(ctx, event, state)
        if state.changed_files and not write:
            changed.set()

    full_prompt = skill.read_text(encoding="utf-8") + "\n\n---\n\n" + prompt
    argv = [executable, *codex_arguments(ctx.work_dir / "repo", schema_file, result_file, model, write)]
    try:
        finished = await run_until_stopped(
            run_process(
                sandbox.wrap(argv) if sandbox is not None else argv,
                cwd=ctx.work_dir / "repo",
                env=child_env(ctx.settings.child_path, CODEX_PASS_ENV, sandbox.env if sandbox else None),
                stdin=full_prompt.encode("utf-8"),
                on_line=on_line,
                group=ctx.processes,
                kill_grace=ctx.settings.kill_grace_seconds,
            ),
            changed,
        )
    except (ProcessStartError, SandboxUnavailable):
        return ModelRun(error=StepErrorCode.MODEL_NOT_CONFIGURED, detail="codex를 시작할 수 없습니다")
    if finished is None:
        return ModelRun(
            error=StepErrorCode.MODEL_TOOL_VIOLATION,
            detail="읽기 전용 실행에서 파일을 바꾸려 했습니다",
            usage=_usage(state),
        )
    outcome = _outcome(ctx, finished, state, result_file)
    if state.call is not None:
        state.call.finish(_usage(state))  # 프로세스가 끝까지 돌았으니 턴 합이 전부다
    return outcome


def _outcome(ctx: StepContext, finished: ProcessResult, state: CodexState, result_file: Path) -> ModelRun:
    if finished.exit_code != 0 or state.errors:
        detail = ctx.scrubber.head((state.errors[-1] if state.errors else finished.stderr).strip(), 500)
        return ModelRun(error=StepErrorCode.MODEL_FAILED, detail=detail or None, usage=_usage(state))
    output = _read_result(result_file)
    if output is None:
        return ModelRun(
            error=StepErrorCode.INVALID_OUTPUT, detail="결과 파일이 JSON 객체가 아닙니다", usage=_usage(state)
        )
    return ModelRun(output=output, usage=_usage(state))

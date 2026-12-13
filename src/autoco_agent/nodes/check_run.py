"""`check.run`: 레포 설정 파일의 검사 명령을 샌드박스에서 돌린다(설계 P1 5장·6장).

- 명령은 **기본 브랜치 커밋(`baseSha`)의 `.autoco-agent.yml`**에서만 읽는다. 구현이 이 파일을 바꿔도 이번 실행의 명령은 그대로다.
  레포에 그 파일이 없으면 **앱에 저장한 검사 설정**(`runtime/app_checks`, 작업 폴더 밖)을 쓴다.
- 단계마다 샌드박스 하나: 쓰기는 작업 폴더·단계 임시 폴더(`.git`·프롬프트 폴더는 막음), 바깥 연결은 `setup`의 `network` 호스트만.
- `setup`이 하나라도 실패하면 거기서 멈추고, `checks`는 모두 돌려 실패를 한꺼번에 알린다.
- 출력은 stdout·stderr를 합쳐 끝 200줄만 가려서 남긴다. 끝나면 작업 폴더를 커밋 상태로 되돌린다(무시 파일은 둔다).
- 통과: `passed`에 `change.checks`를 붙여서. 실패: `failed`에 지적(출처 `checks`).
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, Succeeded
from autoco_agent.nodes.change import ChangeValue, CheckResult, ChecksValue, make_feedback
from autoco_agent.nodes.checks_config import (
    FILE_NAME,
    MAX_BYTES,
    ChecksConfigError,
    PlannedStep,
    parse_config,
    plan,
)
from autoco_agent.nodes.common import github_failure, parse_input
from autoco_agent.runtime import app_checks
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.github import OUTPUT_LINES, GitHub, GitHubError
from autoco_agent.runtime.process import Oversize, ProcessStartError, child_env, run_process
from autoco_agent.runtime.sandbox import SandboxUnavailable, current_status, sandbox_session

TAIL_LINES = 200
TAIL_BYTES = 16_000
FEEDBACK_TAIL_BYTES = 1_500
MODE_BLOB = ("100644", "100755")


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="검사 실행")


async def read_config_bytes(github: GitHub, repo_dir: Path, base_sha: str) -> bytes | None:
    """base 커밋의 설정 파일 내용. 없으면 None. 일반 파일이 아니거나 너무 크면 ChecksConfigError."""
    listing = (await github.git(["ls-tree", "-z", base_sha, "--", FILE_NAME], repo_dir)).text.strip("\0\n")
    if not listing:
        return None
    meta, _, _path = listing.partition("\t")
    fields = meta.split()
    if len(fields) != 3 or fields[0] not in MODE_BLOB or fields[1] != "blob":
        raise ChecksConfigError(f"{FILE_NAME}는 일반 파일이어야 합니다")
    size = int((await github.git(["cat-file", "-s", fields[2]], repo_dir)).text.strip() or "0")
    if size > MAX_BYTES:
        raise ChecksConfigError(f"{FILE_NAME}가 {MAX_BYTES // 1024}KB보다 큽니다")
    out = await github.git(["cat-file", "blob", fields[2]], repo_dir)
    if len(out.lines) >= OUTPUT_LINES:
        raise ChecksConfigError(f"{FILE_NAME}의 줄이 너무 많습니다")
    return out.text.encode("utf-8")


def _tail(lines: deque[str], limit: int) -> str:
    text = "\n".join(lines)
    data = text.encode("utf-8")
    return text if len(data) <= limit else "…" + data[-limit:].decode("utf-8", "ignore")


async def run_step(ctx: StepContext, step: PlannedStep, index: int) -> CheckResult:
    tail: deque[str] = deque(maxlen=TAIL_LINES)

    def on_line(line: bytes | Oversize) -> None:
        if isinstance(line, Oversize):
            tail.append(f"(긴 줄 {line.size}바이트 생략)")
        else:
            tail.append(ctx.scrubber.clean(line.decode("utf-8", "replace").rstrip()))

    ctx.log(
        "worker",
        f"[{step.phase}] {step.name} 시작"
        + (f" · 허용 호스트 {', '.join(step.hosts)}" if step.hosts else ""),
    )
    started = time.monotonic()
    exit_code: int | None = None
    timed_out = False
    async with sandbox_session(
        work_dir=ctx.work_dir,
        step_tmp=ctx.work_dir / "steps" / ctx.step_id / f"check-{index}",
        home=Path.home(),
        data_dir=ctx.settings.data_dir,
        allowed_hosts=step.hosts,
        on_event=lambda kind, host: (
            ctx.log("worker", f"네트워크 {kind}: {host}") if kind != "connected" else None
        ),
        deny_write=(ctx.work_dir / "repo" / ".git", ctx.work_dir / "prompts"),
        extra_write=ctx.settings.sandbox_extra_write,
        # 검사 명령에는 모델이 없다: gh 토큰 등이 든 키체인을 막는다(설계 P1 15.10)
        deny_keychain=True,
    ) as box:
        env = child_env(ctx.settings.child_path, (), {**box.env, "CI": "true"})
        try:
            result = await asyncio.wait_for(
                run_process(
                    box.wrap(step.argv),
                    cwd=ctx.work_dir / "repo",
                    env=env,
                    on_line=on_line,
                    group=ctx.processes,
                    kill_grace=ctx.settings.kill_grace_seconds,
                ),
                step.timeout_seconds,
            )
            exit_code = result.exit_code
        except TimeoutError:
            timed_out = True
            tail.append(f"(시간 제한 {step.timeout_seconds // 60}분을 넘어 멈췄습니다)")
    passed = exit_code == 0 and not timed_out
    duration = int((time.monotonic() - started) * 1000)
    ctx.log(
        "worker",
        f"[{step.phase}] {step.name} "
        + ("통과" if passed else ("시간 초과" if timed_out else f"실패(종료 코드 {exit_code})")),
        is_error=not passed,
    )
    return CheckResult(
        name=step.name,
        phase=step.phase,
        passed=passed,
        exitCode=exit_code,
        timedOut=timed_out,
        durationMs=duration,
        outputTail=_tail(tail, TAIL_BYTES),
    )


async def _restore(github: GitHub, repo_dir: Path) -> None:
    await github.git(["reset", "-q", "--hard", "HEAD"], repo_dir)
    await github.git(["clean", "-q", "-fd"], repo_dir)


async def _load_steps(
    ctx: StepContext, github: GitHub, repo_dir: Path, change: ChangeValue
) -> list[PlannedStep] | Failed:
    try:
        raw = await read_config_bytes(github, repo_dir, change.baseSha)
        if raw is not None:
            ctx.log("worker", f"검사 설정: 레포의 {FILE_NAME}(기본 브랜치 커밋)")
        else:
            raw = app_checks.read_config(ctx.settings, change.repo)
            if raw is None:
                return Failed(StepErrorCode.CHECKS_NOT_CONFIGURED)
            ctx.log("worker", "검사 설정: 앱에 저장한 설정(레포에 파일이 없음)")
        return plan(parse_config(raw))
    except ChecksConfigError as error:
        return Failed(StepErrorCode.CHECKS_CONFIG_INVALID, ctx.scrubber.head(str(error), 500))
    except GitHubError as error:
        return github_failure(error)


async def _checkout(github: GitHub, repo_dir: Path, change: ChangeValue) -> Failed | None:
    try:
        await github.git(["checkout", "-q", change.branch], repo_dir)
        head = (await github.git(["rev-parse", "HEAD"], repo_dir)).text.strip()
    except GitHubError as error:
        return github_failure(error)
    if head != change.headSha:
        return Failed(StepErrorCode.INVALID_INPUT, "작업 브랜치가 변경의 머리 커밋과 다릅니다")
    return None


async def _run_all(
    ctx: StepContext, github: GitHub, repo_dir: Path, steps: list[PlannedStep]
) -> list[CheckResult] | Failed:
    results: list[CheckResult] = []
    try:
        for index, step in enumerate(steps):
            result = await run_step(ctx, step, index)
            results.append(result)
            if step.phase == "setup" and not result.passed:
                break
    except (ProcessStartError, SandboxUnavailable):
        return Failed(StepErrorCode.CHECKS_FAILED_TO_START)
    finally:
        try:
            await _restore(github, repo_dir)
        except GitHubError:
            ctx.log("worker", "검사 뒤 작업 폴더를 되돌리지 못했습니다", is_error=True)
    return results


async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    change = parse_input(ChangeValue, inputs.get("change"))
    repo_dir = ctx.work_dir / "repo"
    if change is None:
        return Failed(StepErrorCode.INVALID_INPUT, "변경 입력이 올바르지 않습니다")
    if not repo_dir.is_dir():
        return Failed(StepErrorCode.INVALID_INPUT, "가져온 레포가 작업 폴더에 없습니다")
    ctx.require(Permission.READ_REPO)
    github = GitHub(ctx)
    steps = await _load_steps(ctx, github, repo_dir, change)
    if isinstance(steps, Failed):
        return steps
    status = await current_status(ctx.settings.child_path)
    if not status.available:
        return Failed(StepErrorCode.SANDBOX_UNAVAILABLE, status.hint)
    failure = await _checkout(github, repo_dir, change)
    if failure is not None:
        return failure
    results = await _run_all(ctx, github, repo_dir, steps)
    if isinstance(results, Failed):
        return results
    return _to_result(change, results)


def _to_result(change: ChangeValue, results: list[CheckResult]) -> NodeResult:
    failed = [r for r in results if not r.passed]
    if not failed:
        checks = ChecksValue(checkedSha=change.headSha, passed=True, results=results)
        return Succeeded({"passed": change.model_copy(update={"checks": checks}).model_dump(mode="json")})
    items = [
        {
            "path": None,
            "line": None,
            "severity": "blocker",
            "text": f"[{r.phase}] {r.name}: "
            + ("시간 초과" if r.timedOut else f"종료 코드 {r.exitCode}")
            + ("\n" + _tail(deque(r.outputTail.splitlines()), FEEDBACK_TAIL_BYTES) if r.outputTail else ""),
        }
        for r in failed
    ]
    summary = f"검사 {len(results)}개 중 {len(failed)}개 실패: " + ", ".join(r.name for r in failed)
    # 명령별 결과는 화면(검사 출력 API)용으로 지적 값 옆에 둔다. 다음 모델에는 지적(items)만 간다
    checks = ChecksValue(checkedSha=change.headSha, passed=False, results=results)
    return Succeeded(
        {"failed": {**make_feedback("checks", summary, items), "checks": checks.model_dump(mode="json")}}
    )


DEFINITION = NodeDefinition(
    NodeSpec(
        type="check.run",
        type_version=1,
        title="검사 실행",
        description="레포 .autoco-agent.yml(기본 브랜치 커밋, 없으면 레포 관리의 검사 설정)의 setup·checks를 샌드박스에서 돌린다. 실패하면 되돌림으로",
        category="check",
        inputs=(Port("change", PortType.CHANGE, "변경"),),
        outputs=(
            Port("passed", PortType.CHANGE, "통과", branch=True),
            Port("failed", PortType.FEEDBACK, "실패", branch=True),
        ),
        params_model=Params,
        permissions=frozenset({Permission.READ_REPO}),
        timeout_seconds=4 * 3600,
        retry_safe=False,
        executes_commands=True,
        sandboxed=True,
    ),
    execute,
)

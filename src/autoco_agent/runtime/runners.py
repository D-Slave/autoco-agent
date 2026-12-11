"""실행기 등록부(설계 P3 2장): AI 노드가 일을 맡기는 CLI(Claude Code·Codex)마다 무엇을 할 수 있는지 한곳에 적는다.

- 코드로만 등록한다(사용자 확장은 나중). 셋째 실행기는 여기에 하나 더하고 `RunnerId`에 이름을 더하면 된다.
- 사용자가 CLI를 직접 설치·로그인한다. 토큰은 받거나 저장하지 않는다(vision 3장).
- 실제 실행은 `runtime.claude`·`runtime.codex`가 한다. 이 모듈은 그 값(호스트·넘길 환경변수·최소 버전·읽기 전용 방식)을
  모으고 하나의 모양(`RunnerSpec.run`)으로 부르게 한다. 동작은 P2와 같다.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, get_args

from autoco_agent.config import Settings
from autoco_agent.runtime.claude import (
    CLAUDE_HOSTS,
    CLAUDE_PASS_ENV,
    MIN_CLAUDE_VERSION,
    WRITE_TOOLS,
    ModelRun,
    run_claude,
    version_text,
)
from autoco_agent.runtime.codex import CODEX_HOSTS, run_codex
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.sandbox import SandboxSession

# 노드 설정의 실행기 칸(pydantic Literal). 등록부 `RUNNERS`의 열쇠와 같아야 한다(테스트가 본다)
RunnerId = Literal["claude", "codex"]
# 모델 이름 모양(직접 입력). 명령 인자로만 넘긴다
MODEL_PATTERN = r"^[A-Za-z0-9._\[\]-]{0,64}$"
# 능력 이름(AI 작업 노드의 `runner_needs`)
READONLY = "readonly"
SANDBOX_WRITE = "sandbox_write"


class RunModel(Protocol):
    def __call__(
        self,
        ctx: StepContext,
        prompt: str,
        schema: dict[str, Any],
        system: Path,
        model: str,
        *,
        write: bool = False,
        sandbox: SandboxSession | None = None,
        max_turns: int | None = None,
    ) -> Awaitable[ModelRun]: ...


@dataclass(frozen=True)
class ModelChoice:
    """알려진 모델(노드에서 고르는 목록). 목록 밖 이름은 직접 입력한다."""

    id: str
    title: str


@dataclass(frozen=True)
class RunnerSpec:
    id: str
    title: str
    # CLI 이름(설정 `AUTOCO_AGENT_<ID>_COMMAND`로 바꿀 수 있다)
    command: Callable[[Settings], str]
    min_version: tuple[int, int, int] | None
    # 파일을 고치지 못하게 돌릴 수 있다(설계·리뷰에 필요)
    readonly: bool
    # 읽기 전용 실행도 우리 바깥 샌드박스 안에서 돌린다(아니면 CLI 자체 읽기 전용 샌드박스만)
    readonly_in_box: bool
    # 우리 샌드박스 안에서 작업 폴더를 고칠 수 있다(구현에 필요)
    sandbox_write: bool
    usage_tokens: bool
    # 비용(추정)을 알려 준다
    usage_cost: bool
    # 샌드박스 안에서 열어 줄 바깥 주소(이 실행기 단계에서만)
    hosts: tuple[str, ...]
    # 환경 점검(버전·로그인)에 넘길 환경변수
    probe_env: tuple[str, ...]
    login_args: tuple[str, ...]
    # 시작하기 화면에 보일 고치는 명령: 로그인, 버전이 낮을 때(설계 P3 6장). 실행기는 하나 이상 준비되면 된다(2장)
    fix_login: str
    fix_update: str | None
    hint_missing: str
    hint_logged_out: str
    hint_outdated: str | None
    models: tuple[ModelChoice, ...]
    run: RunModel

    @property
    def capabilities(self) -> frozenset[str]:
        return frozenset(
            name for name, has in ((READONLY, self.readonly), (SANDBOX_WRITE, self.sandbox_write)) if has
        )

    def too_old(self, version: tuple[int, int, int] | None) -> bool | None:
        """최소 버전보다 낮은가. 최소 버전이 없거나 버전을 읽지 못했으면 None."""
        if self.min_version is None or version is None:
            return None
        return version < self.min_version


def _tagged(result: ModelRun, runner: str, model: str) -> ModelRun:
    """사용량에 실행기·모델 이름을 남긴다(사용량 화면의 실행기·모델별 표, 설계 P3 3.2). 모델을 비우면 null(CLI 기본)."""
    if result.usage is not None:
        result.usage = {**result.usage, "runner": runner, "model": model or None}
    return result


async def _run_claude(
    ctx: StepContext,
    prompt: str,
    schema: dict[str, Any],
    system: Path,
    model: str,
    *,
    write: bool = False,
    sandbox: SandboxSession | None = None,
    max_turns: int | None = None,
) -> ModelRun:
    if not write:
        return _tagged(await run_claude(ctx, prompt, schema, system, model, sandbox=sandbox), "claude", model)
    result = await run_claude(
        ctx, prompt, schema, system, model, tools=WRITE_TOOLS, sandbox=sandbox, max_turns=max_turns
    )
    return _tagged(result, "claude", model)


async def _run_codex(
    ctx: StepContext,
    prompt: str,
    schema: dict[str, Any],
    system: Path,
    model: str,
    *,
    write: bool = False,
    sandbox: SandboxSession | None = None,
    max_turns: int | None = None,
) -> ModelRun:
    # codex exec에는 턴 상한 인자가 없다(P1 그대로)
    result = await run_codex(ctx, prompt, schema, system, model, write=write, sandbox=sandbox)
    return _tagged(result, "codex", model)


CLAUDE = RunnerSpec(
    id="claude",
    title="Claude",
    command=lambda settings: settings.claude_command,
    min_version=MIN_CLAUDE_VERSION,
    readonly=True,
    readonly_in_box=True,
    sandbox_write=True,
    usage_tokens=True,
    usage_cost=True,
    hosts=CLAUDE_HOSTS,
    probe_env=CLAUDE_PASS_ENV,
    login_args=("auth", "status", "--json"),
    fix_login="claude",
    fix_update="claude update",
    hint_missing="Claude Code(claude CLI)를 설치하고 터미널에서 로그인하세요",
    hint_logged_out="터미널에서 claude를 실행해 로그인하세요",
    hint_outdated=(
        f"Claude Code가 너무 오래됐습니다({version_text(MIN_CLAUDE_VERSION)} 이상 필요: 읽기 전용 실행 옵션 "
        "--restricted). 터미널에서 `claude update`를 실행하세요"
    ),
    # 별칭은 claude CLI가 그때의 최신 모델로 바꾼다(목록이 낡지 않는다)
    models=(
        ModelChoice("opus", "Opus(최신)"),
        ModelChoice("sonnet", "Sonnet(최신)"),
        ModelChoice("haiku", "Haiku(최신)"),
    ),
    run=_run_claude,
)

CODEX = RunnerSpec(
    id="codex",
    title="Codex",
    command=lambda settings: settings.codex_command,
    min_version=None,
    # 자체 read-only 샌드박스. 홈 폴더 전체를 읽을 수 있어 설계 노드 기본은 Claude(설계 P1 4장)
    readonly=True,
    readonly_in_box=False,
    sandbox_write=True,
    usage_tokens=True,
    usage_cost=False,
    hosts=CODEX_HOSTS,
    probe_env=("CODEX_HOME",),
    login_args=("login", "status"),
    fix_login="codex login",
    fix_update=None,
    hint_missing="Codex를 쓰려면 설치하고 터미널에서 `codex login`을 실행하세요",
    hint_logged_out="터미널에서 `codex login`을 실행하세요",
    hint_outdated=None,
    # 모델 이름은 계정·버전마다 달라 목록을 두지 않는다(직접 입력, 비우면 CLI 기본)
    models=(),
    run=_run_codex,
)

RUNNERS: dict[str, RunnerSpec] = {spec.id: spec for spec in (CLAUDE, CODEX)}
RUNNER_IDS: tuple[str, ...] = get_args(RunnerId)
RUNNER_TITLES: list[str] = [RUNNERS[runner_id].title for runner_id in RUNNER_IDS]


def get_runner(runner_id: str) -> RunnerSpec:
    """등록된 실행기. 없는 이름은 노드 설정 검사(Literal)가 먼저 막으므로 여기서는 KeyError."""
    return RUNNERS[runner_id]

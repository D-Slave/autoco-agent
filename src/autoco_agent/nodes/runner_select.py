"""`runner.select`: 실행기와 모델을 고르는 노드(설계 P3 3.1). ComfyUI의 Load Checkpoint처럼 고른 것을 `runner` 출력으로 낸다.

- 입력이 없어 실행 시작 때 바로 돈다. 모델을 부르지 않고, 실행기가 설치·로그인돼 있고 버전이 맞는지만 본다.
  안 되면 여기서 바로 실패해서 AI 작업 단계까지 가서 실패하지 않게 한다.
- 한 실행기 노드를 여러 AI 작업 노드에 이을 수 있다. 같은 실행기로 모델만 다르게 쓰려면 실행기 노드를 둘 둔다.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, Succeeded
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.environment import EnvironmentProbe
from autoco_agent.runtime.runners import (
    MODEL_PATTERN,
    RUNNER_IDS,
    RUNNER_TITLES,
    RUNNERS,
    RunnerId,
    get_runner,
)


def _model_choices() -> dict[str, Any]:
    """실행기별 알려진 모델(화면의 모델 선택 목록). 목록 밖 이름은 직접 입력한다."""
    return {
        runner_id: [{"id": m.id, "title": m.title} for m in RUNNERS[runner_id].models]
        for runner_id in RUNNER_IDS
    }


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="실행기")

    runner: RunnerId = Field(
        default="claude",
        title="실행기",
        description="AI 작업을 맡길 CLI(이 컴퓨터에 설치·로그인된 것)",
        json_schema_extra={"x-widget": "select", "x-enum-titles": [*RUNNER_TITLES]},
    )
    model: str = Field(
        default="",
        title="모델",
        description="비우면 CLI 기본 모델. 목록에 없는 이름은 직접 입력",
        pattern=MODEL_PATTERN,
        max_length=64,
        json_schema_extra={
            "x-widget": "runner-model",
            "x-runner-field": "runner",
            "x-models": _model_choices(),
        },
    )


def capabilities(params: dict[str, Any]) -> frozenset[str] | None:
    """저장 때 능력 검사(설계 P3 3.2). 실행기 칸이 틀리면 속성 검사가 따로 알리므로 None."""
    spec = RUNNERS.get(str(params.get("runner", "claude")))
    return spec.capabilities if spec is not None else None


async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    spec = get_runner(params.runner)
    state = await EnvironmentProbe(ctx.settings).check_runner(spec)
    if not state["installed"]:
        return Failed(StepErrorCode.MODEL_NOT_CONFIGURED, spec.hint_missing)
    if state["outdated"]:
        code = StepErrorCode.CLAUDE_TOO_OLD if spec.id == "claude" else StepErrorCode.MODEL_NOT_CONFIGURED
        return Failed(code, spec.hint_outdated)
    if state["loggedIn"] is False:
        return Failed(StepErrorCode.MODEL_AUTH_FAILED, spec.hint_logged_out)
    version = state["version"] or "버전 모름"
    model = params.model or "CLI 기본 모델"
    ctx.log("worker", f"{spec.title}({version})를 씁니다. 모델: {model}")
    return Succeeded({"runner": {"runner": params.runner, "model": params.model, "skills": []}})


DEFINITION = NodeDefinition(
    NodeSpec(
        type="runner.select",
        type_version=1,
        title="실행기",
        description="AI 작업(설계·구현·리뷰)을 맡길 실행기와 모델을 고른다. 이은 AI 작업 노드가 이것으로 돈다",
        category="runner",
        inputs=(),
        outputs=(Port("runner", PortType.RUNNER, "실행기"),),
        params_model=Params,
        permissions=frozenset(),
        timeout_seconds=60,
        retry_safe=True,
        source=True,
        runner_capabilities=capabilities,
    ),
    execute,
)

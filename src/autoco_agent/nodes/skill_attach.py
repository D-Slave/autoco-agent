"""`skill.attach`: 실행기 줄에 스킬 하나를 끼운다(설계 P4 2장). ComfyUI의 LoRA 로더처럼 `실행기`를 받아 `실행기`를 낸다.

- `실행기 → 스킬 → 스킬 → AI 작업`. 노드 하나에 스킬 하나. 같은 줄을 여러 AI 작업 노드에 이을 수 있다.
- 실행은 들어온 값의 `skills`에 이 스킬 id를 덧붙여 낼 뿐이다(모델을 부르지 않는다). 실제로 붙는 스킬 사본은
  실행을 만들 때 그래프에서 줄을 거슬러 올라가 정한다(`skill_apply`). 그 단계에 쓸 수 있는지는 저장 때 검사한다.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, Succeeded
from autoco_agent.nodes.ai_design import SkillId
from autoco_agent.nodes.common import RUNNER_INPUT_INVALID, runner_of_inputs
from autoco_agent.runtime.context import StepContext


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="스킬")

    skills: list[SkillId] = Field(
        title="스킬",
        description="이 줄에 이은 AI 작업 노드에 붙일 내 스킬 하나. 그 단계에 쓸 수 있는 스킬이어야 한다",
        min_length=1,
        max_length=1,
        json_schema_extra={"x-widget": "skill-picker", "x-skill-single": True},
    )


async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    choice = runner_of_inputs(inputs)
    if choice is None:
        return Failed(StepErrorCode.INVALID_INPUT, RUNNER_INPUT_INVALID)
    skills = [*choice.skills, *(s for s in params.skills if s not in choice.skills)]
    ctx.log("worker", f"줄에 스킬을 붙였습니다(이 줄의 스킬 {len(skills)}개)")
    return Succeeded({"runner": {"runner": choice.runner, "model": choice.model, "skills": skills}})


DEFINITION = NodeDefinition(
    NodeSpec(
        type="skill.attach",
        type_version=1,
        title="스킬",
        description="실행기 줄에 스킬 하나를 끼운다. 이 줄에 이은 AI 작업 노드가 그 스킬을 붙여 돈다",
        category="skill",
        inputs=(Port("runner", PortType.RUNNER, "실행기"),),
        outputs=(Port("runner", PortType.RUNNER, "실행기"),),
        params_model=Params,
        permissions=frozenset(),
        timeout_seconds=30,
        retry_safe=True,
        skill_relay=True,
    ),
    execute,
)

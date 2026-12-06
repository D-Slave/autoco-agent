"""`human.approval`: 실행을 멈추고 화면에서 승인·반려(메모)를 받는다.

- v2: 무엇을 승인하는지(`spec`·`change`·`pr` 중 연결된 것)를 입력으로 받는다. 승인은 `approved`, 반려는 `rejected`(지적,
  출처 `human`)에 낸다. `rejected`를 되돌림으로 연결하면 반려해도 실행은 앞 노드로 돌아가 이어 간다(설계 P1 3장).
  연결하지 않았으면 P0처럼 실행이 반려됨으로 끝난다.
- v1: 설계만 받고 `approval` 하나를 낸다(옛 흐름용, deprecated).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, WaitHuman
from autoco_agent.nodes.change import ChangeValue, make_feedback
from autoco_agent.nodes.common import SpecValue, parse_input

REJECT_SUMMARY = "사람이 반려했습니다"


class ParamsV1(BaseModel):
    model_config = ConfigDict(extra="forbid", title="사람 승인")

    instructions: str = Field(
        default="설계를 읽고 승인하거나 반려하세요",
        title="안내",
        description="승인하는 사람에게 보일 안내",
        max_length=2000,
        json_schema_extra={"x-widget": "textarea"},
    )


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="사람 승인")

    message: str = Field(
        default="내용을 확인하고 승인하거나 반려하세요. 반려 메모는 되돌림 지적이 됩니다",
        title="안내",
        description="승인하는 사람에게 보일 안내",
        max_length=2000,
        json_schema_extra={"x-widget": "textarea"},
    )


async def execute_v1(ctx: Any, params: ParamsV1, inputs: dict[str, Any]) -> NodeResult:
    if parse_input(SpecValue, inputs.get("spec")) is None:
        return Failed(StepErrorCode.INVALID_INPUT, "설계 입력이 올바르지 않습니다")
    return WaitHuman(params.instructions)


async def execute(ctx: Any, params: Params, inputs: dict[str, Any]) -> NodeResult:
    spec, change, pr = inputs.get("spec"), inputs.get("change"), inputs.get("pr")
    if spec is None and change is None and pr is None:
        return Failed(StepErrorCode.INVALID_INPUT, "승인할 입력(설계·변경·PR)이 없습니다")
    if (spec is not None and parse_input(SpecValue, spec) is None) or (
        change is not None and parse_input(ChangeValue, change) is None
    ):
        return Failed(StepErrorCode.INVALID_INPUT, "승인할 입력이 올바르지 않습니다")
    return WaitHuman(params.message)


def decide_v1(approved: bool, note: str) -> dict[str, Any]:
    return {"approval": {"approved": approved, "note": note}}


def decide(approved: bool, note: str) -> dict[str, Any]:
    if approved:
        return {"approved": {"approved": True, "note": note}}
    items = [{"text": note}] if note.strip() else []
    return {"rejected": make_feedback("human", note.strip() or REJECT_SUMMARY, items)}


DEFINITION = NodeDefinition(
    NodeSpec(
        type="human.approval",
        type_version=2,
        title="사람 승인",
        description="실행을 멈추고 설계·변경·PR을 보여 승인받는다. 반려를 되돌림으로 이으면 앞 노드가 다시 한다",
        category="human",
        inputs=(
            Port("spec", PortType.SPEC, "설계", required=False),
            Port("change", PortType.CHANGE, "변경", required=False),
            Port("pr", PortType.PR, "PR", required=False),
        ),
        outputs=(
            Port("approved", PortType.APPROVAL, "승인", branch=True),
            Port("rejected", PortType.FEEDBACK, "반려", branch=True),
        ),
        params_model=Params,
        permissions=frozenset(),
        timeout_seconds=60,
        retry_safe=True,
        human=True,
    ),
    execute,
    decide=decide,
)
DEFINITION_V1 = NodeDefinition(
    NodeSpec(
        type="human.approval",
        type_version=1,
        title="사람 승인",
        description="실행을 멈추고 화면에서 승인하거나 반려한다",
        category="human",
        inputs=(Port("spec", PortType.SPEC, "설계"),),
        outputs=(Port("approval", PortType.APPROVAL, "승인"),),
        params_model=ParamsV1,
        permissions=frozenset(),
        timeout_seconds=60,
        retry_safe=True,
        human=True,
        deprecated=True,
    ),
    execute_v1,
    decide=decide_v1,
)
DEFINITIONS = (DEFINITION, DEFINITION_V1)

"""`human.approval`: 실행을 멈추고 화면에서 승인·반려(메모)를 받는다. 반려면 실행은 반려됨으로 끝난다."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, WaitHuman
from autoco_agent.nodes.common import SpecValue, parse_input


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="사람 승인")

    instructions: str = Field(
        default="설계를 읽고 승인하거나 반려하세요",
        title="안내",
        description="승인하는 사람에게 보일 안내",
        max_length=2000,
        json_schema_extra={"x-widget": "textarea"},
    )


async def execute(ctx: Any, params: Params, inputs: dict[str, Any]) -> NodeResult:
    if parse_input(SpecValue, inputs.get("spec")) is None:
        return Failed(StepErrorCode.INVALID_INPUT, "설계 입력이 올바르지 않습니다")
    return WaitHuman(params.instructions)


def decide(approved: bool, note: str) -> dict[str, Any]:
    return {"approval": {"approved": approved, "note": note}}


DEFINITION = NodeDefinition(
    NodeSpec(
        type="human.approval",
        type_version=1,
        title="사람 승인",
        description="실행을 멈추고 화면에서 승인하거나 반려한다",
        category="human",
        inputs=(Port("spec", PortType.SPEC, "설계"),),
        outputs=(Port("approval", PortType.APPROVAL, "승인"),),
        params_model=Params,
        permissions=frozenset(),
        timeout_seconds=60,
        retry_safe=True,
        human=True,
    ),
    execute,
    decide=decide,
)

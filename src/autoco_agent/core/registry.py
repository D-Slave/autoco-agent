"""노드 등록부(설계 5장). 노드 종류는 코드로만 등록한다.

노드마다 종류·버전·이름·포트·속성 모델(Pydantic → JSON 스키마)·권한·시간 제한·다시 해도 되는지를 선언한다.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.ports import Port


@dataclass(frozen=True)
class Succeeded:
    outputs: dict[str, Any]
    usage: dict[str, Any] | None = None


@dataclass(frozen=True)
class WaitHuman:
    message: str


@dataclass(frozen=True)
class Failed:
    code: StepErrorCode
    # 화면에 보일 덧붙임(이미 가린 글만). 없으면 코드의 고정 문구만
    detail: str | None = None


NodeResult = Succeeded | WaitHuman | Failed
ParamsModel = type[BaseModel]

# (문맥, 속성, 입력 포트 값) → 결과. 문맥 타입은 runtime이 정한다(core는 모른다)
Execute = Callable[[Any, Any, dict[str, Any]], Awaitable[NodeResult]]
# 사람 결정(승인 여부, 메모) → 출력 포트 값
Decide = Callable[[bool, str], dict[str, Any]]
# 실행기 노드의 속성 → 그 실행기가 할 수 있는 일(`readonly`·`sandbox_write`). 저장 때 능력 검사에 쓴다(설계 P3 3.2).
# 실행기를 알 수 없으면 None(속성 검사가 따로 알린다)
RunnerCapabilities = Callable[[dict[str, Any]], frozenset[str] | None]


@dataclass(frozen=True)
class NodeSpec:
    type: str
    type_version: int
    title: str
    description: str
    category: str
    inputs: tuple[Port, ...]
    outputs: tuple[Port, ...]
    params_model: ParamsModel
    permissions: frozenset[Permission]
    timeout_seconds: int
    retry_safe: bool
    trigger: bool = False
    human: bool = False
    # 트리거만: 실행 시작 때 받는 입력의 모델
    run_inputs_model: ParamsModel | None = None
    # 스킬을 붙이는 단계(design·implement·test). None이면 스킬 칸 없음
    skill_stage: str | None = None
    # 명령을 실행하는 노드(외부 스킬은 단계별 신뢰가 있어야 고를 수 있다, WRITE_REPO와 같게)
    executes_commands: bool = False
    # 옛 버전(지난 흐름·실행을 읽으려고 남김). 팔레트에는 보이지 않는다
    deprecated: bool = False
    # 샌드박스 안에서 도는 노드(샌드박스를 못 쓰면 시작하지 않는다)
    sandboxed: bool = False
    # 입력 없이 실행 시작 때 도는 노드(실행기). 트리거가 아니어도 시작 노드처럼 닿을 수 있는 것으로 본다
    source: bool = False
    # 실행기 노드만: 속성으로 정해지는 능력
    runner_capabilities: RunnerCapabilities | None = None
    # AI 작업 노드만: `runner` 입력의 실행기에 있어야 하는 능력
    runner_needs: str | None = None
    # 스킬 노드만: `runner` 입력을 받아 속성 `skills`의 스킬을 덧붙인 `runner`를 낸다(설계 P4 2장)
    skill_relay: bool = False
    # AI 작업 노드 새 버전: 스킬을 속성이 아니라 `runner` 줄(스킬 노드)에서 모은다
    skills_from_runner: bool = False
    # 모델 CLI를 부르는 노드(AI 작업 노드, 옛 버전 포함). 비용 한도는 이 노드를 시작하기 전에 본다(설계 P5 4.3)
    uses_model: bool = False

    def input(self, name: str) -> Port | None:
        return next((p for p in self.inputs if p.name == name), None)

    def output(self, name: str) -> Port | None:
        return next((p for p in self.outputs if p.name == name), None)


@dataclass(frozen=True)
class NodeDefinition:
    spec: NodeSpec
    execute: Execute
    decide: Decide | None = None


@dataclass
class NodeRegistry:
    _nodes: dict[tuple[str, int], NodeDefinition] = field(default_factory=dict)

    def register(self, definition: NodeDefinition) -> None:
        key = (definition.spec.type, definition.spec.type_version)
        if key in self._nodes:
            raise ValueError(f"duplicate node type {key}")
        if definition.spec.human and definition.decide is None:
            raise ValueError("human node needs decide")
        if definition.spec.source and (definition.spec.inputs or definition.spec.trigger):
            raise ValueError("source node takes no inputs and is not a trigger")
        spec = definition.spec
        if spec.skill_relay and not (
            spec.input("runner") is not None and spec.output("runner") is not None and len(spec.inputs) == 1
        ):
            raise ValueError("skill relay node takes only a runner input and gives a runner output")
        if spec.skills_from_runner and (spec.input("runner") is None or spec.skill_stage is None):
            raise ValueError("skills_from_runner needs a runner input and a skill stage")
        for port in definition.spec.inputs:
            if port.loop_target and (port.required or port.type.value != "feedback"):
                raise ValueError("loop target input must be an optional feedback port")
        self._nodes[key] = definition

    def get(self, node_type: str, type_version: int) -> NodeDefinition | None:
        return self._nodes.get((node_type, type_version))

    def has_type(self, node_type: str) -> bool:
        return any(t == node_type for t, _ in self._nodes)

    def all(self) -> Iterable[NodeDefinition]:
        return sorted(self._nodes.values(), key=lambda d: (d.spec.category, d.spec.type, d.spec.type_version))

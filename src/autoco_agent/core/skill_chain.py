"""실행기 줄의 스킬(설계 P4 2장): AI 작업 노드의 `runner` 입력에서 거슬러 올라가며 스킬 노드를 모은다.

`실행기 → 스킬 → 스킬 → AI 작업`이면 실행기 쪽 스킬이 먼저다. 실행 중 값이 아니라 그래프만 본다(저장 검사·사본 고정이 같이 쓴다).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from autoco_agent.core.graph import Graph, GraphNode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.registry import NodeDefinition, NodeSpec

RUNNER_PORT = "runner"


@dataclass(frozen=True)
class ChainSkill:
    skill_id: str
    # 이 스킬을 붙인 스킬 노드에서 AI 작업 노드 쪽으로 나가는 연결(문제가 있으면 이 줄을 빨갛게)
    edge_index: int
    node_id: str


@dataclass(frozen=True)
class RunnerChain:
    # 실행기 쪽부터 차례로(같은 스킬이 두 번 있어도 그대로, 붙일 때 한 번만)
    skills: tuple[ChainSkill, ...]
    # 줄 끝의 실행기 노드(없으면 None: 이어지지 않았거나 다른 노드)
    runner_node: GraphNode | None
    # AI 작업 노드의 `runner` 입력 연결(없으면 None)
    input_edge: int | None

    def skill_ids(self) -> list[str]:
        """붙일 스킬 id(순서대로, 중복은 처음 것만)."""
        seen: dict[str, None] = {}
        for skill in self.skills:
            seen.setdefault(skill.skill_id, None)
        return list(seen)


def runner_chain(
    graph: Graph, node_id: str, definition_of: Callable[[GraphNode], NodeDefinition | None]
) -> RunnerChain:
    nodes = {n.id: n for n in graph.nodes}
    into = {(e.target.node, e.target.port): i for i, e in enumerate(graph.edges) if e.loop is None}
    collected: list[ChainSkill] = []
    first_edge = into.get((node_id, RUNNER_PORT))
    edge_index = first_edge
    visited = {node_id}
    while edge_index is not None:
        source = nodes.get(graph.edges[edge_index].source.node)
        if source is None or source.id in visited:
            break
        visited.add(source.id)
        definition = definition_of(source)
        if definition is None:
            break
        if not definition.spec.skill_relay:
            runner = source if definition.spec.runner_capabilities is not None else None
            return RunnerChain(tuple(reversed(collected)), runner, first_edge)
        ids = source.params.get("skills")
        if isinstance(ids, list):
            collected.extend(ChainSkill(str(i), edge_index, source.id) for i in reversed(ids))
        edge_index = into.get((source.id, RUNNER_PORT))
    return RunnerChain(tuple(reversed(collected)), None, first_edge)


def needs_trust(spec: NodeSpec) -> bool:
    """쓰기·명령 실행 노드: 외부 스킬은 그 단계 신뢰가 있어야 붙는다."""
    return Permission.WRITE_REPO in spec.permissions or spec.executes_commands


@dataclass(frozen=True)
class SkillInfo:
    """저장 검사에 필요한 스킬 정보(내용 없음)."""

    enabled: bool
    source_kind: str
    stages: tuple[str, ...]
    trusted_stages: tuple[str, ...]


SkillLookup = Callable[[Sequence[str]], Mapping[str, SkillInfo]]

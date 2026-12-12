"""흐름 그래프 규칙 검사(설계 5장). 저장·실행 전에 부른다.

이유는 고정 코드·문구다. 사용자 값(속성 값, 알 수 없는 키, 노드 종류 이름)은 되풀이하지 않는다.
노드 id는 모양 검사(`NODE_ID_PATTERN`)를 통과한 값만 들어오므로 화면 표시용으로 함께 준다.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import StrEnum

from pydantic import ValidationError

from autoco_agent.core.graph import Graph, GraphEdge, GraphNode
from autoco_agent.core.ports import PortType
from autoco_agent.core.registry import NodeDefinition, NodeRegistry
from autoco_agent.core.skill_chain import SkillLookup, needs_trust, runner_chain
from autoco_agent.core.skills import MAX_SKILLS_PER_NODE, unavailable_reason

MAX_NODES = 50
MAX_LOOPS = 4
MAX_LOOP_ITERATIONS = 5


class IssueCode(StrEnum):
    TOO_MANY_NODES = "TOO_MANY_NODES"
    DUPLICATE_NODE_ID = "DUPLICATE_NODE_ID"
    UNKNOWN_NODE_TYPE = "UNKNOWN_NODE_TYPE"
    UNSUPPORTED_TYPE_VERSION = "UNSUPPORTED_TYPE_VERSION"
    TRIGGER_MISSING = "TRIGGER_MISSING"
    TOO_MANY_TRIGGERS = "TOO_MANY_TRIGGERS"
    UNKNOWN_EDGE_NODE = "UNKNOWN_EDGE_NODE"
    UNKNOWN_PORT = "UNKNOWN_PORT"
    PORT_TYPE_MISMATCH = "PORT_TYPE_MISMATCH"
    INPUT_ALREADY_CONNECTED = "INPUT_ALREADY_CONNECTED"
    MISSING_INPUT = "MISSING_INPUT"
    CYCLE = "CYCLE"
    UNREACHABLE_NODE = "UNREACHABLE_NODE"
    INVALID_PARAMS = "INVALID_PARAMS"
    LOOP_NOT_BACKWARD = "LOOP_NOT_BACKWARD"
    LOOP_PORT_INVALID = "LOOP_PORT_INVALID"
    LOOP_LIMIT_INVALID = "LOOP_LIMIT_INVALID"
    TOO_MANY_LOOPS = "TOO_MANY_LOOPS"
    LOOP_INPUT_NOT_LOOP = "LOOP_INPUT_NOT_LOOP"
    RUNNER_INCAPABLE = "RUNNER_INCAPABLE"
    SKILL_UNAVAILABLE = "SKILL_UNAVAILABLE"
    TOO_MANY_SKILLS = "TOO_MANY_SKILLS"


ISSUE_MESSAGES: dict[IssueCode, str] = {
    IssueCode.TOO_MANY_NODES: f"노드는 {MAX_NODES}개까지 둘 수 있습니다",
    IssueCode.DUPLICATE_NODE_ID: "같은 id를 가진 노드가 둘 이상입니다",
    IssueCode.UNKNOWN_NODE_TYPE: "등록되지 않은 노드 종류입니다",
    IssueCode.UNSUPPORTED_TYPE_VERSION: "지원하지 않는 노드 버전입니다",
    IssueCode.TRIGGER_MISSING: "시작(트리거) 노드가 하나 있어야 합니다",
    IssueCode.TOO_MANY_TRIGGERS: "시작(트리거) 노드는 하나만 둘 수 있습니다",
    IssueCode.UNKNOWN_EDGE_NODE: "연결이 없는 노드를 가리킵니다",
    IssueCode.UNKNOWN_PORT: "연결이 노드에 없는 포트를 가리킵니다",
    IssueCode.PORT_TYPE_MISMATCH: "포트 타입이 서로 다릅니다",
    IssueCode.INPUT_ALREADY_CONNECTED: "입력 포트 하나에는 연결 하나만 둘 수 있습니다",
    IssueCode.MISSING_INPUT: "필수 입력이 연결되지 않았습니다",
    IssueCode.CYCLE: "연결에 순환이 있습니다",
    IssueCode.UNREACHABLE_NODE: "시작 노드에서 닿을 수 없는 노드입니다",
    IssueCode.INVALID_PARAMS: "노드 속성이 올바르지 않습니다",
    IssueCode.LOOP_NOT_BACKWARD: "되돌림 연결은 뒤 노드에서 앞 노드로만 둘 수 있습니다",
    IssueCode.LOOP_PORT_INVALID: "되돌림 연결은 되돌림(feedback) 출력에서 되돌림 입력으로만 둘 수 있습니다",
    IssueCode.LOOP_LIMIT_INVALID: f"되돌림 횟수 상한은 1~{MAX_LOOP_ITERATIONS}입니다",
    IssueCode.TOO_MANY_LOOPS: f"되돌림 연결은 흐름 하나에 {MAX_LOOPS}개까지 둘 수 있습니다",
    IssueCode.LOOP_INPUT_NOT_LOOP: "되돌림 입력에는 되돌림 연결만 둘 수 있습니다",
    IssueCode.RUNNER_INCAPABLE: "이 실행기로는 할 수 없는 노드입니다(설계·리뷰는 읽기 전용, 구현은 샌드박스 안 쓰기가 필요)",
    IssueCode.SKILL_UNAVAILABLE: "이 단계에 쓸 수 없는 스킬입니다(없음·꺼짐·단계가 다름·외부 스킬의 단계 신뢰 없음)",
    IssueCode.TOO_MANY_SKILLS: f"AI 작업 노드 하나에 스킬은 {MAX_SKILLS_PER_NODE}개까지 붙일 수 있습니다",
}


@dataclass(frozen=True)
class ValidationIssue:
    code: IssueCode
    node_id: str | None = None
    edge_index: int | None = None
    port: str | None = None
    field: str | None = None
    # SKILL_UNAVAILABLE만: MISSING·DISABLED·STAGE·UNTRUSTED
    reason: str | None = None

    @property
    def message(self) -> str:
        return ISSUE_MESSAGES[self.code]


def validate_graph(
    graph: Graph, registry: NodeRegistry, skills: SkillLookup | None = None
) -> list[ValidationIssue]:
    """`skills`를 주면 실행기 줄의 스킬이 그 단계에 쓸 수 있는지도 본다(없으면 실행 시작 때 사본 고정이 막는다)."""
    if len(graph.nodes) > MAX_NODES:
        return [ValidationIssue(IssueCode.TOO_MANY_NODES)]
    issues = _check_ids(graph)
    if issues:
        return issues
    definitions, issues = _resolve_types(graph, registry)
    issues += _check_params(graph, definitions)
    issues += _check_triggers(graph, definitions)
    edge_issues = _check_edges(graph, definitions)
    issues += edge_issues
    if edge_issues:
        return issues
    issues += _check_required_inputs(graph, definitions)
    issues += _check_runner_capabilities(graph, definitions)
    issues += _check_chain_skills(graph, definitions, skills)
    cycle = _has_cycle(graph)
    if cycle:
        return [*issues, ValidationIssue(IssueCode.CYCLE)]
    issues += _check_reachable(graph, definitions)
    issues += _check_loops(graph)
    return issues


def _check_ids(graph: Graph) -> list[ValidationIssue]:
    seen: set[str] = set()
    issues: list[ValidationIssue] = []
    for node in graph.nodes:
        if node.id in seen:
            issues.append(ValidationIssue(IssueCode.DUPLICATE_NODE_ID, node_id=node.id))
        seen.add(node.id)
    return issues


def _resolve_types(
    graph: Graph, registry: NodeRegistry
) -> tuple[dict[str, NodeDefinition], list[ValidationIssue]]:
    definitions: dict[str, NodeDefinition] = {}
    issues: list[ValidationIssue] = []
    for node in graph.nodes:
        definition = registry.get(node.type, node.type_version)
        if definition is not None:
            definitions[node.id] = definition
            continue
        code = (
            IssueCode.UNSUPPORTED_TYPE_VERSION
            if registry.has_type(node.type)
            else IssueCode.UNKNOWN_NODE_TYPE
        )
        issues.append(ValidationIssue(code, node_id=node.id))
    return definitions, issues


def _check_params(graph: Graph, definitions: dict[str, NodeDefinition]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    for node in graph.nodes:
        definition = definitions.get(node.id)
        if definition is not None:
            issues += _params_issues(node, definition)
    return issues


def _params_issues(node: GraphNode, definition: NodeDefinition) -> list[ValidationIssue]:
    model = definition.spec.params_model
    try:
        model.model_validate(node.params)
    except ValidationError as exc:
        known = set(model.model_fields)
        fields = {_known_field(err["loc"], known) for err in exc.errors()}
        return [
            ValidationIssue(IssueCode.INVALID_PARAMS, node_id=node.id, field=f)
            for f in sorted(fields, key=str)
        ]
    return []


def _known_field(loc: tuple[int | str, ...], known: set[str]) -> str | None:
    # 스키마에 있는 칸 이름만 돌려준다(알 수 없는 키는 사용자 값이라 되풀이하지 않는다)
    if loc and isinstance(loc[0], str) and loc[0] in known:
        return loc[0]
    return None


def _check_triggers(graph: Graph, definitions: dict[str, NodeDefinition]) -> list[ValidationIssue]:
    triggers = [n.id for n in graph.nodes if (d := definitions.get(n.id)) is not None and d.spec.trigger]
    if not triggers:
        return [ValidationIssue(IssueCode.TRIGGER_MISSING)]
    return [ValidationIssue(IssueCode.TOO_MANY_TRIGGERS, node_id=t) for t in triggers[1:]]


def _check_edges(graph: Graph, definitions: dict[str, NodeDefinition]) -> list[ValidationIssue]:
    node_ids = {n.id for n in graph.nodes}
    issues: list[ValidationIssue] = []
    connected: set[tuple[str, str]] = set()
    for index, edge in enumerate(graph.edges):
        issue = _edge_issue(index, edge, node_ids, definitions)
        # 되돌림 입력 하나에는 되돌림 연결이 여럿 들어올 수 있다(리뷰·검사가 같은 구현으로)
        if issue is None and edge.loop is None and (edge.target.node, edge.target.port) in connected:
            issue = ValidationIssue(
                IssueCode.INPUT_ALREADY_CONNECTED, edge_index=index, node_id=edge.target.node
            )
        if issue is not None:
            issues.append(issue)
        connected.add((edge.target.node, edge.target.port))
    return issues


def _edge_issue(
    index: int, edge: GraphEdge, node_ids: set[str], definitions: dict[str, NodeDefinition]
) -> ValidationIssue | None:
    if edge.source.node not in node_ids or edge.target.node not in node_ids:
        return ValidationIssue(IssueCode.UNKNOWN_EDGE_NODE, edge_index=index)
    source_def = definitions.get(edge.source.node)
    target_def = definitions.get(edge.target.node)
    if source_def is None or target_def is None:
        # 노드 종류 오류로 이미 알렸다
        return None
    out_port = source_def.spec.output(edge.source.port)
    in_port = target_def.spec.input(edge.target.port)
    if out_port is None or in_port is None:
        return ValidationIssue(IssueCode.UNKNOWN_PORT, edge_index=index)
    if out_port.type != in_port.type:
        return ValidationIssue(IssueCode.PORT_TYPE_MISMATCH, edge_index=index, node_id=edge.target.node)
    if edge.loop is not None:
        if out_port.type != PortType.FEEDBACK or not in_port.loop_target:
            return ValidationIssue(IssueCode.LOOP_PORT_INVALID, edge_index=index)
        if not 1 <= edge.loop.max_iterations <= MAX_LOOP_ITERATIONS:
            return ValidationIssue(IssueCode.LOOP_LIMIT_INVALID, edge_index=index)
    elif in_port.loop_target:
        return ValidationIssue(IssueCode.LOOP_INPUT_NOT_LOOP, edge_index=index, node_id=edge.target.node)
    return None


def _check_required_inputs(graph: Graph, definitions: dict[str, NodeDefinition]) -> list[ValidationIssue]:
    connected = {(e.target.node, e.target.port) for e in graph.edges}
    issues: list[ValidationIssue] = []
    for node in graph.nodes:
        definition = definitions.get(node.id)
        if definition is None:
            continue
        for port in definition.spec.inputs:
            if port.required and (node.id, port.name) not in connected:
                issues.append(ValidationIssue(IssueCode.MISSING_INPUT, node_id=node.id, port=port.name))
    return issues


def _check_runner_capabilities(graph: Graph, definitions: dict[str, NodeDefinition]) -> list[ValidationIssue]:
    """AI 작업 노드의 `runner` 줄 끝(스킬 노드를 지나)의 실행기 노드가 그 일을 할 수 있는지."""
    issues: list[ValidationIssue] = []
    for node in graph.nodes:
        definition = definitions.get(node.id)
        needs = definition.spec.runner_needs if definition is not None else None
        if needs is None:
            continue
        chain = runner_chain(graph, node.id, lambda n: definitions.get(n.id))
        if chain.runner_node is None or chain.input_edge is None:
            continue
        capabilities = definitions[chain.runner_node.id].spec.runner_capabilities
        provided = capabilities(chain.runner_node.params) if capabilities is not None else None
        if provided is not None and needs not in provided:
            issues.append(
                ValidationIssue(IssueCode.RUNNER_INCAPABLE, edge_index=chain.input_edge, node_id=node.id)
            )
    return issues


def _check_chain_skills(
    graph: Graph, definitions: dict[str, NodeDefinition], lookup: SkillLookup | None
) -> list[ValidationIssue]:
    """실행기 줄로 받는 스킬: 개수 상한, 그리고 (조회할 수 있으면) 그 단계에 쓸 수 있는지(설계 P4 2.2)."""
    issues: list[ValidationIssue] = []
    for node in graph.nodes:
        definition = definitions.get(node.id)
        if definition is None or not definition.spec.skills_from_runner:
            continue
        chain = runner_chain(graph, node.id, lambda n: definitions.get(n.id))
        ids = chain.skill_ids()
        if len(ids) > MAX_SKILLS_PER_NODE:
            issues.append(
                ValidationIssue(IssueCode.TOO_MANY_SKILLS, edge_index=chain.input_edge, node_id=node.id)
            )
        if lookup is None or not ids:
            continue
        infos = lookup(ids)
        stage = definition.spec.skill_stage or ""
        marked: set[int] = set()
        for skill in chain.skills:
            info = infos.get(skill.skill_id)
            if info is not None and info.source_kind == "BUILTIN":
                continue  # 내장 스킬은 노드가 늘 붙인다
            reason = unavailable_reason(
                exists=info is not None,
                enabled=info is not None and info.enabled,
                source_kind=info.source_kind if info else "",
                stages=info.stages if info else (),
                trusted_stages=info.trusted_stages if info else (),
                stage=stage,
                needs_trust=needs_trust(definition.spec),
            )
            if reason is not None and skill.edge_index not in marked:
                marked.add(skill.edge_index)
                issues.append(
                    ValidationIssue(
                        IssueCode.SKILL_UNAVAILABLE,
                        edge_index=skill.edge_index,
                        node_id=node.id,
                        reason=reason,
                    )
                )
    return issues


def _has_cycle(graph: Graph) -> bool:
    indegree = {n.id: 0 for n in graph.nodes}
    children: dict[str, list[str]] = {n.id: [] for n in graph.nodes}
    for edge in graph.forward_edges():
        indegree[edge.target.node] += 1
        children[edge.source.node].append(edge.target.node)
    queue = deque(n for n, d in indegree.items() if d == 0)
    visited = 0
    while queue:
        current = queue.popleft()
        visited += 1
        for child in children[current]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    return visited != len(indegree)


def _check_reachable(graph: Graph, definitions: dict[str, NodeDefinition]) -> list[ValidationIssue]:
    starts = [n.id for n in graph.nodes if (d := definitions.get(n.id)) is not None and d.spec.trigger]
    if not starts:
        return []
    # 실행기 노드처럼 입력 없이 도는 노드도 시작점이다
    sources = [n.id for n in graph.nodes if (d := definitions.get(n.id)) is not None and d.spec.source]
    reached = {starts[0], *sources}
    queue = deque([starts[0], *sources])
    while queue:
        current = queue.popleft()
        for edge in graph.forward_edges():
            if edge.source.node == current and edge.target.node not in reached:
                reached.add(edge.target.node)
                queue.append(edge.target.node)
    return [
        ValidationIssue(IssueCode.UNREACHABLE_NODE, node_id=n.id) for n in graph.nodes if n.id not in reached
    ]


def _check_loops(graph: Graph) -> list[ValidationIssue]:
    loops = graph.loop_edges()
    if len(loops) > MAX_LOOPS:
        return [ValidationIssue(IssueCode.TOO_MANY_LOOPS)]
    return [
        ValidationIssue(IssueCode.LOOP_NOT_BACKWARD, edge_index=index)
        for index, edge in loops
        if edge.source.node == edge.target.node
        or edge.source.node not in graph.reachable_from(edge.target.node)
    ]


def topological_order(graph: Graph) -> list[str]:
    """순환 없는 그래프의 노드 순서(같은 깊이는 그래프에 적힌 순서)."""
    position = {n.id: i for i, n in enumerate(graph.nodes)}
    indegree = {n.id: 0 for n in graph.nodes}
    for edge in graph.forward_edges():
        indegree[edge.target.node] += 1
    ready = sorted((n for n, d in indegree.items() if d == 0), key=position.__getitem__)
    order: list[str] = []
    while ready:
        current = ready.pop(0)
        order.append(current)
        for edge in graph.forward_edges():
            if edge.source.node != current:
                continue
            indegree[edge.target.node] -= 1
            if indegree[edge.target.node] == 0:
                ready.append(edge.target.node)
        ready.sort(key=position.__getitem__)
    return order

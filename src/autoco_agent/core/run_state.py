"""실행·단계 상태 규칙(설계 6장). 순수 함수만 있다: 저장·실행은 runtime이 한다.

단계: PENDING → RUNNING → SUCCEEDED | FAILED | WAITING_HUMAN | CANCELLED.
설계에 더한 것: SKIPPED(실행이 끝나 돌지 않은 단계), REJECTED(사람이 반려한 승인 단계).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from enum import StrEnum

from autoco_agent.core.graph import Graph, GraphEdge


class StepStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_HUMAN = "WAITING_HUMAN"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"
    REJECTED = "REJECTED"


class RunStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_HUMAN = "WAITING_HUMAN"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


TERMINAL_STEP = frozenset(
    {StepStatus.SUCCEEDED, StepStatus.FAILED, StepStatus.CANCELLED, StepStatus.SKIPPED, StepStatus.REJECTED}
)
TERMINAL_RUN = frozenset({RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.REJECTED})

_TRANSITIONS: dict[StepStatus, frozenset[StepStatus]] = {
    StepStatus.PENDING: frozenset(
        {StepStatus.RUNNING, StepStatus.SKIPPED, StepStatus.CANCELLED, StepStatus.FAILED}
    ),
    StepStatus.RUNNING: frozenset(
        {
            StepStatus.SUCCEEDED,
            StepStatus.FAILED,
            StepStatus.WAITING_HUMAN,
            StepStatus.CANCELLED,
            StepStatus.PENDING,  # 재시작 때 다시 해도 되는 노드
        }
    ),
    StepStatus.WAITING_HUMAN: frozenset({StepStatus.SUCCEEDED, StepStatus.REJECTED, StepStatus.CANCELLED}),
}


class InvalidTransition(Exception):
    def __init__(self, current: StepStatus, target: StepStatus) -> None:
        super().__init__(f"{current} -> {target}")
        self.current = current
        self.target = target


def can_transition(current: StepStatus, target: StepStatus) -> bool:
    return target in _TRANSITIONS.get(current, frozenset())


def check_transition(current: StepStatus, target: StepStatus) -> StepStatus:
    if not can_transition(current, target):
        raise InvalidTransition(current, target)
    return target


# 노드 id → 채운 출력 포트(SUCCEEDED 단계만). None이면 모든 포트를 채운 것으로 본다(P0)
Filled = Mapping[str, frozenset[str]]
# (노드 id, 입력 포트) → 필수 입력인지
Required = Callable[[str, str], bool]


def _edge_state(edge: GraphEdge, statuses: Mapping[str, StepStatus], filled: Filled | None) -> str:
    """앞쪽 연결 하나의 상태: ready(값 있음) · missing(채워지지 않음, 영영 안 옴) · wait(아직)."""
    source = statuses.get(edge.source.node)
    if source == StepStatus.SKIPPED:
        return "missing"
    if source != StepStatus.SUCCEEDED:
        return "wait"
    if filled is None or edge.source.port in filled.get(edge.source.node, frozenset()):
        return "ready"
    return "missing"


def ready_steps(
    graph: Graph,
    statuses: Mapping[str, StepStatus],
    filled: Filled | None = None,
    required: Required | None = None,
) -> list[str]:
    """입력이 모두 준비된 PENDING 단계(그래프에 적힌 순서).

    필수 입력은 값이 있어야 하고, 선택 입력은 값이 없을 수도 있지만(채우지 않은 갈래·건너뛴 노드) 앞 노드는 끝나야 한다.
    """
    is_required = required or (lambda _node, _port: True)
    ready: list[str] = []
    for node in graph.nodes:
        if statuses.get(node.id) != StepStatus.PENDING:
            continue
        states = [(e, _edge_state(e, statuses, filled)) for e in graph.incoming(node.id)]
        if any(state == "wait" for _, state in states):
            continue
        if any(state == "missing" and is_required(node.id, e.target.port) for e, state in states):
            continue
        if states and all(state == "missing" for _, state in states):
            continue
        ready.append(node.id)
    return ready


def branch_skips(
    graph: Graph,
    statuses: Mapping[str, StepStatus],
    filled: Filled | None,
    required: Required | None = None,
) -> set[str]:
    """채우지 않은 갈래 때문에 영영 돌 수 없는 PENDING 단계(뒤로 번진다, 설계 P1 3.1).

    필수 입력 하나라도, 또는 들어오는 연결 전부가 값이 오지 않으면 건너뛴다.
    """
    is_required = required or (lambda _node, _port: True)
    current = dict(statuses)
    skipped: set[str] = set()
    changed = True
    while changed:
        changed = False
        for node in graph.nodes:
            if current.get(node.id) != StepStatus.PENDING:
                continue
            states = [(e, _edge_state(e, current, filled)) for e in graph.incoming(node.id)]
            if not states:
                continue
            dead = any(state == "missing" and is_required(node.id, e.target.port) for e, state in states)
            if dead or all(state == "missing" for _, state in states):
                current[node.id] = StepStatus.SKIPPED
                skipped.add(node.id)
                changed = True
    return skipped


def derive_run_status(statuses: Mapping[str, StepStatus]) -> RunStatus:
    """단계 상태로 정한 실행 상태. 끝난 실행(실패·반려·취소)은 남은 단계를 SKIPPED로 바꾸기 전에 판단한다."""
    values = set(statuses.values())
    if StepStatus.RUNNING in values:
        return RunStatus.RUNNING
    if StepStatus.FAILED in values:
        return RunStatus.FAILED
    if StepStatus.CANCELLED in values:
        return RunStatus.CANCELLED
    if StepStatus.REJECTED in values:
        return RunStatus.REJECTED
    if values and values <= {StepStatus.SUCCEEDED, StepStatus.SKIPPED}:
        return RunStatus.SUCCEEDED
    if StepStatus.WAITING_HUMAN in values:
        return RunStatus.WAITING_HUMAN
    return RunStatus.RUNNING


def is_stuck(graph: Graph, statuses: Mapping[str, StepStatus], filled: Filled | None = None) -> bool:
    """돌고 있거나 기다리는 단계도, 시작할 단계도 없는데 PENDING이 남았다(앞 단계가 끝났지만 성공이 아님)."""
    values = set(statuses.values())
    if StepStatus.RUNNING in values or StepStatus.WAITING_HUMAN in values:
        return False
    return StepStatus.PENDING in values and not ready_steps(graph, statuses, filled)


def recover_step(status: StepStatus, retry_safe: bool) -> tuple[StepStatus, bool]:
    """서버 재시작 때 단계 상태. (새 상태, 중단돼 실패했는지)."""
    if status != StepStatus.RUNNING:
        return status, False
    if retry_safe:
        return StepStatus.PENDING, False
    return StepStatus.FAILED, True


def skip_remaining(statuses: Mapping[str, StepStatus]) -> dict[str, StepStatus]:
    """실행이 끝날 때 아직 돌지 않은 단계를 SKIPPED로."""
    return {node: StepStatus.SKIPPED for node, s in statuses.items() if s == StepStatus.PENDING}


def cancel_targets(statuses: Mapping[str, StepStatus]) -> dict[str, StepStatus]:
    """취소 때 바꿀 단계: 도는 중·사람 대기는 CANCELLED, 대기 중(PENDING)은 SKIPPED."""
    changes: dict[str, StepStatus] = {}
    for node, status in statuses.items():
        if status in (StepStatus.RUNNING, StepStatus.WAITING_HUMAN):
            changes[node] = StepStatus.CANCELLED
        elif status == StepStatus.PENDING:
            changes[node] = StepStatus.SKIPPED
    return changes

"""실행·단계 상태 규칙(설계 6장). 순수 함수만 있다: 저장·실행은 runtime이 한다.

단계: PENDING → RUNNING → SUCCEEDED | FAILED | WAITING_HUMAN | CANCELLED.
설계에 더한 것: SKIPPED(실행이 끝나 돌지 않은 단계), REJECTED(사람이 반려한 승인 단계).
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from autoco_agent.core.graph import Graph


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


def ready_steps(graph: Graph, statuses: Mapping[str, StepStatus]) -> list[str]:
    """입력이 모두 준비된(앞 노드가 모두 SUCCEEDED) PENDING 단계. 그래프에 적힌 순서."""
    ready: list[str] = []
    for node in graph.nodes:
        if statuses.get(node.id) != StepStatus.PENDING:
            continue
        if all(statuses.get(p) == StepStatus.SUCCEEDED for p in graph.predecessors(node.id)):
            ready.append(node.id)
    return ready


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


def is_stuck(graph: Graph, statuses: Mapping[str, StepStatus]) -> bool:
    """돌고 있거나 기다리는 단계도, 시작할 단계도 없는데 PENDING이 남았다(앞 단계가 끝났지만 성공이 아님)."""
    values = set(statuses.values())
    if StepStatus.RUNNING in values or StepStatus.WAITING_HUMAN in values:
        return False
    return StepStatus.PENDING in values and not ready_steps(graph, statuses)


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

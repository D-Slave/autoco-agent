from __future__ import annotations

import pytest

from autoco_agent.core.graph import Graph
from autoco_agent.core.run_state import (
    InvalidTransition,
    RunStatus,
    StepStatus,
    cancel_targets,
    check_transition,
    derive_run_status,
    is_stuck,
    ready_steps,
    recover_step,
    skip_remaining,
)
from tests.fakes.nodes import chain, edge, node

S = StepStatus


def test_ready_steps_follow_predecessors() -> None:
    graph = Graph.model_validate(chain("t.work", "t.work"))
    assert ready_steps(graph, {"n0": S.PENDING, "n1": S.PENDING, "n2": S.PENDING}) == ["n0"]
    assert ready_steps(graph, {"n0": S.SUCCEEDED, "n1": S.PENDING, "n2": S.PENDING}) == ["n1"]
    assert ready_steps(graph, {"n0": S.SUCCEEDED, "n1": S.RUNNING, "n2": S.PENDING}) == []


def test_fan_in_waits_for_all_inputs() -> None:
    raw = chain("t.work")
    raw["nodes"] += [node("b", "t.work"), node("join", "t.repo")]
    raw["edges"] += [
        edge("n0", "out", "b", "in"),
        edge("n1", "out", "join", "in"),
        edge("b", "out", "join", "opt"),
    ]
    graph = Graph.model_validate(raw)
    statuses = {"n0": S.SUCCEEDED, "n1": S.SUCCEEDED, "b": S.RUNNING, "join": S.PENDING}
    assert "join" not in ready_steps(graph, statuses)
    statuses["b"] = S.SUCCEEDED
    assert ready_steps(graph, statuses) == ["join"]


def test_transitions() -> None:
    assert check_transition(S.PENDING, S.RUNNING) == S.RUNNING
    assert check_transition(S.RUNNING, S.WAITING_HUMAN) == S.WAITING_HUMAN
    assert check_transition(S.WAITING_HUMAN, S.REJECTED) == S.REJECTED
    with pytest.raises(InvalidTransition):
        check_transition(S.SUCCEEDED, S.RUNNING)
    with pytest.raises(InvalidTransition):
        check_transition(S.PENDING, S.SUCCEEDED)
    with pytest.raises(InvalidTransition):
        check_transition(S.WAITING_HUMAN, S.RUNNING)


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ({"a": S.SUCCEEDED, "b": S.SUCCEEDED}, RunStatus.SUCCEEDED),
        ({"a": S.SUCCEEDED, "b": S.RUNNING}, RunStatus.RUNNING),
        ({"a": S.SUCCEEDED, "b": S.WAITING_HUMAN, "c": S.PENDING}, RunStatus.WAITING_HUMAN),
        ({"a": S.FAILED, "b": S.PENDING}, RunStatus.FAILED),
        ({"a": S.SUCCEEDED, "b": S.REJECTED, "c": S.PENDING}, RunStatus.REJECTED),
        ({"a": S.CANCELLED, "b": S.SKIPPED}, RunStatus.CANCELLED),
        ({"a": S.FAILED, "b": S.RUNNING}, RunStatus.RUNNING),
        ({"a": S.PENDING}, RunStatus.RUNNING),
    ],
)
def test_derive_run_status(statuses: dict[str, StepStatus], expected: RunStatus) -> None:
    assert derive_run_status(statuses) == expected


def test_recover_step() -> None:
    assert recover_step(S.RUNNING, retry_safe=True) == (S.PENDING, False)
    assert recover_step(S.RUNNING, retry_safe=False) == (S.FAILED, True)
    assert recover_step(S.WAITING_HUMAN, retry_safe=False) == (S.WAITING_HUMAN, False)
    assert recover_step(S.SUCCEEDED, retry_safe=True) == (S.SUCCEEDED, False)


def test_skip_and_cancel_targets() -> None:
    statuses = {"a": S.SUCCEEDED, "b": S.RUNNING, "c": S.WAITING_HUMAN, "d": S.PENDING}
    assert skip_remaining(statuses) == {"d": S.SKIPPED}
    assert cancel_targets(statuses) == {"b": S.CANCELLED, "c": S.CANCELLED, "d": S.SKIPPED}


def test_is_stuck_when_predecessor_failed() -> None:
    graph = Graph.model_validate(chain("t.work"))
    assert is_stuck(graph, {"n0": S.FAILED, "n1": S.PENDING})
    assert not is_stuck(graph, {"n0": S.SUCCEEDED, "n1": S.PENDING})
    assert not is_stuck(graph, {"n0": S.WAITING_HUMAN, "n1": S.PENDING})

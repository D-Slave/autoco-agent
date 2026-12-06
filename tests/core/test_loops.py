"""갈래·되돌림(설계 P1 3장): 검증 규칙과 상태 규칙(순수 함수)."""

from __future__ import annotations

from typing import Any

from autoco_agent.core.graph import Graph
from autoco_agent.core.run_state import StepStatus as S
from autoco_agent.core.run_state import branch_skips, ready_steps
from autoco_agent.core.validation import IssueCode, topological_order, validate_graph
from tests.fakes.nodes import edge, fake_registry, loop_edge, node

REGISTRY = fake_registry()


def review_loop(max_iterations: int = 2) -> dict[str, Any]:
    """trigger → impl → gate ─pass→ sink, gate ─fix↺ impl."""
    return {
        "nodes": [
            node("t", "t.trigger"),
            node("impl", "t.impl"),
            node("gate", "t.gate"),
            node("sink", "t.sink"),
        ],
        "edges": [
            edge("t", "out", "impl", "in"),
            edge("impl", "out", "gate", "in"),
            edge("gate", "pass", "sink", "in"),
            loop_edge("gate", "fix", "impl", "feedback", max_iterations),
        ],
    }


def codes(raw: dict[str, Any]) -> list[IssueCode]:
    return [i.code for i in validate_graph(Graph.model_validate(raw), REGISTRY)]


def test_loop_graph_is_valid_and_ordered_by_forward_edges() -> None:
    graph = Graph.model_validate(review_loop())
    assert codes(review_loop()) == []
    assert topological_order(graph) == ["t", "impl", "gate", "sink"]
    assert graph.loop_body(graph.edges[3]) == {"impl", "gate"}
    assert "loop" not in graph.to_json()["edges"][0]
    assert graph.to_json()["edges"][3]["loop"] == {"maxIterations": 2}


def test_without_loop_flag_the_back_edge_is_a_cycle() -> None:
    raw = review_loop()
    raw["edges"][3].pop("loop")
    assert IssueCode.LOOP_INPUT_NOT_LOOP in codes(raw)


def test_loop_limits() -> None:
    assert codes(review_loop(0)) == [IssueCode.LOOP_LIMIT_INVALID]
    assert codes(review_loop(6)) == [IssueCode.LOOP_LIMIT_INVALID]
    assert codes(review_loop(5)) == []


def test_loop_must_go_from_feedback_output_to_loop_input() -> None:
    raw = review_loop()
    raw["edges"][3] = loop_edge("gate", "pass", "sink", "in")
    assert IssueCode.LOOP_PORT_INVALID in codes(raw)


def test_loop_must_point_backward() -> None:
    raw = review_loop()
    raw["nodes"].append(node("impl2", "t.impl"))
    raw["edges"].append(edge("t", "out", "impl2", "in"))
    raw["edges"][3] = loop_edge("gate", "fix", "impl2", "feedback")  # impl2는 gate 앞이 아니다
    assert codes(raw) == [IssueCode.LOOP_NOT_BACKWARD]


def test_two_loops_may_share_one_feedback_input_but_not_more_than_four() -> None:
    raw = review_loop()
    raw["nodes"].append(node("gate2", "t.gate"))
    raw["edges"][2] = edge("gate", "pass", "gate2", "in")
    raw["edges"] += [edge("gate2", "pass", "sink", "in"), loop_edge("gate2", "fix", "impl", "feedback")]
    assert codes(raw) == []
    raw["edges"] += [loop_edge("gate2", "fix", "impl", "feedback")] * 3
    assert codes(raw) == [IssueCode.TOO_MANY_LOOPS]


def test_unfilled_branch_skips_and_spreads() -> None:
    graph = Graph.model_validate(
        {
            "nodes": [
                node("t", "t.trigger"),
                node("g", "t.gate"),
                node("a", "t.sink"),
                node("b", "t.fbsink"),
            ],
            "edges": [edge("t", "out", "g", "in"), edge("g", "pass", "a", "in"), edge("g", "fix", "b", "in")],
        }
    )
    statuses = {"t": S.SUCCEEDED, "g": S.SUCCEEDED, "a": S.PENDING, "b": S.PENDING}
    filled = {"t": frozenset({"out"}), "g": frozenset({"pass"})}
    assert ready_steps(graph, statuses, filled) == ["a"]
    assert branch_skips(graph, statuses, filled) == {"b"}
    # 앞 단계가 아직이면 건너뛰지 않는다
    assert branch_skips(graph, {**statuses, "g": S.RUNNING}, filled) == set()


def test_optional_input_from_unfilled_branch_still_runs() -> None:
    graph = Graph.model_validate(
        {
            "nodes": [node("t", "t.trigger"), node("r", "t.repo"), node("w", "t.work")],
            "edges": [edge("t", "out", "r", "in"), edge("t", "out", "w", "in")],
        }
    )
    statuses = {"t": S.SUCCEEDED, "r": S.PENDING, "w": S.PENDING}
    assert ready_steps(graph, statuses, {"t": frozenset({"out"})}) == ["r", "w"]

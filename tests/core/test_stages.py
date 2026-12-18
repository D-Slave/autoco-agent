"""단계 블록(설계 docs/specs/2026-12-18-stage-blocks.md): 단계 설정 → 그래프, 그래프 → 단계 설정."""

from __future__ import annotations

import itertools

import pytest
from pydantic import ValidationError

from autoco_agent.core.graph import Graph
from autoco_agent.core.stages import Stages, compile_stages, infer_stages
from autoco_agent.core.validation import IssueCode, validate_graph
from autoco_agent.nodes import build_registry
from autoco_agent.seed import example_graph, example_graph_v2

REGISTRY = build_registry()
A, B, C = "a" * 32, "b" * 32, "c" * 32


def issues(graph: Graph) -> list[str]:
    # 스킬은 DB에 없으니 스킬 검사(SKILL_UNAVAILABLE)는 뺀다
    return [
        i.code.value
        for i in validate_graph(graph, REGISTRY, lambda ids: {})
        if i.code != IssueCode.SKILL_UNAVAILABLE
    ]


def combos() -> list[Stages]:
    found = []
    for impl, review, test, pr, ci, fb, merge, approval in itertools.product([False, True], repeat=8):
        try:
            found.append(
                Stages.model_validate(
                    {
                        "design": {"approval": approval, "skills": [A, B]},
                        "implement": {"enabled": impl, "review": review, "skills": [C]},
                        "test": {"enabled": test},
                        "pr": {"enabled": pr, "waitCi": ci, "prFeedback": fb},
                        "merge": {"enabled": merge},
                    }
                )
            )
        except ValidationError:
            continue
    return found


def test_every_allowed_combination_compiles_to_a_valid_graph_and_reads_back() -> None:
    all_combos = combos()
    assert len(all_combos) == 104  # 꺼진 블록 안의 스위치가 다른 것도 따로 센다
    for stages in all_combos:
        graph = compile_stages(stages)
        loops = sum(1 for e in graph.edges if e.loop is not None)
        # 되돌림은 흐름 하나에 4개까지(그 위는 저장 검사가 알려 준다)
        assert issues(graph) == (["TOO_MANY_LOOPS"] if loops > 4 else []), stages
        back = infer_stages(graph, REGISTRY)
        assert back is not None, stages
        assert compile_stages(back).to_json() == graph.to_json()


def test_combination_rules() -> None:
    with pytest.raises(ValidationError):
        Stages.model_validate({"implement": {"enabled": False}, "test": {"enabled": True}})
    with pytest.raises(ValidationError):
        Stages.model_validate(
            {"implement": {"enabled": False}, "test": {"enabled": False}, "pr": {"waitCi": True}}
        )
    with pytest.raises(ValidationError):
        Stages.model_validate({"pr": {"enabled": False}, "merge": {"enabled": True}})
    with pytest.raises(ValidationError):
        # 설계 문서 PR은 사람 승인을 입력으로 받는다
        Stages.model_validate(
            {"implement": {"enabled": False}, "test": {"enabled": False}, "design": {"approval": False}}
        )
    with pytest.raises(ValidationError):
        Stages.model_validate({"design": {"skills": [A, A]}})
    with pytest.raises(ValidationError):
        Stages.model_validate({"design": {"maxLoops": 6}})


def test_examples_read_as_stages() -> None:
    first = infer_stages(example_graph(), REGISTRY)
    assert first is not None
    assert (first.design.approval, first.design.maxLoops, first.implement.enabled, first.pr.enabled) == (
        True,
        0,
        False,
        True,
    )
    # 예제의 사람 승인은 옛 버전(v1): 만든 그래프에서는 반려 갈래가 있는 v2
    assert {(n.type, n.type_version) for n in compile_stages(first).nodes if n.type == "human.approval"} == {
        ("human.approval", 2)
    }

    second = infer_stages(example_graph_v2(), REGISTRY)
    assert second is not None
    assert second.implement.review and second.test.enabled and second.pr.enabled and not second.merge.enabled
    assert (second.design.maxLoops, second.implement.maxLoops, second.test.maxLoops) == (2, 2, 2)


def test_runner_node_is_shared_only_when_design_and_implement_use_the_same_runner() -> None:
    same = compile_stages(Stages())
    assert [n.id for n in same.nodes if n.type == "runner.select"] == ["runner"]
    apart = compile_stages(Stages.model_validate({"implement": {"runner": "codex"}}))
    assert [n.id for n in apart.nodes if n.type == "runner.select"] == ["design-runner", "impl-runner"]
    assert infer_stages(apart, REGISTRY) == Stages.model_validate({"implement": {"runner": "codex"}})


def test_label_trigger_and_settings_are_kept() -> None:
    stages = Stages.model_validate(
        {
            "trigger": {"kind": "label", "repo": "octo/hello", "label": "agent", "pollMinutes": 10},
            "design": {"language": "ko", "extraInstructions": "짧게", "model": "opus"},
            "implement": {"maxTurns": 40, "reviewBlockOn": "major"},
            "pr": {"draft": True, "waitCi": True, "ciTimeoutMinutes": 30},
            "merge": {"enabled": True, "method": "squash"},
        }
    )
    graph = compile_stages(stages)
    trigger = graph.node("trigger")
    assert trigger is not None and trigger.type == "trigger.issue_label"
    assert trigger.params == {"repo": "octo/hello", "label": "agent", "pollMinutes": 10}
    assert infer_stages(graph, REGISTRY) == stages


def test_graphs_that_are_not_stages() -> None:
    graph = compile_stages(Stages())
    # 노드를 하나 더하면(블록으로 나타낼 수 없다)
    extra = graph.model_copy(deep=True)
    extra.nodes.append(extra.nodes[-1].model_copy(update={"id": "extra"}))
    assert infer_stages(extra, REGISTRY) is None
    # 연결을 하나 빼면
    missing = graph.model_copy(deep=True)
    missing.edges = [
        e for e in missing.edges if not (e.source.node == "design" and e.target.node == "review")
    ]
    assert infer_stages(missing, REGISTRY) is None
    # 블록에 없는 속성(리뷰 추가 지시)을 쓰면
    custom = graph.model_copy(deep=True)
    review = custom.node("review")
    assert review is not None
    review.params = {**review.params, "extraInstructions": "보안만 봐"}
    assert infer_stages(custom, REGISTRY) is None
    assert infer_stages(Graph(), REGISTRY) is None

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from autoco_agent.core.graph import Graph
from autoco_agent.core.validation import IssueCode, topological_order, validate_graph
from tests.fakes.nodes import chain, edge, fake_registry, node

REGISTRY = fake_registry()


def codes(raw: dict[str, Any]) -> list[IssueCode]:
    return [i.code for i in validate_graph(Graph.model_validate(raw), REGISTRY)]


def test_valid_chain_has_no_issues() -> None:
    assert codes(chain("t.work", "t.work")) == []


def test_too_many_nodes() -> None:
    raw = chain(*["t.work"] * 50)
    assert codes(raw) == [IssueCode.TOO_MANY_NODES]


def test_duplicate_node_id() -> None:
    raw = chain("t.work")
    raw["nodes"].append(node("n1", "t.work"))
    assert codes(raw) == [IssueCode.DUPLICATE_NODE_ID]


def test_unknown_type_and_version() -> None:
    raw = chain("t.work", "t.work")
    raw["nodes"][1]["type"] = "t.nope"
    raw["nodes"][2]["typeVersion"] = 9
    assert codes(raw) == [IssueCode.UNKNOWN_NODE_TYPE, IssueCode.UNSUPPORTED_TYPE_VERSION]


def test_trigger_missing_and_too_many() -> None:
    assert IssueCode.TRIGGER_MISSING in codes({"nodes": [node("a", "t.repo")], "edges": []})
    raw = chain("t.work")
    raw["nodes"].append(node("t2", "t.trigger"))
    issues = validate_graph(Graph.model_validate(raw), REGISTRY)
    assert [(i.code, i.node_id) for i in issues if i.code == IssueCode.TOO_MANY_TRIGGERS] == [
        (IssueCode.TOO_MANY_TRIGGERS, "t2")
    ]


def test_edge_to_unknown_node_and_port() -> None:
    raw = chain("t.work")
    raw["edges"].append(edge("n0", "out", "ghost", "in"))
    assert IssueCode.UNKNOWN_EDGE_NODE in codes(raw)
    raw = chain("t.work")
    raw["edges"][0]["to"]["port"] = "nope"
    assert IssueCode.UNKNOWN_PORT in codes(raw)


def test_input_used_as_output_is_unknown_port() -> None:
    raw = chain("t.work", "t.work")
    raw["edges"][1]["from"]["port"] = "in"
    assert IssueCode.UNKNOWN_PORT in codes(raw)


def test_port_type_mismatch() -> None:
    raw = chain("t.repo", "t.work")  # repo 출력 → issue 입력
    issues = validate_graph(Graph.model_validate(raw), REGISTRY)
    mismatch = [i for i in issues if i.code == IssueCode.PORT_TYPE_MISMATCH]
    assert len(mismatch) == 1
    assert mismatch[0].edge_index == 1


def test_input_already_connected() -> None:
    raw = chain("t.work", "t.work")
    raw["edges"].append(edge("n0", "out", "n2", "in"))
    assert IssueCode.INPUT_ALREADY_CONNECTED in codes(raw)


def test_missing_required_input_but_optional_is_fine() -> None:
    raw = chain("t.repo")  # 선택 입력 opt는 비어도 된다
    assert codes(raw) == []
    raw = chain("t.work")
    raw["nodes"].append(node("lonely", "t.work"))
    issues = validate_graph(Graph.model_validate(raw), REGISTRY)
    missing = [(i.code, i.node_id, i.port) for i in issues if i.code == IssueCode.MISSING_INPUT]
    assert missing == [(IssueCode.MISSING_INPUT, "lonely", "in")]


def test_cycle() -> None:
    raw = chain("t.work", "t.work")
    raw["nodes"].append(node("x", "t.work"))
    raw["edges"] = [edge("n0", "out", "n1", "in"), edge("x", "out", "n2", "in"), edge("n2", "out", "x", "in")]
    assert IssueCode.CYCLE in codes(raw)


def test_unreachable_node() -> None:
    raw = chain("t.work")
    raw["nodes"].append(node("island", "t.repo"))
    raw["nodes"].append(node("feeder", "t.work"))
    raw["edges"].append(edge("feeder", "out", "island", "in"))
    issues = validate_graph(Graph.model_validate(raw), REGISTRY)
    unreachable = {i.node_id for i in issues if i.code == IssueCode.UNREACHABLE_NODE}
    assert unreachable == {"island", "feeder"}


def test_invalid_params_reports_only_known_fields() -> None:
    raw = chain("t.work")
    raw["nodes"][1]["params"] = {"mode": "explode-<script>", "secret-key-name": 1}
    issues = validate_graph(Graph.model_validate(raw), REGISTRY)
    params = [i for i in issues if i.code == IssueCode.INVALID_PARAMS]
    assert {i.field for i in params} == {"mode", None}
    rendered = " ".join(f"{i.message} {i.field}" for i in params)
    assert "<script>" not in rendered
    assert "secret-key-name" not in rendered


def test_messages_are_fixed_strings() -> None:
    for code in IssueCode:
        from autoco_agent.core.validation import ISSUE_MESSAGES

        assert ISSUE_MESSAGES[code]


@pytest.mark.parametrize("bad_id", ["", "a b", "x" * 65, "<img>"])
def test_node_id_shape_is_checked_before_rules(bad_id: str) -> None:
    raw = chain()
    raw["nodes"][0]["id"] = bad_id
    with pytest.raises(ValidationError):
        Graph.model_validate(raw)


def test_topological_order_keeps_listed_order() -> None:
    graph = Graph.model_validate(chain("t.work", "t.work"))
    assert topological_order(graph) == ["n0", "n1", "n2"]

"""처음 실행 때 예제 흐름 하나를 넣는다("이슈 → 설계 → 승인 → 설계 PR"). 한 번만(meta.seeded)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session

from autoco_agent.core.graph import Graph
from autoco_agent.db.flows import create_flow
from autoco_agent.db.models import MetaRow

SEEDED_KEY = "seeded_example_flow"
EXAMPLE_NAME = "이슈 → 설계 → 승인 → 설계 PR"


def _node(node_id: str, node_type: str, x: float, params: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": node_type,
        "typeVersion": 1,
        "params": params or {},
        "position": {"x": x, "y": 0},
    }


def _edge(src: str, src_port: str, dst: str, dst_port: str) -> dict[str, Any]:
    return {"from": {"node": src, "port": src_port}, "to": {"node": dst, "port": dst_port}}


def example_graph() -> Graph:
    return Graph.model_validate(
        {
            "nodes": [
                _node("trigger", "trigger.manual", 0),
                _node("clone", "github.clone", 260),
                _node("design", "ai.design", 520),
                _node("approve", "human.approval", 780),
                _node("pr", "github.pr", 1040),
            ],
            "edges": [
                _edge("trigger", "issue", "clone", "issue"),
                _edge("trigger", "issue", "design", "issue"),
                _edge("clone", "repo", "design", "repo"),
                _edge("design", "spec", "approve", "spec"),
                _edge("clone", "repo", "pr", "repo"),
                _edge("design", "spec", "pr", "spec"),
                _edge("approve", "approval", "pr", "approval"),
            ],
        }
    )


def seed_example(db: Engine) -> bool:
    with Session(db) as session:
        if session.get(MetaRow, SEEDED_KEY) is not None:
            return False
    create_flow(db, EXAMPLE_NAME, example_graph())
    with Session(db) as session:
        session.add(MetaRow(key=SEEDED_KEY, value="1"))
        session.commit()
    return True

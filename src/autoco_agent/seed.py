"""처음 실행 때 예제 흐름 하나를 넣는다("이슈 → 설계 → 승인 → 설계 PR"). 한 번만(meta.seeded).

내장 스킬 행은 시작 때마다 코드의 파일과 맞춘다(`sync_builtin_skills`)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session

from autoco_agent.core.graph import Graph
from autoco_agent.core.skills import (
    BUILTIN_DESIGN_ID,
    BUILTIN_DESIGN_NAME,
    SKILL_FILE,
    ParsedSkill,
    SkillFile,
    parse_skill,
)
from autoco_agent.db import skills as skills_repo
from autoco_agent.db.flows import create_flow
from autoco_agent.db.models import MetaRow
from autoco_agent.nodes.ai_design import SKILL as DESIGN_SKILL

SEEDED_KEY = "seeded_example_flow"
EXAMPLE_NAME = "이슈 → 설계 → 승인 → 설계 PR"


def _node(
    node_id: str, node_type: str, x: float, params: dict[str, Any] | None = None, version: int = 1
) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": node_type,
        "typeVersion": version,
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
                _node("design", "ai.design", 520, version=2),
                _node("approve", "human.approval", 780),
                _node("pr", "github.pr", 1040, version=2),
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


def builtin_skill() -> ParsedSkill:
    """코드에 든 내장 "기본 설계" 스킬(ai.design이 늘 붙이는 SKILL.md)."""
    text = DESIGN_SKILL.read_text(encoding="utf-8")
    parsed = parse_skill([SkillFile(SKILL_FILE, text)], BUILTIN_DESIGN_NAME)
    return replace(parsed, name=BUILTIN_DESIGN_NAME)


def sync_builtin_skills(db: Engine) -> None:
    """내장 스킬 행을 코드의 파일과 맞춘다(없으면 넣고, 해시가 다르면 갱신). 시작 때마다."""
    parsed = builtin_skill()
    row = skills_repo.get_skill(db, BUILTIN_DESIGN_ID)
    if row is None:
        skills_repo.create_skill(
            db,
            parsed,
            source_kind="BUILTIN",
            source={},
            source_key=None,
            license="MIT",
            stages=["design"],
            skill_id=BUILTIN_DESIGN_ID,
        )
    elif row.content_hash != parsed.content_hash or row.name != parsed.name:
        skills_repo.replace_content(db, BUILTIN_DESIGN_ID, parsed, {}, "MIT")

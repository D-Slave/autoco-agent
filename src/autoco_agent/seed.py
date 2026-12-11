"""예제 흐름을 한 번씩 넣는다(meta에 기록): "이슈 → 설계 → 승인 → 설계 PR"(P0)과 코드 PR 예제 v2(설계 P1 9장).

v2는 이미 쓰던 데이터 폴더에도 다음 시작 때 한 번 더해진다. 지운 예제는 다시 넣지 않는다.
P3부터 두 예제 모두 실행기 노드를 쓰는 새 모양이다(설계 P3 5장). 이미 넣은 예제는 바꾸지 않는다: 편집기의
"실행기 노드로 바꾸기"로 바꾼다.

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
SEEDED_V2_KEY = "seeded_example_flow_v2"
EXAMPLE_NAME = "이슈 → 설계 → 승인 → 설계 PR"
EXAMPLE_V2_NAME = "이슈 → 설계 → 승인 → 구현 → 리뷰 → 검사 → PR"


def _node(
    node_id: str,
    node_type: str,
    x: float,
    params: dict[str, Any] | None = None,
    version: int = 1,
    y: float = 0,
) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": node_type,
        "typeVersion": version,
        "params": params or {},
        "position": {"x": x, "y": y},
    }


# 실행기 노드(설계 P3 3.1): 레포 가져오기 아래. 기본은 Claude, 모델은 CLI 기본
RUNNER = _node("runner", "runner.select", 260, {"runner": "claude", "model": ""}, y=220)


def _edge(src: str, src_port: str, dst: str, dst_port: str, loop: int | None = None) -> dict[str, Any]:
    edge: dict[str, Any] = {"from": {"node": src, "port": src_port}, "to": {"node": dst, "port": dst_port}}
    if loop is not None:
        edge["loop"] = {"maxIterations": loop}
    return edge


def example_graph() -> Graph:
    return Graph.model_validate(
        {
            "nodes": [
                _node("trigger", "trigger.manual", 0),
                _node("clone", "github.clone", 260),
                RUNNER,
                _node("design", "ai.design", 520, version=4),
                _node("approve", "human.approval", 780),
                _node("pr", "github.pr", 1040, version=2),
            ],
            "edges": [
                _edge("trigger", "issue", "clone", "issue"),
                _edge("trigger", "issue", "design", "issue"),
                _edge("clone", "repo", "design", "repo"),
                _edge("runner", "runner", "design", "runner"),
                _edge("design", "spec", "approve", "spec"),
                _edge("clone", "repo", "pr", "repo"),
                _edge("design", "spec", "pr", "spec"),
                _edge("approve", "approval", "pr", "approval"),
            ],
        }
    )


def example_graph_v2() -> Graph:
    """수동 시작 → 레포 가져오기 → 설계 → 승인 ─(반려)↺ 설계, (승인) → 구현 → 리뷰 ─(지적)↺ 구현, (통과) → 검사 ─(실패)↺ 구현,
    (통과) → 코드 PR. 병합은 넣지 않는다(설계 P1 13장 1). 실행기 노드 하나를 설계·구현·리뷰가 같이 쓴다."""
    return Graph.model_validate(
        {
            "nodes": [
                _node("trigger", "trigger.manual", 0),
                _node("clone", "github.clone", 260),
                RUNNER,
                _node("design", "ai.design", 520, version=4),
                _node("approve", "human.approval", 780, version=2),
                _node("implement", "ai.implement", 1040, version=2),
                _node("review", "ai.review", 1300, version=2),
                _node("check", "check.run", 1560),
                _node("pr", "github.pr", 1820, version=3),
            ],
            "edges": [
                _edge("trigger", "issue", "clone", "issue"),
                _edge("trigger", "issue", "design", "issue"),
                _edge("clone", "repo", "design", "repo"),
                _edge("design", "spec", "approve", "spec"),
                _edge("approve", "rejected", "design", "feedback", loop=2),
                _edge("clone", "repo", "implement", "repo"),
                _edge("design", "spec", "implement", "spec"),
                _edge("approve", "approved", "implement", "approval"),
                _edge("implement", "change", "review", "change"),
                _edge("design", "spec", "review", "spec"),
                _edge("review", "changes", "implement", "feedback", loop=2),
                _edge("review", "approved", "check", "change"),
                _edge("check", "failed", "implement", "feedback", loop=2),
                _edge("check", "passed", "pr", "change"),
                _edge("runner", "runner", "design", "runner"),
                _edge("runner", "runner", "implement", "runner"),
                _edge("runner", "runner", "review", "runner"),
                _edge("design", "spec", "pr", "spec"),
                _edge("approve", "approved", "pr", "approval"),
            ],
        }
    )


def _seed_once(db: Engine, key: str, name: str, graph: Graph) -> bool:
    with Session(db) as session:
        if session.get(MetaRow, key) is not None:
            return False
    create_flow(db, name, graph)
    with Session(db) as session:
        session.add(MetaRow(key=key, value="1"))
        session.commit()
    return True


def seed_example(db: Engine) -> bool:
    """넣은 것이 있으면 True. P0 예제를 먼저 넣는다(목록은 최근 것이 위라 v2가 위에 온다)."""
    first = _seed_once(db, SEEDED_KEY, EXAMPLE_NAME, example_graph())
    second = _seed_once(db, SEEDED_V2_KEY, EXAMPLE_V2_NAME, example_graph_v2())
    return first or second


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

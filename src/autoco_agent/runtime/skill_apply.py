"""실행을 만들 때 노드의 스킬을 사본으로 고정한다(설계 5.2·7장).

- 노드 선언의 `skill_stage`가 있는 노드만 본다. 속성 `skills`(id 목록)를 순서대로 풀어 `run_skills`에 넣을 사본을 만든다.
- 없거나 꺼졌거나 그 단계에 쓸 수 없거나, 쓰기·명령 실행 노드인데 외부 스킬의 단계 신뢰가 없으면 SkillUnavailable.
- 내장 스킬은 노드가 늘 붙이므로 목록에 있어도 건너뛴다. 실행 한 번에 붙는 추가 스킬 합계는 256KB까지.
- 재시작·다시 시도는 이 사본만 쓴다(스킬을 고치거나 지워도 지난 실행은 그대로).
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from sqlalchemy import Engine

from autoco_agent.core.graph import Graph, GraphNode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.registry import NodeDefinition, NodeRegistry
from autoco_agent.core.skills import RUN_EXTRA_LIMIT, FrozenSkill, too_large, unavailable_reason
from autoco_agent.db import skills as repo


class SkillUnavailable(Exception):
    def __init__(self, node_id: str, index: int, reason: str) -> None:
        super().__init__(reason)
        self.node_id = node_id
        self.index = index
        self.reason = reason


def needs_trust(definition: NodeDefinition) -> bool:
    spec = definition.spec
    return Permission.WRITE_REPO in spec.permissions or spec.executes_commands


def _skill_ids(node: GraphNode, definition: NodeDefinition) -> list[str]:
    try:
        params: Any = definition.spec.params_model.model_validate(node.params)
    except ValidationError:
        return []  # 검증(validate_graph)이 먼저 막는다
    ids = getattr(params, "skills", [])
    return [str(i) for i in ids] if isinstance(ids, list) else []


def _freeze_node(
    db: Engine, node: GraphNode, definition: NodeDefinition, ids: list[str]
) -> list[FrozenSkill]:
    stage = definition.spec.skill_stage or ""
    rows = repo.get_skills(db, ids)
    frozen: list[FrozenSkill] = []
    for index, skill_id in enumerate(ids):
        row = rows.get(skill_id)
        if row is not None and row.source_kind == "BUILTIN":
            continue
        reason = unavailable_reason(
            exists=row is not None,
            enabled=bool(row and row.enabled),
            source_kind=row.source_kind if row else "",
            stages=repo.loads_list(row.stages_json) if row else [],
            trusted_stages=repo.loads_list(row.trusted_stages_json) if row else [],
            stage=stage,
            needs_trust=needs_trust(definition),
        )
        if reason is not None or row is None:
            raise SkillUnavailable(node.id, index, reason or "MISSING")
        frozen.append(repo.frozen_of(row, repo.files_of(db, skill_id)))
    return frozen


def freeze_skills(db: Engine, registry: NodeRegistry, graph: Graph) -> dict[str, list[FrozenSkill]]:
    """노드 id → 고정한 스킬 사본(순서대로). 쓸 수 없으면 SkillUnavailable, 합계가 넘으면 SKILL_TOO_LARGE."""
    result: dict[str, list[FrozenSkill]] = {}
    for node in graph.nodes:
        definition = registry.get(node.type, node.type_version)
        if definition is None or definition.spec.skill_stage is None:
            continue
        ids = _skill_ids(node, definition)
        frozen = _freeze_node(db, node, definition, ids) if ids else []
        if frozen:
            result[node.id] = frozen
    if sum(s.total_size for skills in result.values() for s in skills) > RUN_EXTRA_LIMIT:
        raise too_large("RUN_SIZE")
    return result

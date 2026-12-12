"""흐름 내보내기·가져오기(설계 P1 8장, 계약 2.3).

- 내보내기: `{format, formatVersion, name, appVersion, exportedAt, graph, skills}` JSON 파일. 그래프 안 스킬 칸은 id 대신
  빈 배열로 내보내고, `skills`에 노드별 이름·출처를 적는다(내장 스킬은 적지 않는다). 비밀값은 흐름에 원래 없다.
- 가져오기: 파일 내용(JSON 본문, 256KB까지)만 받는다(URL 받기 없음). 모양을 검사하고 **새 흐름**으로 만든다
  (이름 뒤 " (가져옴)", 꺼진 채, `imported`). 검증에 실패해도 초안으로 저장한다. 스킬은 내 스킬 중 출처가 같은 것
  (GitHub·마켓플레이스는 레포·경로, 그 밖은 종류·이름)으로 채우고, 못 찾은 것은 `unmatchedSkills`로 알린다.
"""

from __future__ import annotations

import json
import re
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from autoco_agent import __version__
from autoco_agent.api.deps import services_of
from autoco_agent.api.errors import ApiError, safe_fields
from autoco_agent.api.routes_flows import flow_json
from autoco_agent.api.serialize import iso
from autoco_agent.core.graph import Graph
from autoco_agent.core.registry import NodeRegistry
from autoco_agent.db import flows as flows_repo
from autoco_agent.db import skills as skills_repo
from autoco_agent.db.models import SkillRow, utcnow

router = APIRouter()

FORMAT = "autoco-flow"
FORMAT_VERSION = 1
IMPORT_LIMIT = 256 * 1024
NAME_LIMIT = 100
IMPORTED_SUFFIX = " (가져옴)"
SOURCE_KINDS = ("UPLOAD", "LOCAL_CLAUDE", "GITHUB", "MARKETPLACE")
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")

Short = Annotated[str, StringConstraints(max_length=400)]


class SkillRef(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    sourceKind: str = Field(default="UPLOAD", max_length=20)
    repo: Short | None = None
    path: Short | None = None


class FlowFile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    format: str
    formatVersion: int
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    graph: Graph
    skills: dict[Annotated[str, StringConstraints(max_length=64)], list[SkillRef]] = Field(
        default_factory=dict, max_length=200
    )


def _skill_nodes(graph: Graph, registry: NodeRegistry) -> list[Any]:
    nodes = []
    for node in graph.nodes:
        definition = registry.get(node.type, node.type_version)
        if definition is not None and (
            definition.spec.skill_stage is not None or definition.spec.skill_relay
        ):
            nodes.append(node)
    return nodes


def skill_ref(row: SkillRow) -> dict[str, Any]:
    source = skills_repo.source_of(row)
    ref: dict[str, Any] = {"name": row.name, "sourceKind": row.source_kind}
    if row.source_kind in ("GITHUB", "MARKETPLACE"):
        ref["repo"] = source.get("repo")
        ref["path"] = source.get("path")
    return ref


def export_document(
    name: str, graph: Graph, registry: NodeRegistry, rows: dict[str, SkillRow]
) -> dict[str, Any]:
    raw = graph.to_json()
    by_id = {n["id"]: n for n in raw["nodes"]}
    skills: dict[str, list[dict[str, Any]]] = {}
    for node in _skill_nodes(graph, registry):
        ids = node.params.get("skills")
        if not isinstance(ids, list):
            continue
        refs = [skill_ref(rows[i]) for i in ids if i in rows and rows[i].source_kind != "BUILTIN"]
        if refs:
            skills[node.id] = refs
        by_id[node.id]["params"] = {**by_id[node.id]["params"], "skills": []}
    return {
        "format": FORMAT,
        "formatVersion": FORMAT_VERSION,
        "name": name,
        "appVersion": __version__,
        "exportedAt": iso(utcnow()),
        "graph": raw,
        "skills": skills,
    }


def _matches(row: SkillRow, ref: SkillRef) -> bool:
    if row.source_kind != ref.sourceKind:
        return False
    if ref.sourceKind in ("GITHUB", "MARKETPLACE") and ref.repo and ref.path:
        source = skills_repo.source_of(row)
        return source.get("repo") == ref.repo and source.get("path") == ref.path
    return row.name == ref.name


def match_skills(file: FlowFile, mine: list[SkillRow]) -> tuple[dict[str, list[str]], list[dict[str, str]]]:
    """노드 id → 내 스킬 id 목록(순서대로), 못 찾은 것."""
    candidates = [r for r in mine if r.source_kind != "BUILTIN"]
    matched: dict[str, list[str]] = {}
    unmatched: list[dict[str, str]] = []
    for node_id, refs in file.skills.items():
        for ref in refs:
            row = next((r for r in candidates if _matches(r, ref)), None)
            if row is None:
                unmatched.append({"nodeId": node_id, "name": ref.name})
            elif row.id not in matched.setdefault(node_id, []):
                matched[node_id].append(row.id)
    return matched, unmatched


def imported_name(name: str) -> str:
    return name[: NAME_LIMIT - len(IMPORTED_SUFFIX)].rstrip() + IMPORTED_SUFFIX


def download_name(name: str) -> str:
    return (_UNSAFE.sub("-", name).strip("-.")[:60] or "flow") + ".autoco-flow.json"


@router.get("/api/flows/{flow_id}/export")
async def export_flow(flow_id: str, request: Request) -> JSONResponse:
    services = services_of(request)
    row = flows_repo.get_flow(services.db, flow_id)
    if row is None:
        raise ApiError(404, "FLOW_NOT_FOUND")
    graph = flows_repo.graph_of(row)
    ids = [
        str(i)
        for node in _skill_nodes(graph, services.registry)
        for i in (node.params.get("skills") or [])
        if isinstance(node.params.get("skills"), list)
    ]
    document = export_document(row.name, graph, services.registry, skills_repo.get_skills(services.db, ids))
    disposition = f"attachment; filename=\"{download_name(row.name)}\"; filename*=UTF-8''{quote(row.name)}.autoco-flow.json"
    return JSONResponse(document, headers={"Content-Disposition": disposition})


@router.post("/api/flows/import", status_code=201)
async def import_flow(request: Request) -> dict[str, Any]:
    services = services_of(request)
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > IMPORT_LIMIT:
        raise ApiError(413, "IMPORT_TOO_LARGE")
    body = await request.body()
    if len(body) > IMPORT_LIMIT:
        raise ApiError(413, "IMPORT_TOO_LARGE")
    try:
        raw = json.loads(body)
    except ValueError:
        raise ApiError(422, "IMPORT_INVALID", fields=[]) from None
    try:
        file = FlowFile.model_validate(raw)
    except ValidationError as exc:
        raise ApiError(422, "IMPORT_INVALID", fields=safe_fields(list(exc.errors()))) from None
    if file.format != FORMAT:
        raise ApiError(422, "IMPORT_INVALID", fields=["format"])
    if file.formatVersion != FORMAT_VERSION:
        raise ApiError(422, "IMPORT_INVALID", fields=["formatVersion"])
    matched, unmatched = match_skills(file, skills_repo.list_skills(services.db))
    graph = file.graph.model_copy(deep=True)
    for node in graph.nodes:
        # 파일에 적힌 스킬 id는 쓰지 않는다(남의 데이터의 id). 이름·출처로 맞춘 내 스킬만 넣는다
        if node.id in file.skills or "skills" in node.params:
            node.params = {**node.params, "skills": matched.get(node.id, [])}
    row = flows_repo.create_flow(services.db, imported_name(file.name), graph, imported=True)
    return {"flow": flow_json(row, services), "unmatchedSkills": unmatched}

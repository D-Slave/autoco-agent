"""흐름 CRUD·검증(계약 3장)·단계 블록(`docs/specs/2026-12-18-stage-blocks.md` 3장).

`stages`(단계 설정)를 주면 서버가 그 설정으로 그래프를 만들어 함께 저장한다. `graph`만 주면 단계 설정은 지운다.
읽을 때는 저장한 단계 설정, 없으면 그래프에서 짐작한 것(블록으로 나타낼 수 없으면 null)을 `stages`로 돌려준다."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from autoco_agent.api.deps import Services, services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.api.serialize import iso, validation_json
from autoco_agent.core.graph import Graph
from autoco_agent.core.registry import NodeRegistry
from autoco_agent.core.stages import Stages, compile_stages, infer_stages, infer_stages_with_roles
from autoco_agent.core.validation import ValidationIssue, validate_graph
from autoco_agent.db import flows as repo
from autoco_agent.db import triggers as triggers_repo
from autoco_agent.db.models import FlowRow
from autoco_agent.runtime.skill_apply import skill_lookup

router = APIRouter()
TRIGGER_TYPE = "trigger.issue_label"

FlowName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class FlowCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: FlowName
    graph: Graph = Field(default_factory=Graph)
    # 주면 `graph`는 무시하고 이 설정으로 그래프를 만든다
    stages: Stages | None = None

    def built_graph(self) -> Graph:
        return compile_stages(self.stages) if self.stages is not None else self.graph


class FlowUpdate(FlowCreate):
    version: int = Field(ge=1)


class ValidateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    graph: Graph


class CompileRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    stages: Stages


def trigger_of(graph: Graph, registry: NodeRegistry) -> str | None:
    for node in graph.nodes:
        definition = registry.get(node.type, node.type_version)
        if definition is not None and definition.spec.trigger:
            return node.type
    return None


def _state_json(row: FlowRow, graph: Graph, registry: NodeRegistry) -> dict[str, Any]:
    return {"active": row.active, "imported": row.imported, "trigger": trigger_of(graph, registry)}


def check_graph(graph: Graph, services: Services) -> list[ValidationIssue]:
    """저장 검사: 그래프 규칙과 실행기 줄 스킬(설계 P4 2.2)."""
    return validate_graph(graph, services.registry, skill_lookup(services.db))


def stages_json(row: FlowRow, graph: Graph, registry: NodeRegistry) -> dict[str, Any] | None:
    """저장한 단계 설정, 없으면 그래프에서 짐작한 것(단계 블록으로 나타낼 수 없으면 None)."""
    stages = repo.stages_of(row) or infer_stages(graph, registry)
    return stages.to_json() if stages is not None else None


def flow_json(row: FlowRow, services: Services) -> dict[str, Any]:
    registry = services.registry
    graph = repo.graph_of(row)
    return {
        "id": row.id,
        "name": row.name,
        "version": row.version,
        "graph": graph.to_json(),
        "stages": stages_json(row, graph, registry),
        "validation": validation_json(check_graph(graph, services)),
        **_state_json(row, graph, registry),
        "createdAt": iso(row.created_at),
        "updatedAt": iso(row.updated_at),
    }


def summary_json(row: FlowRow, services: Services) -> dict[str, Any]:
    registry = services.registry
    graph = repo.graph_of(row)
    return {
        "id": row.id,
        "name": row.name,
        "version": row.version,
        "nodeCount": len(graph.nodes),
        "valid": not check_graph(graph, services),
        **_state_json(row, graph, registry),
        "createdAt": iso(row.created_at),
        "updatedAt": iso(row.updated_at),
    }


def activatable(graph: Graph, services: Services) -> bool:
    """검증을 통과하고, 트리거가 레포를 정한 라벨 트리거일 때만 켤 수 있다."""
    if check_graph(graph, services) or trigger_of(graph, services.registry) != TRIGGER_TYPE:
        return False
    node = next(n for n in graph.nodes if n.type == TRIGGER_TYPE)
    return bool(node.params.get("repo"))


def _flow_or_404(request: Request, flow_id: str) -> FlowRow:
    row = repo.get_flow(services_of(request).db, flow_id)
    if row is None:
        raise ApiError(404, "FLOW_NOT_FOUND")
    return row


@router.get("/api/flows")
async def list_flows(request: Request) -> dict[str, Any]:
    services = services_of(request)
    return {"flows": [summary_json(r, services) for r in repo.list_flows(services.db)]}


@router.post("/api/flows", status_code=201)
async def create_flow(body: FlowCreate, request: Request) -> dict[str, Any]:
    services = services_of(request)
    row = repo.create_flow(services.db, body.name, body.built_graph(), stages=body.stages)
    return flow_json(row, services)


@router.post("/api/flows/validate")
async def validate_flow(body: ValidateRequest, request: Request) -> dict[str, Any]:
    return validation_json(check_graph(body.graph, services_of(request)))


@router.post("/api/flows/compile")
async def compile_flow(body: CompileRequest, request: Request) -> dict[str, Any]:
    """단계 설정으로 만든 그래프와 그 검증(저장하지 않는다). 블록 화면이 설정을 바꿀 때마다 부른다."""
    graph = compile_stages(body.stages)
    return {"graph": graph.to_json(), "validation": validation_json(check_graph(graph, services_of(request)))}


@router.post("/api/flows/infer")
async def infer_flow(body: ValidateRequest, request: Request) -> dict[str, Any]:
    """그래프(실행 그래프 등)를 단계 블록으로 나타낼 수 있으면 단계 설정과 노드 역할(원래 id → 단계 설정의 노드 id).
    없으면 `stages`가 null. 이슈 화면·실행 상세가 단계 상태를 블록에 모을 때 쓴다."""
    found = infer_stages_with_roles(body.graph, services_of(request).registry)
    if found is None:
        return {"stages": None, "roles": {}}
    stages, roles = found
    return {"stages": stages.to_json(), "roles": roles}


@router.get("/api/flows/{flow_id}")
async def get_flow(flow_id: str, request: Request) -> dict[str, Any]:
    return flow_json(_flow_or_404(request, flow_id), services_of(request))


@router.put("/api/flows/{flow_id}")
async def update_flow(flow_id: str, body: FlowUpdate, request: Request) -> dict[str, Any]:
    services = services_of(request)
    graph = body.built_graph()
    try:
        row = repo.update_flow(services.db, flow_id, body.name, graph, body.version, stages=body.stages)
    except repo.VersionConflict as conflict:
        raise ApiError(409, "VERSION_CONFLICT", currentVersion=conflict.current) from None
    if row is None:
        raise ApiError(404, "FLOW_NOT_FOUND")
    if row.active and not activatable(graph, services):
        # 켜진 흐름을 고쳐 켤 수 없는 모양이 되면 끈다(계약 2.3)
        row = triggers_repo.set_active(services.db, flow_id, False) or row
    return flow_json(row, services)


@router.post("/api/flows/{flow_id}/activate")
async def activate_flow(flow_id: str, request: Request) -> dict[str, Any]:
    services = services_of(request)
    row = _flow_or_404(request, flow_id)
    if not activatable(repo.graph_of(row), services):
        raise ApiError(422, "FLOW_NOT_ACTIVATABLE")
    updated = triggers_repo.set_active(services.db, flow_id, True)
    if updated is None:
        raise ApiError(404, "FLOW_NOT_FOUND")
    return flow_json(updated, services)


@router.post("/api/flows/{flow_id}/deactivate")
async def deactivate_flow(flow_id: str, request: Request) -> dict[str, Any]:
    services = services_of(request)
    updated = triggers_repo.set_active(services.db, flow_id, False)
    if updated is None:
        raise ApiError(404, "FLOW_NOT_FOUND")
    return flow_json(updated, services)


@router.delete("/api/flows/{flow_id}", status_code=204)
async def delete_flow(flow_id: str, request: Request) -> Response:
    services = services_of(request)
    row = repo.get_flow(services.db, flow_id)
    if row is None:
        raise ApiError(404, "FLOW_NOT_FOUND")
    if row.active:
        raise ApiError(409, "FLOW_ACTIVE")
    repo.delete_flow(services.db, flow_id)
    return Response(status_code=204)

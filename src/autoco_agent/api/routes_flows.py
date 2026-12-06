"""흐름 CRUD·검증(계약 3장)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from autoco_agent.api.deps import services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.api.serialize import iso, validation_json
from autoco_agent.core.graph import Graph
from autoco_agent.core.registry import NodeRegistry
from autoco_agent.core.validation import validate_graph
from autoco_agent.db import flows as repo
from autoco_agent.db.models import FlowRow

router = APIRouter()

FlowName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class FlowCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: FlowName
    graph: Graph = Field(default_factory=Graph)


class FlowUpdate(FlowCreate):
    version: int = Field(ge=1)


class ValidateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    graph: Graph


def flow_json(row: FlowRow, registry: NodeRegistry) -> dict[str, Any]:
    graph = repo.graph_of(row)
    return {
        "id": row.id,
        "name": row.name,
        "version": row.version,
        "graph": graph.to_json(),
        "validation": validation_json(validate_graph(graph, registry)),
        "createdAt": iso(row.created_at),
        "updatedAt": iso(row.updated_at),
    }


def summary_json(row: FlowRow, registry: NodeRegistry) -> dict[str, Any]:
    graph = repo.graph_of(row)
    return {
        "id": row.id,
        "name": row.name,
        "version": row.version,
        "nodeCount": len(graph.nodes),
        "valid": not validate_graph(graph, registry),
        "createdAt": iso(row.created_at),
        "updatedAt": iso(row.updated_at),
    }


def _flow_or_404(request: Request, flow_id: str) -> FlowRow:
    row = repo.get_flow(services_of(request).db, flow_id)
    if row is None:
        raise ApiError(404, "FLOW_NOT_FOUND")
    return row


@router.get("/api/flows")
async def list_flows(request: Request) -> dict[str, Any]:
    services = services_of(request)
    return {"flows": [summary_json(r, services.registry) for r in repo.list_flows(services.db)]}


@router.post("/api/flows", status_code=201)
async def create_flow(body: FlowCreate, request: Request) -> dict[str, Any]:
    services = services_of(request)
    row = repo.create_flow(services.db, body.name, body.graph)
    return flow_json(row, services.registry)


@router.post("/api/flows/validate")
async def validate_flow(body: ValidateRequest, request: Request) -> dict[str, Any]:
    return validation_json(validate_graph(body.graph, services_of(request).registry))


@router.get("/api/flows/{flow_id}")
async def get_flow(flow_id: str, request: Request) -> dict[str, Any]:
    return flow_json(_flow_or_404(request, flow_id), services_of(request).registry)


@router.put("/api/flows/{flow_id}")
async def update_flow(flow_id: str, body: FlowUpdate, request: Request) -> dict[str, Any]:
    services = services_of(request)
    try:
        row = repo.update_flow(services.db, flow_id, body.name, body.graph, body.version)
    except repo.VersionConflict as conflict:
        raise ApiError(409, "VERSION_CONFLICT", currentVersion=conflict.current) from None
    if row is None:
        raise ApiError(404, "FLOW_NOT_FOUND")
    return flow_json(row, services.registry)


@router.delete("/api/flows/{flow_id}", status_code=204)
async def delete_flow(flow_id: str, request: Request) -> Response:
    if not repo.delete_flow(services_of(request).db, flow_id):
        raise ApiError(404, "FLOW_NOT_FOUND")
    return Response(status_code=204)

"""`GET /api/node-types`(계약 2장)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from autoco_agent.api.deps import services_of
from autoco_agent.core.ports import PORT_TYPE_TITLES, Port
from autoco_agent.core.registry import NodeDefinition
from autoco_agent.core.schema import form_schema

router = APIRouter()


def _port(port: Port) -> dict[str, Any]:
    return {
        "name": port.name,
        "type": port.type.value,
        "title": port.title,
        "required": port.required,
        "branch": port.branch,
        "loopTarget": port.loop_target,
    }


def node_type_json(definition: NodeDefinition) -> dict[str, Any]:
    spec = definition.spec
    return {
        "type": spec.type,
        "typeVersion": spec.type_version,
        "title": spec.title,
        "description": spec.description,
        "category": spec.category,
        "inputs": [_port(p) for p in spec.inputs],
        "outputs": [_port(p) for p in spec.outputs],
        "permissions": sorted(p.value for p in spec.permissions),
        "timeoutSeconds": spec.timeout_seconds,
        "retrySafe": spec.retry_safe,
        "trigger": spec.trigger,
        "human": spec.human,
        "paramsSchema": form_schema(spec.params_model),
        "runInputsSchema": form_schema(spec.run_inputs_model) if spec.run_inputs_model else None,
        "skillStage": spec.skill_stage,
        "deprecated": spec.deprecated,
        "executesCommands": spec.executes_commands,
        "sandboxed": spec.sandboxed,
        # 설계 P3 3장: 입력 없이 시작 때 도는 노드(실행기), AI 작업 노드가 실행기에 바라는 능력
        "source": spec.source,
        "runnerNeeds": spec.runner_needs,
        "skillRelay": spec.skill_relay,
        "skillsFromRunner": spec.skills_from_runner,
    }


@router.get("/api/node-types")
async def node_types(request: Request) -> dict[str, Any]:
    registry = services_of(request).registry
    return {
        "portTypes": [{"type": t.value, "title": title} for t, title in PORT_TYPE_TITLES.items()],
        "nodeTypes": [node_type_json(d) for d in registry.all()],
    }

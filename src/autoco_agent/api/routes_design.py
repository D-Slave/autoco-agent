"""설계 페이지 API: 기본값(`GET/PUT /api/design/settings`), 새 설계(`POST /api/design/runs`), 설계 기록(`GET /api/design/runs`).

새 설계는 고른 흐름의 사본에서 `ai.design` 속성(실행기·모델·스킬·문서 언어·추가 지시)만 바꾸고, `github.pr`의 문서 경로를
기본값으로 넣어 실행을 만든다(흐름 원본은 바뀌지 않는다). `ai.design`은 이 사본에서 속성에 실행기·모델이 있는 v3로 맞춘다
(v4는 실행기를 실행기 노드에서 받지만, 설계 페이지는 실행기·모델을 직접 고른다. v4였으면 그 `runner` 입력 연결을 뗀다).
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from autoco_agent.api.deps import Services, services_of
from autoco_agent.api.errors import ApiError, safe_fields
from autoco_agent.api.routes_runs import create_run_from
from autoco_agent.api.skill_views import web_base
from autoco_agent.core.graph import Graph, GraphNode
from autoco_agent.core.skills import ID_PATTERN, MAX_SKILLS_PER_NODE
from autoco_agent.db import flows as flows_repo
from autoco_agent.db import runs as runs_repo
from autoco_agent.db import skills as skills_repo
from autoco_agent.db.models import RunRow, RunSkillRow, StepRow
from autoco_agent.nodes import ai_design, github_pr
from autoco_agent.runtime.runners import MODEL_PATTERN, RunnerId
from autoco_agent.runtime.views import run_summary_json

router = APIRouter()

DEFAULTS_KEY = "design.defaults"
TRIGGER_TYPE = "trigger.manual"
DESIGN_TYPE = "ai.design"
PR_TYPE = "github.pr"
SkillIds = Annotated[list[Annotated[str, Field(pattern=ID_PATTERN)]], Field(max_length=MAX_SKILLS_PER_NODE)]


def _unique(value: list[str]) -> list[str]:
    if len(set(value)) != len(value):
        raise ValueError("duplicate skill")
    return value


class DesignDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flowId: str | None = Field(default=None, pattern=ID_PATTERN)
    runner: RunnerId = "claude"
    model: str = Field(default="", pattern=MODEL_PATTERN, max_length=64)
    skills: SkillIds = Field(default_factory=list)
    language: Literal["auto", "ko", "en"] = "auto"
    docPath: str = Field(default=github_pr.DEFAULT_DOC_PATH, max_length=github_pr.DOC_PATH_LIMIT)

    _check_skills = field_validator("skills")(_unique)

    @field_validator("docPath")
    @classmethod
    def _doc_path(cls, value: str) -> str:
        return github_pr.check_doc_path(value)


class DefaultsPut(DesignDefaults):
    model_config = ConfigDict(extra="ignore")

    version: int = Field(ge=0)


class DesignOverrides(BaseModel):
    """이번 실행의 `ai.design` 속성. 빠진 칸은 기본값."""

    model_config = ConfigDict(extra="forbid")

    runner: RunnerId | None = None
    model: str | None = Field(default=None, max_length=64)
    skills: list[str] | None = Field(default=None, max_length=MAX_SKILLS_PER_NODE)
    language: Literal["auto", "ko", "en"] | None = None
    extraInstructions: str | None = Field(default=None, max_length=4000)


class DesignRunCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    flowId: str | None = Field(default=None, pattern=ID_PATTERN)
    repo: str = Field(default="", max_length=140)
    issue: int
    design: DesignOverrides = Field(default_factory=DesignOverrides)


def load_defaults(services: Services) -> tuple[DesignDefaults, int]:
    value, version = skills_repo.get_setting(services.db, DEFAULTS_KEY)
    try:
        return DesignDefaults.model_validate(value or {}), version
    except ValidationError:
        return DesignDefaults(), version


def _defaults_json(defaults: DesignDefaults, version: int) -> dict[str, Any]:
    return {**defaults.model_dump(mode="json"), "version": version}


@router.get("/api/design/settings")
async def get_settings(request: Request) -> dict[str, Any]:
    defaults, version = load_defaults(services_of(request))
    return _defaults_json(defaults, version)


@router.put("/api/design/settings")
async def put_settings(body: DefaultsPut, request: Request) -> dict[str, Any]:
    services = services_of(request)
    if body.flowId is not None and flows_repo.get_flow(services.db, body.flowId) is None:
        raise ApiError(422, "INVALID_REQUEST", fields=["flowId"])
    defaults = DesignDefaults.model_validate(body.model_dump(exclude={"version"}))
    try:
        version = skills_repo.put_setting(
            services.db, DEFAULTS_KEY, defaults.model_dump(mode="json"), body.version
        )
    except skills_repo.VersionConflict as conflict:
        raise ApiError(409, "VERSION_CONFLICT", currentVersion=conflict.current) from None
    return _defaults_json(defaults, version)


# 새 설계 -------------------------------------------------------------------------------------------
def _single(graph: Graph, node_type: str) -> GraphNode | None:
    found = [n for n in graph.nodes if n.type == node_type]
    return found[0] if len(found) == 1 else None


def _design_params(
    overrides: DesignOverrides, defaults: DesignDefaults, current: dict[str, Any]
) -> dict[str, Any]:
    raw = {
        "runner": overrides.runner or defaults.runner,
        "model": defaults.model if overrides.model is None else overrides.model,
        "skills": defaults.skills if overrides.skills is None else overrides.skills,
        "language": overrides.language or defaults.language,
        "extraInstructions": (
            str(current.get("extraInstructions", ""))
            if overrides.extraInstructions is None
            else overrides.extraInstructions
        ),
    }
    try:
        params = ai_design.Params.model_validate(raw)
    except ValidationError as exc:
        fields = [f"design.{f}" for f in safe_fields(list(exc.errors()))]
        raise ApiError(422, "INVALID_REQUEST", fields=fields) from None
    dumped: dict[str, Any] = params.model_dump(mode="json")
    return dumped


def design_graph(graph: Graph, body: DesignRunCreate, defaults: DesignDefaults) -> Graph:
    """실행 사본: ai.design 속성을 바꾸고(v3로), github.pr 문서 경로를 기본값으로(v2로)."""
    copy = Graph.model_validate(graph.to_json())
    trigger, design = _single(copy, TRIGGER_TYPE), _single(copy, DESIGN_TYPE)
    if trigger is None or design is None:
        raise ApiError(422, "DESIGN_FLOW_INVALID")
    design.params = _design_params(body.design, defaults, design.params)
    design.type_version = ai_design.DEFINITION_V3.spec.type_version
    copy.edges = [e for e in copy.edges if (e.target.node, e.target.port) != (design.id, "runner")]
    for node in copy.nodes:
        if node.type == PR_TYPE:
            node.params = {**node.params, "docPath": defaults.docPath}
            node.type_version = github_pr.DEFINITION.spec.type_version
    return copy


@router.post("/api/design/runs", status_code=201)
async def start_design(body: DesignRunCreate, request: Request) -> dict[str, Any]:
    services = services_of(request)
    defaults, _ = load_defaults(services)
    flow_id = body.flowId or defaults.flowId
    if flow_id is None:
        raise ApiError(422, "DESIGN_FLOW_INVALID")
    flow = flows_repo.get_flow(services.db, flow_id)
    if flow is None:
        raise ApiError(404, "FLOW_NOT_FOUND")
    graph = design_graph(flows_repo.graph_of(flow), body, defaults)
    return create_run_from(services, flow, graph, {"repo": body.repo, "issue": body.issue})


# 설계 기록 -----------------------------------------------------------------------------------------
def _outputs(steps: list[StepRow], node_type: str, port: str) -> dict[str, Any] | None:
    for step in steps:
        if step.node_type == node_type and step.outputs_json:
            value = json.loads(step.outputs_json).get(port)
            if isinstance(value, dict):
                return value
    return None


def _pr_url(services: Services, steps: list[StepRow]) -> str | None:
    pr = _outputs(steps, PR_TYPE, "pr")
    url = pr.get("url") if pr else None
    prefix = web_base(services.settings) + "/"
    return url if isinstance(url, str) and url.startswith(prefix) and len(url) < 500 else None


def _design_node(run: RunRow) -> GraphNode | None:
    graph = Graph.model_validate(json.loads(run.graph_json))
    return _single(graph, DESIGN_TYPE)


def _usable(services: Services, skill_ids: list[str]) -> set[str]:
    rows = skills_repo.get_skills(services.db, skill_ids)
    return {
        skill_id
        for skill_id, row in rows.items()
        if row.enabled and "design" in skills_repo.loads_list(row.stages_json)
    }


def _record(
    services: Services, run: RunRow, steps: list[StepRow], frozen: list[RunSkillRow]
) -> dict[str, Any]:
    node = _design_node(run)
    params = node.params if node else {}
    spec = _outputs(steps, DESIGN_TYPE, "spec")
    title = spec.get("title") if spec else None
    ids = [str(i) for i in params.get("skills", []) if isinstance(i, str)]
    usable = _usable(services, [r.skill_id for r in frozen] + ids)
    return {
        **run_summary_json(run),
        "designTitle": title if isinstance(title, str) else None,
        "prUrl": _pr_url(services, steps),
        "design": {
            "flowId": run.flow_id,
            "runner": params.get("runner", "claude"),
            "model": params.get("model", ""),
            "skills": ids,
            "language": params.get("language", "auto"),
            "extraInstructions": params.get("extraInstructions", ""),
        },
        "skills": [
            {
                "id": r.skill_id,
                "name": r.name,
                "contentHash": r.content_hash,
                "available": r.skill_id in usable,
            }
            for r in frozen
        ],
    }


@router.get("/api/design/runs")
async def list_design_runs(
    request: Request, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> dict[str, Any]:
    services = services_of(request)
    runs = runs_repo.runs_with_node_type(services.db, DESIGN_TYPE, limit)
    ids = [r.id for r in runs]
    steps = runs_repo.steps_of_runs(services.db, ids)
    frozen: dict[str, list[RunSkillRow]] = {run_id: [] for run_id in ids}
    for row in skills_repo.run_skills_of(services.db, ids):
        frozen[row.run_id].append(row)
    return {
        "runs": [
            _record(services, r, runs_repo.latest_steps(steps.get(r.id, [])), frozen[r.id]) for r in runs
        ]
    }

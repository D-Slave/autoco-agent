"""실행 API·SSE(계약 4장)."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from autoco_agent.api.deps import Services, services_of
from autoco_agent.api.errors import ApiError, safe_fields
from autoco_agent.api.serialize import validation_json
from autoco_agent.api.skill_views import api_error
from autoco_agent.core.graph import Graph
from autoco_agent.core.registry import NodeRegistry
from autoco_agent.core.run_state import TERMINAL_RUN, RunStatus
from autoco_agent.core.skills import SkillError
from autoco_agent.core.validation import validate_graph
from autoco_agent.db import budget
from autoco_agent.db import flows as flows_repo
from autoco_agent.db import runs as repo
from autoco_agent.db import usage as usage_repo
from autoco_agent.db.models import FlowRow, RunRow, utcnow
from autoco_agent.runtime.executor import RunFinished, StepNotWaiting
from autoco_agent.runtime.skill_apply import SkillUnavailable, freeze_skills, skill_lookup
from autoco_agent.runtime.views import event_json, run_detail_json, run_summary_json, step_json

log = logging.getLogger(__name__)
router = APIRouter()

PING_SECONDS = 15.0
TERMINAL = {s.value for s in TERMINAL_RUN}


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    inputs: dict[str, Any] = Field(default_factory=dict)
    # 이번 실행에만 쓸 그래프(이슈 화면에서 노드를 고쳐 실행). 없으면 저장한 흐름 그대로. 흐름 원본은 바뀌지 않는다
    graph: Graph | None = None


class Decision(BaseModel):
    model_config = ConfigDict(extra="ignore")

    note: str = Field(default="", max_length=4000)


def _run_or_404(services: Services, run_id: str) -> RunRow:
    run = repo.get_run(services.db, run_id)
    if run is None:
        raise ApiError(404, "RUN_NOT_FOUND")
    return run


def _detail(services: Services, run_id: str) -> dict[str, Any]:
    run = _run_or_404(services, run_id)
    return run_detail_json(run, repo.steps_of(services.db, run_id))


def _trigger_inputs(registry: NodeRegistry, graph_nodes: list[Any], raw: dict[str, Any]) -> dict[str, Any]:
    for node in graph_nodes:
        definition = registry.get(node.type, node.type_version)
        if definition is None or not definition.spec.trigger:
            continue
        if definition.spec.run_inputs_model is None:
            # 사람이 시작하지 않는 트리거(라벨 트리거): 흐름을 켜 두면 폴러가 시작한다
            raise ApiError(422, "INVALID_RUN_INPUTS", fields=[])
        try:
            parsed = definition.spec.run_inputs_model.model_validate(raw)
        except ValidationError as exc:
            raise ApiError(422, "INVALID_RUN_INPUTS", fields=safe_fields(list(exc.errors()))) from None
        dumped: dict[str, Any] = parsed.model_dump(mode="json")
        return dumped
    return {}


def create_run_from(
    services: Services,
    flow: FlowRow,
    graph: Graph,
    raw_inputs: dict[str, Any],
    *,
    trigger: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """검증 → 트리거 입력 → 스킬 사본 고정 → 실행 만들기(흐름 실행·새 설계·라벨 폴러가 같이 쓴다).

    `trigger`가 있으면 폴러가 검사한 입력(`raw_inputs`)을 그대로 쓰고 실행에 트리거 정보를 남긴다.
    하루·한 달 비용 한도에 이미 닿았으면 만들지 않는다: 화면은 409, 라벨 폴러는 `BudgetExceeded`(설계 P5 4.3).
    """
    issues = validate_graph(graph, services.registry, skill_lookup(services.db))
    if issues:
        raise ApiError(422, "FLOW_INVALID", issues=validation_json(issues)["issues"])
    breach = budget.check_start(services.db, utcnow())
    if breach is not None:
        if trigger is not None:
            raise budget.BudgetExceeded(breach)
        raise ApiError(409, "BUDGET_EXCEEDED", limit=breach.public(), detail=breach.text())
    inputs = (
        raw_inputs if trigger is not None else _trigger_inputs(services.registry, graph.nodes, raw_inputs)
    )
    try:
        skills = freeze_skills(services.db, services.registry, graph)
    except SkillUnavailable as missing:
        raise ApiError(
            422, "SKILL_UNAVAILABLE", nodeId=missing.node_id, index=missing.index, reason=missing.reason
        ) from None
    except SkillError as error:
        raise api_error(error) from None
    run, steps = repo.create_run(
        services.db, flow.id, flow.name, flow.version, graph, inputs, skills, trigger
    )
    repo.add_event(services.db, run.id, None, "run", {"run": run_summary_json(run)})
    services.hub.notify(run.id)
    services.executor.wake()
    return run_detail_json(run, steps)


@router.post("/api/flows/{flow_id}/runs", status_code=201)
async def start_run(flow_id: str, body: RunCreate, request: Request) -> dict[str, Any]:
    services = services_of(request)
    flow = flows_repo.get_flow(services.db, flow_id)
    if flow is None:
        raise ApiError(404, "FLOW_NOT_FOUND")
    graph = body.graph if body.graph is not None else flows_repo.graph_of(flow)
    if body.graph is not None:
        log.info("run of flow %s uses an edited graph (%d nodes)", flow.id, len(graph.nodes))
    return create_run_from(services, flow, graph, body.inputs)


@router.get("/api/runs")
async def list_runs(
    request: Request,
    flow_id: Annotated[str | None, Query(alias="flowId", max_length=64)] = None,
    status: Annotated[RunStatus | None, Query()] = None,
    created_from: Annotated[datetime | None, Query(alias="from")] = None,
    created_to: Annotated[datetime | None, Query(alias="to")] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    services = services_of(request)
    try:
        usage_repo.check_period(created_from, created_to)
    except usage_repo.InvalidPeriod:
        raise ApiError(422, "INVALID_PERIOD") from None
    rows = repo.list_runs(
        services.db,
        flow_id,
        status.value if status else None,
        limit + 1,
        created_from=created_from,
        created_to=created_to,
        before=decode_cursor(cursor) if cursor else None,
    )
    page, more = rows[:limit], len(rows) > limit
    steps = usage_repo.step_usage_rows(services.db, [r.id for r in page])
    now = utcnow()
    return {
        "runs": [run_summary_json(r, usage_repo.run_totals(r, steps[r.id], now)) for r in page],
        "nextCursor": encode_cursor(page[-1]) if more else None,
    }


def encode_cursor(run: RunRow) -> str:
    raw = f"{usage_repo.aware(run.created_at).isoformat()}|{run.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        at, run_id = raw.split("|", 1)
        parsed = datetime.fromisoformat(at)
    except ValueError:  # UnicodeDecodeError·binascii.Error도 ValueError다
        raise ApiError(422, "INVALID_REQUEST", fields=["query.cursor"]) from None
    if not run_id or len(run_id) > 32:
        raise ApiError(422, "INVALID_REQUEST", fields=["query.cursor"])
    return parsed, run_id


@router.get("/api/runs/{run_id}")
async def get_run(run_id: str, request: Request) -> dict[str, Any]:
    return _detail(services_of(request), run_id)


@router.post("/api/runs/{run_id}/cancel", status_code=202)
async def cancel_run(run_id: str, request: Request) -> dict[str, Any]:
    services = services_of(request)
    _run_or_404(services, run_id)
    try:
        services.executor.cancel(run_id)
    except RunFinished:
        raise ApiError(409, "RUN_FINISHED") from None
    return _detail(services, run_id)


def _decide(request: Request, run_id: str, step_id: str, approved: bool, note: str) -> dict[str, Any]:
    services = services_of(request)
    _run_or_404(services, run_id)
    try:
        step = services.executor.decide(run_id, step_id, approved, note)
    except LookupError:
        raise ApiError(404, "STEP_NOT_FOUND") from None
    except StepNotWaiting:
        raise ApiError(409, "STEP_NOT_WAITING") from None
    return step_json(step)


@router.post("/api/runs/{run_id}/steps/{step_id}/approve")
async def approve(
    run_id: str, step_id: str, request: Request, body: Decision | None = None
) -> dict[str, Any]:
    return _decide(request, run_id, step_id, True, (body or Decision()).note)


@router.post("/api/runs/{run_id}/steps/{step_id}/reject")
async def reject(run_id: str, step_id: str, request: Request, body: Decision | None = None) -> dict[str, Any]:
    return _decide(request, run_id, step_id, False, (body or Decision()).note)


def _sse(event: str, data: dict[str, Any], event_id: int | None = None) -> bytes:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def _start_after(after: int | None, last_event_id: str | None) -> int:
    if last_event_id and last_event_id.strip().isdigit():
        return int(last_event_id.strip())
    return after or 0


async def _event_stream(
    request: Request, services: Services, run_id: str, after: int
) -> AsyncIterator[bytes]:
    wakeup = services.hub.subscribe(run_id)
    try:
        while True:
            wakeup.clear()
            rows = repo.events_after(services.db, run_id, after)
            for row in rows:
                after = row.id or after
                yield _sse(row.kind, event_json(row), row.id)
            if rows:
                continue
            run = repo.get_run(services.db, run_id)
            if run is None or run.status in TERMINAL:
                yield _sse("end", {"runId": run_id, "status": run.status if run else None})
                return
            if await request.is_disconnected():
                return
            try:
                await asyncio.wait_for(wakeup.wait(), PING_SECONDS)
            except TimeoutError:
                yield b": ping\n\n"
    finally:
        services.hub.unsubscribe(run_id, wakeup)


@router.get("/api/runs/{run_id}/events")
async def run_events(
    run_id: str,
    request: Request,
    after: Annotated[int | None, Query(ge=0)] = None,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID", max_length=20)] = None,
) -> StreamingResponse:
    services = services_of(request)
    _run_or_404(services, run_id)
    stream = _event_stream(request, services, run_id, _start_after(after, last_event_id))
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no"},
    )

"""단계 결과 자세히 보기(P1 API 3.4·3.5): 변경 diff, 검사 출력."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import ValidationError

from autoco_agent.api.deps import Services, services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.core.ports import PortType
from autoco_agent.db import runs as repo
from autoco_agent.db.models import RunRow, StepRow
from autoco_agent.nodes.change import ChangeValue, ChecksValue
from autoco_agent.runtime.change_view import DiffUnavailable, changed_files, file_diff

router = APIRouter()

CHECK_NODE = "check.run"
CHECK_PORTS = ("passed", "failed")


def _loads(raw: str | None) -> Any:
    return None if raw is None else json.loads(raw)


def _run_step(services: Services, run_id: str, step_id: str) -> tuple[RunRow, StepRow]:
    run = repo.get_run(services.db, run_id)
    if run is None:
        raise ApiError(404, "RUN_NOT_FOUND")
    step = repo.get_step(services.db, step_id)
    if step is None or step.run_id != run_id:
        raise ApiError(404, "STEP_NOT_FOUND")
    return run, step


def _change_of(services: Services, step: StepRow) -> ChangeValue:
    """단계가 낸 `change` 값(구현·리뷰 통과·검사 통과). 없으면 422."""
    definition = services.registry.get(step.node_type, step.type_version)
    outputs = _loads(step.outputs_json)
    if definition is None or not isinstance(outputs, dict):
        raise ApiError(422, "INVALID_REQUEST", fields=[])
    for port in definition.spec.outputs:
        if port.type is PortType.CHANGE and isinstance(outputs.get(port.name), dict):
            try:
                return ChangeValue.model_validate(outputs[port.name])
            except ValidationError:
                break
    raise ApiError(422, "INVALID_REQUEST", fields=[])


@router.get("/api/runs/{run_id}/steps/{step_id}/diff")
async def step_diff(
    run_id: str,
    step_id: str,
    request: Request,
    path: str | None = Query(default=None, min_length=1, max_length=4096),
) -> dict[str, Any]:
    services = services_of(request)
    run, step = _run_step(services, run_id, step_id)
    change = _change_of(services, step)
    work_dir = services.settings.runs_dir / run.id
    repo_dir = work_dir / "repo"
    if run.work_dir_removed or not repo_dir.is_dir():
        raise ApiError(410, "WORKDIR_REMOVED")
    try:
        files = await changed_files(services.settings, repo_dir, change.baseSha, change.headSha)
        if path is None:
            return {"files": files, "truncated": False}
        if path not in {f["path"] for f in files}:
            raise ApiError(422, "INVALID_REQUEST", fields=["path"])
        diff, truncated = await file_diff(
            services.settings, repo_dir, work_dir, change.baseSha, change.headSha, path
        )
    except DiffUnavailable:
        raise ApiError(410, "WORKDIR_REMOVED") from None
    return {"path": path, "diff": diff, "truncated": truncated}


@router.get("/api/runs/{run_id}/steps/{step_id}/checks")
async def step_checks(run_id: str, step_id: str, request: Request) -> dict[str, Any]:
    services = services_of(request)
    _, step = _run_step(services, run_id, step_id)
    if step.node_type != CHECK_NODE:
        raise ApiError(422, "INVALID_REQUEST", fields=[])
    outputs = _loads(step.outputs_json)
    for port in CHECK_PORTS:
        value = outputs.get(port) if isinstance(outputs, dict) else None
        raw = value.get("checks") if isinstance(value, dict) else None
        if isinstance(raw, dict):
            try:
                checks = ChecksValue.model_validate(raw)
            except ValidationError:
                break
            return {"results": [r.model_dump(mode="json") for r in checks.results]}
    return {"results": []}

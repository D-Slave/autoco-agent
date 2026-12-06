"""실행·단계·이벤트의 JSON 모양(계약 4장). API 응답과 SSE 이벤트가 같은 함수를 쓴다."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from autoco_agent.core.errors import StepErrorCode, step_error_message
from autoco_agent.db.models import RunEventRow, RunRow, StepRow


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value if value.tzinfo else value.replace(tzinfo=UTC)
    return aware.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _loads(raw: str | None) -> Any:
    return None if raw is None else json.loads(raw)


def error_message(code: str | None, detail: str | None) -> str | None:
    if code is None:
        return None
    try:
        base = step_error_message(StepErrorCode(code))
    except ValueError:
        base = step_error_message(StepErrorCode.INTERNAL)
    return f"{base}: {detail}" if detail else base


def step_json(step: StepRow) -> dict[str, Any]:
    return {
        "id": step.id,
        "nodeId": step.node_id,
        "nodeType": step.node_type,
        "typeVersion": step.type_version,
        "status": step.status,
        "attempt": step.attempt,
        "errorCode": step.error_code,
        "errorMessage": error_message(step.error_code, step.error_detail),
        "outputs": _loads(step.outputs_json),
        "usage": _loads(step.usage_json),
        "waitMessage": step.wait_message,
        "decision": step.decision,
        "decisionNote": step.decision_note,
        "startedAt": iso(step.started_at),
        "finishedAt": iso(step.finished_at),
    }


def run_summary_json(run: RunRow) -> dict[str, Any]:
    return {
        "id": run.id,
        "flowId": run.flow_id,
        "flowName": run.flow_name,
        "flowVersion": run.flow_version,
        "status": run.status,
        "inputs": json.loads(run.inputs_json),
        "cancelRequested": run.cancel_requested,
        "createdAt": iso(run.created_at),
        "startedAt": iso(run.started_at),
        "finishedAt": iso(run.finished_at),
    }


def run_detail_json(run: RunRow, steps: list[StepRow]) -> dict[str, Any]:
    return {
        **run_summary_json(run),
        "graph": json.loads(run.graph_json),
        "workDirRemoved": run.work_dir_removed,
        "steps": [step_json(s) for s in steps],
    }


def event_json(row: RunEventRow) -> dict[str, Any]:
    return {"id": row.id, "runId": row.run_id, "at": iso(row.created_at), **json.loads(row.data_json)}

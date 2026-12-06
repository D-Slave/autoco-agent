"""응답 직렬화 도우미(시각, 검증 이슈)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from autoco_agent.core.validation import ValidationIssue


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value if value.tzinfo else value.replace(tzinfo=UTC)
    return aware.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def issue_json(issue: ValidationIssue) -> dict[str, Any]:
    return {
        "code": issue.code.value,
        "message": issue.message,
        "nodeId": issue.node_id,
        "edgeIndex": issue.edge_index,
        "port": issue.port,
        "field": issue.field,
    }


def validation_json(issues: list[ValidationIssue]) -> dict[str, Any]:
    return {"valid": not issues, "issues": [issue_json(i) for i in issues]}

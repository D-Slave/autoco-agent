"""응답 직렬화 도우미(시각, 검증 이슈)."""

from __future__ import annotations

from typing import Any

from autoco_agent.core.validation import ValidationIssue
from autoco_agent.runtime.views import iso

__all__ = ["iso", "issue_json", "validation_json"]


def issue_json(issue: ValidationIssue) -> dict[str, Any]:
    return {
        "code": issue.code.value,
        "message": issue.message,
        "nodeId": issue.node_id,
        "edgeIndex": issue.edge_index,
        "port": issue.port,
        "field": issue.field,
        "reason": issue.reason,
    }


def validation_json(issues: list[ValidationIssue]) -> dict[str, Any]:
    return {"valid": not issues, "issues": [issue_json(i) for i in issues]}

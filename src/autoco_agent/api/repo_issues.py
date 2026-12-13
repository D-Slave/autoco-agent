"""레포별 이슈 보드(설계 `docs/specs/2026-12-14-repo-issues.md`).

`GET /api/repos/{id}/issues`: GitHub의 이슈(gh로 API만 읽음, 쓰지 않음)와, 이 컴퓨터에서 그 이슈로 돌린 실행을 묶는다.
이슈 제목·본문은 신뢰하지 않는 글이라 화면이 글자로만 보인다. 본문은 보내지 않는다.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from autoco_agent.db import runs as runs_db
from autoco_agent.db.models import RunRow, StepRow
from autoco_agent.runtime.github_api import repo_path, with_query
from autoco_agent.runtime.views import iso

PER_PAGE = 100
RUN_SCAN = 1000
RUNS_PER_ISSUE = 10
TITLE_LIMIT = 300
LABELS_LIMIT = 10

IssueState = Literal["open", "closed", "all"]


def issues_path(repo: str, state: IssueState) -> str:
    return with_query(repo_path(repo, "issues"), state=state, per_page=PER_PAGE, sort="updated")


def _text(value: Any, limit: int) -> str:
    return value[:limit] if isinstance(value, str) else ""


def _https(value: Any) -> str | None:
    return value if isinstance(value, str) and value.startswith("https://") else None


def github_issues(raw: Any) -> list[dict[str, Any]]:
    """GitHub 이슈 목록에서 PR을 빼고 보일 칸만 고른다."""
    items = raw if isinstance(raw, list) else []
    out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict) or "pull_request" in item:
            continue
        number = item.get("number")
        if not isinstance(number, int) or number <= 0:
            continue
        labels = [
            _text(label.get("name"), 50)
            for label in item.get("labels") or []
            if isinstance(label, dict) and isinstance(label.get("name"), str)
        ][:LABELS_LIMIT]
        user = item.get("user")
        out.append(
            {
                "number": number,
                "title": _text(item.get("title"), TITLE_LIMIT),
                "state": "closed" if item.get("state") == "closed" else "open",
                "url": _https(item.get("html_url")),
                "labels": labels,
                "author": _text(user.get("login"), 100) if isinstance(user, dict) else "",
                "comments": item.get("comments") if isinstance(item.get("comments"), int) else 0,
                "updatedAt": _text(item.get("updated_at"), 40) or None,
            }
        )
    return out


def _issue_of(row: RunRow) -> int | None:
    try:
        inputs = json.loads(row.inputs_json)
    except ValueError:
        return None
    number = inputs.get("issue") if isinstance(inputs, dict) else None
    return number if isinstance(number, int) and not isinstance(number, bool) and number > 0 else None


def _pr_of(steps: list[StepRow]) -> dict[str, Any] | None:
    """실행 단계 출력 중 마지막 PR(설계 PR·코드 PR)."""
    found: dict[str, Any] | None = None
    for step in steps:
        if not step.outputs_json:
            continue
        try:
            outputs = json.loads(step.outputs_json)
        except ValueError:
            continue
        pr = outputs.get("pr") if isinstance(outputs, dict) else None
        url = _https(pr.get("url")) if isinstance(pr, dict) else None
        if url and isinstance(pr, dict):
            number = pr.get("number")
            found = {"url": url, "number": number if isinstance(number, int) else None}
    return found


def runs_by_issue(db: Any, repo: str) -> dict[int, list[dict[str, Any]]]:
    """이 레포로 돌린 실행을 이슈 번호별로(최근 순, 이슈마다 몇 개까지)."""
    rows = runs_db.runs_for_repo(db, repo, RUN_SCAN)
    grouped: dict[int, list[RunRow]] = {}
    for row in rows:
        number = _issue_of(row)
        if number is not None and len(grouped.setdefault(number, [])) < RUNS_PER_ISSUE:
            grouped[number].append(row)
    steps = runs_db.steps_of_runs(db, [row.id for group in grouped.values() for row in group])
    return {
        number: [
            {
                "id": row.id,
                "flowId": row.flow_id,
                "flowName": row.flow_name,
                "status": row.status,
                "createdAt": iso(row.created_at),
                "finishedAt": iso(row.finished_at),
                "pr": _pr_of(steps.get(row.id, [])),
            }
            for row in group
        ]
        for number, group in grouped.items()
    }


def board(issues: list[dict[str, Any]], runs: dict[int, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    return [{**issue, "runs": runs.get(issue["number"], [])} for issue in issues]

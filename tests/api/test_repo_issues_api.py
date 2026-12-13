"""레포별 이슈 보드 API: GitHub 이슈(PR 뺌) + 이슈별 이 컴퓨터의 실행·PR."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session

from autoco_agent.api.app import create_app
from autoco_agent.api.repo_issues import github_issues
from autoco_agent.config import Settings
from autoco_agent.db.flows import new_id
from autoco_agent.db.models import RunRow, StepRow
from tests.conftest import BASE_URL, login
from tests.fakes import github as gh
from tests.fakes.world import World, make_world

REPO = "octo/hello"
NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, settings)


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def issue(number: int, title: str, **extra: Any) -> dict[str, Any]:
    return {
        "number": number,
        "title": title,
        "state": "open",
        "html_url": f"https://github.com/{REPO}/issues/{number}",
        "labels": [{"name": "feat"}],
        "user": {"login": "octo"},
        "comments": 2,
        "updated_at": "2026-12-13T10:00:00Z",
        **extra,
    }


def add_run(
    db: Engine, number: int, status: str, minutes: int, pr: str | None = None, repo: str = REPO
) -> str:
    run = RunRow(
        id=new_id(),
        flow_id="flow-a",
        flow_name="설계 흐름",
        flow_version=1,
        graph_json=json.dumps({"nodes": [], "edges": []}),
        inputs_json=json.dumps({"repo": repo, "issue": number}),
        status=status,
        created_at=NOW + timedelta(minutes=minutes),
    )
    step = StepRow(
        id=new_id(),
        run_id=run.id,
        node_id="pr",
        node_type="github.pr",
        type_version=1,
        position=0,
        status="SUCCEEDED",
        outputs_json=json.dumps({"pr": {"url": pr, "number": 9, "branch": "b"}}) if pr else None,
    )
    with Session(db, expire_on_commit=False) as session:
        session.add(run)
        session.add(step)
        session.commit()
    return run.id


def test_board_joins_github_issues_with_local_runs(api: TestClient, world: World) -> None:
    gh.put(
        world.bin,
        f"repos/{REPO}/issues",
        [
            issue(5, "목격 위치 공유"),
            issue(4, "PR이라 뺀다", pull_request={"url": "x"}),
            issue(2, "공유 카드", html_url="javascript:alert(1)"),
            issue(1, "즐겨찾기 알림"),
        ],
    )
    repo_id = api.post("/api/repos", json={"repo": REPO}).json()["id"]
    db: Engine = api.app.state.services.db  # type: ignore[attr-defined]
    add_run(db, 2, "FAILED", 0)
    waiting = add_run(db, 2, "WAITING_HUMAN", 5)
    done = add_run(db, 1, "SUCCEEDED", 1, pr="https://github.com/octo/hello/pull/9")
    add_run(db, 1, "SUCCEEDED", 2, repo="octo/other")  # 다른 레포는 섞지 않는다
    add_run(db, 7, "SUCCEEDED", 3, repo="OCTO/Hello")  # 대소문자는 같은 레포(열린 목록에 없는 이슈라 안 보임)

    body = api.get(f"/api/repos/{repo_id}/issues").json()
    assert body["state"] == "open" and body["truncated"] is False
    assert body["repo"]["repo"] == REPO
    by_number = {item["number"]: item for item in body["issues"]}
    assert list(by_number) == [5, 2, 1]
    assert by_number[5]["runs"] == []
    assert by_number[5]["labels"] == ["feat"] and by_number[5]["author"] == "octo"
    assert by_number[2]["url"] is None  # https가 아닌 주소는 버린다
    assert by_number[2]["runs"][0]["id"] == waiting
    assert [r["status"] for r in by_number[2]["runs"]] == ["WAITING_HUMAN", "FAILED"]
    assert by_number[1]["runs"][0]["id"] == done
    assert by_number[1]["runs"][0]["pr"] == {"url": "https://github.com/octo/hello/pull/9", "number": 9}
    assert by_number[1]["runs"][0]["flowName"] == "설계 흐름"
    assert "body" not in by_number[1]

    # 오류: 없는 레포 id, GitHub가 404
    assert api.get("/api/repos/" + "0" * 32 + "/issues").json()["error"]["code"] == "REPO_NOT_FOUND"
    gh.remove(world.bin, f"repos/{REPO}/issues")
    failed = api.get(f"/api/repos/{repo_id}/issues")
    assert failed.status_code >= 400
    assert api.get(f"/api/repos/{repo_id}/issues?state=bad").status_code == 422


def test_github_issues_ignores_odd_items() -> None:
    raw = [
        None,
        {"number": "3"},
        {"number": 0},
        {"number": 3, "title": 5, "labels": [None, {"name": 1}], "user": None},
    ]
    assert github_issues(raw) == [
        {
            "number": 3,
            "title": "",
            "state": "open",
            "url": None,
            "labels": [],
            "author": "",
            "comments": 0,
            "updatedAt": None,
        }
    ]
    assert github_issues({"message": "x"}) == []


def test_issue_detail_has_body_and_run_steps(api: TestClient, world: World) -> None:
    gh.put(
        world.bin, f"repos/{REPO}/issues/2", {**issue(2, "공유 카드"), "body": "## 원하는 것\n\n카드 공유"}
    )
    gh.put(world.bin, f"repos/{REPO}/issues/4", issue(4, "PR", pull_request={"url": "x"}))
    repo_id = api.post("/api/repos", json={"repo": REPO}).json()["id"]
    db: Engine = api.app.state.services.db  # type: ignore[attr-defined]
    old = add_run(db, 2, "FAILED", 0)
    new = add_run(db, 2, "WAITING_HUMAN", 5)
    add_run(db, 3, "RUNNING", 6)

    body = api.get(f"/api/repos/{repo_id}/issues/2").json()
    item = body["issue"]
    assert (item["number"], item["title"], item["body"]) == (2, "공유 카드", "## 원하는 것\n\n카드 공유")
    assert [r["id"] for r in item["runs"]] == [new, old]
    assert item["runs"][0]["steps"] == [
        {"nodeId": "pr", "nodeType": "github.pr", "typeVersion": 1, "status": "SUCCEEDED", "iteration": 0}
    ]

    def error(number: int) -> str:
        return str(api.get(f"/api/repos/{repo_id}/issues/{number}").json()["error"]["code"])

    assert error(4) == "ISSUE_NOT_FOUND"  # PR
    assert error(9) == "ISSUE_NOT_FOUND"  # GitHub 404
    assert error(0) == "ISSUE_NOT_FOUND"
    assert api.get("/api/repos/" + "0" * 32 + "/issues/2").json()["error"]["code"] == "REPO_NOT_FOUND"

    # 레포 목록: 레포마다 승인 대기·진행 중 수(대소문자 무시)
    add_run(db, 5, "QUEUED", 7, repo="Octo/Hello")
    repos = api.get("/api/repos").json()["repos"]
    assert repos[0]["runs"] == {"waiting": 1, "active": 2}

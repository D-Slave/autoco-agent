"""레포 등록(설계 P4 4장, API 계약 `docs/specs/2026-12-12-p4-api.md` 3장).

`GET/POST /api/repos`, `DELETE /api/repos/{id}`, `POST /api/repos/{id}/check`, `POST /api/repos/inspect`,
`GET /api/fs/folders`, `GET /api/repos/{id}/issues`(이슈 보드), `GET /api/repos/{id}/issues/{number}`(이슈 상세). 로컬 폴더는 읽기만 하고(git을 돌리지 않음) 홈 폴더 아래만 받는다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.api import repo_issues
from autoco_agent.api.deps import services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.api.routes_setup import check_and_record
from autoco_agent.api.skill_views import api_error
from autoco_agent.db import repos
from autoco_agent.db.models import RepoRow
from autoco_agent.nodes.common import valid_repo
from autoco_agent.runtime.github_api import GitHubApi, GitHubApiError
from autoco_agent.runtime.local_repo import LocalRepoError, inspect_folder, list_folders
from autoco_agent.runtime.views import iso

router = APIRouter()

LOCAL_ERROR_STATUS = {
    "PATH_NOT_ALLOWED": 422,
    "PATH_NOT_FOUND": 404,
    "FOLDER_UNREADABLE": 403,
    "NOT_GIT_REPO": 422,
    "NOT_GITHUB_REPO": 422,
}


def _local_error(error: LocalRepoError) -> ApiError:
    return ApiError(LOCAL_ERROR_STATUS[error.code], error.code)


def repo_json(row: RepoRow) -> dict[str, Any]:
    last = json.loads(row.last_check_json) if row.last_check_json else None
    return {
        "id": row.id,
        "repo": row.repo,
        "title": row.title,
        "localPath": row.local_path,
        "createdAt": iso(row.created_at),
        "lastCheckedAt": iso(row.last_checked_at),
        "lastPassed": row.last_passed,
        "lastCheck": last,
    }


class PathRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    path: str = Field(min_length=1, max_length=4096)


class RepoCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    repo: str | None = Field(default=None, max_length=200)
    path: str | None = Field(default=None, min_length=1, max_length=4096)
    title: str | None = Field(default=None, max_length=200)


@router.get("/api/repos")
async def get_repos(request: Request) -> dict[str, Any]:
    """등록한 레포와 레포마다 이 컴퓨터의 승인 대기·진행 중 실행 수."""
    services = services_of(request)
    activity = repo_issues.repo_activity(services.db)
    none = {"waiting": 0, "active": 0}
    return {
        "repos": [
            {**repo_json(row), "runs": activity.get(row.repo.lower(), none)}
            for row in repos.list_repos(services.db)
        ]
    }


@router.post("/api/repos/inspect")
async def inspect(body: PathRequest, request: Request) -> dict[str, Any]:
    settings = services_of(request).settings
    try:
        found = inspect_folder(body.path, Path.home(), settings.data_dir, settings.github_url)
    except LocalRepoError as error:
        raise _local_error(error) from None
    return {"path": str(found.path), "repo": found.repo, "branch": found.branch}


@router.post("/api/repos", status_code=201)
async def create_repo(body: RepoCreateRequest, request: Request, response: Response) -> dict[str, Any]:
    """`repo`(owner/name)나 `path`(로컬 폴더) 중 하나 이상. 폴더면 origin에서 레포를 알아낸다.
    이미 등록한 레포면 새로 만들지 않고 로컬 폴더·보일 이름만 바꿔 200으로 돌려준다."""
    services = services_of(request)
    settings = services.settings
    repo = body.repo.strip() if body.repo is not None else None
    if repo is not None and not valid_repo(repo):
        raise ApiError(422, "INVALID_REPO")
    local_path: str | None = None
    if body.path is not None:
        try:
            found = inspect_folder(body.path, Path.home(), settings.data_dir, settings.github_url)
        except LocalRepoError as error:
            raise _local_error(error) from None
        if repo is not None and repo.lower() != found.repo.lower():
            raise ApiError(422, "REPO_MISMATCH")
        repo, local_path = found.repo, str(found.path)
    if repo is None:
        raise ApiError(422, "INVALID_REQUEST", fields=["repo"])
    title = body.title.strip() if body.title else None
    try:
        row, created = repos.save_repo(services.db, repo, local_path=local_path, title=title or None)
    except repos.RepoLimit:
        raise ApiError(409, "REPO_LIMIT") from None
    if not created:
        response.status_code = 200
    return {**repo_json(row), "created": created}


@router.delete("/api/repos/{repo_id}", status_code=204)
async def delete_repo(repo_id: str, request: Request) -> Response:
    if not repos.delete_repo(services_of(request).db, repo_id):
        raise ApiError(404, "REPO_NOT_FOUND")
    return Response(status_code=204)


@router.post("/api/repos/{repo_id}/check")
async def check_repo(repo_id: str, request: Request) -> dict[str, Any]:
    services = services_of(request)
    row = repos.get_repo(services.db, repo_id)
    if row is None:
        raise ApiError(404, "REPO_NOT_FOUND")
    result = await check_and_record(services, row.id, row.repo)
    saved = repos.get_repo(services.db, repo_id)
    return {"result": result, "repo": repo_json(saved) if saved else None}


@router.get("/api/repos/{repo_id}/issues")
async def repo_issue_board(
    repo_id: str,
    request: Request,
    state: Annotated[repo_issues.IssueState, Query()] = "open",
) -> dict[str, Any]:
    """GitHub 이슈(최근 갱신 순 100개까지)와 이슈별 이 컴퓨터의 실행."""
    services = services_of(request)
    row = repos.get_repo(services.db, repo_id)
    if row is None:
        raise ApiError(404, "REPO_NOT_FOUND")
    try:
        raw = await GitHubApi(services.settings).get(repo_issues.issues_path(row.repo, state))
    except GitHubApiError as error:
        raise api_error(error) from None
    issues = repo_issues.github_issues(raw)
    return {
        "repo": repo_json(row),
        "state": state,
        "issues": repo_issues.board(issues, repo_issues.runs_by_issue(services.db, row.repo)),
        "truncated": isinstance(raw, list) and len(raw) >= repo_issues.PER_PAGE,
    }


@router.get("/api/repos/{repo_id}/issues/{number}")
async def repo_issue_detail(repo_id: str, number: int, request: Request) -> dict[str, Any]:
    """이슈 하나(본문 포함)와 그 이슈의 실행(최근 순 50개, 단계 상태 포함)."""
    services = services_of(request)
    row = repos.get_repo(services.db, repo_id)
    if row is None:
        raise ApiError(404, "REPO_NOT_FOUND")
    if number <= 0:
        raise ApiError(404, "ISSUE_NOT_FOUND")
    try:
        raw = await GitHubApi(services.settings).get(repo_issues.issue_path(row.repo, number))
    except GitHubApiError as error:
        if error.kind == "not_found":
            raise ApiError(404, "ISSUE_NOT_FOUND") from None
        raise api_error(error) from None
    issue = repo_issues.github_issue(raw)
    if issue is None:
        raise ApiError(404, "ISSUE_NOT_FOUND")
    runs = repo_issues.runs_by_issue(services.db, row.repo, only=number, per_issue=repo_issues.RUNS_IN_DETAIL)
    return {
        "repo": repo_json(row),
        "issue": {**issue, "body": repo_issues.issue_body(raw), "runs": runs.get(number, [])},
    }


@router.get("/api/fs/folders")
async def folders(
    request: Request, path: Annotated[str | None, Query(max_length=4096)] = None
) -> dict[str, Any]:
    settings = services_of(request).settings
    try:
        return list_folders(path, Path.home(), settings.data_dir)
    except LocalRepoError as error:
        raise _local_error(error) from None

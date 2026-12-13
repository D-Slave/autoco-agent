"""시작하기(P2 API 3장): `GET /api/setup`, `POST /api/setup/repo-check`."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.api.deps import Services, services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.api.skill_views import api_error
from autoco_agent.db import repos
from autoco_agent.nodes.checks_config import ChecksConfigError
from autoco_agent.nodes.common import valid_repo
from autoco_agent.runtime import app_checks, setup
from autoco_agent.runtime.github_api import GitHubApi, GitHubApiError
from autoco_agent.runtime.local_repo import LocalRepoError, allowed_folder
from autoco_agent.runtime.notify import channels
from autoco_agent.runtime.notify.envfile import slack_config
from autoco_agent.runtime.notify.notifier import load_preferences

router = APIRouter()


class RepoCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    repo: str = Field(max_length=200)


@router.get("/api/setup")
async def get_setup(request: Request, refresh: Annotated[int, Query(ge=0, le=1)] = 0) -> dict[str, Any]:
    services = services_of(request)
    settings = services.settings
    snapshot = await services.environment.snapshot(refresh=bool(refresh))
    tool = channels.find_desktop_tool(settings.child_path)
    flags = load_preferences(services.db)["channels"]
    notifications = {
        "desktop": tool.name if tool else None,
        "desktop_on": flags["desktop"],
        "slack": slack_config(settings.data_dir).url is not None,
        "slack_on": flags["slack"],
    }
    identity = await setup.git_identity(settings)
    return setup.setup_report(settings, snapshot, identity, repos.passed_repos(services.db), notifications)


@router.post("/api/setup/repo-check")
async def repo_check(body: RepoCheckRequest, request: Request) -> dict[str, Any]:
    services = services_of(request)
    repo = body.repo.strip()
    if not valid_repo(repo):
        raise ApiError(422, "INVALID_REPO")
    row = repos.find_repo(services.db, repo)
    return await check_and_record(services, row.id if row else None, repo)


def _app_config(services: Services, repo: str) -> bytes | None:
    try:
        return app_checks.read_config(services.settings, repo)
    except ChecksConfigError:
        return None  # 저장할 때 크기를 막으므로 손으로 넣은 파일뿐(검사 노드는 형식 오류로 알린다)


async def check_and_record(services: Services, repo_id: str | None, repo: str) -> dict[str, Any]:
    """레포 점검(+ 로컬 폴더를 등록했으면 로컬 검사 설정 줄). 통과하면 등록한 레포 표에 넣고, 이미 있으면 결과를 적는다."""
    row = repos.get_repo(services.db, repo_id) if repo_id else None
    folder: Path | None = None
    if row and row.local_path:
        try:  # 등록한 뒤 링크로 바뀌었을 수 있어 읽을 때마다 다시 확인한다
            folder = allowed_folder(row.local_path, Path.home(), services.settings.data_dir)
        except LocalRepoError:
            folder = None  # "로컬 폴더를 읽을 수 없습니다"
    labels = setup.label_names(services.db, repo)
    try:
        result = await setup.repo_check(
            GitHubApi(services.settings),
            repo,
            labels,
            local_folder=folder,
            local=bool(row and row.local_path),
            app_config=_app_config(services, repo),
        )
    except GitHubApiError as error:
        raise api_error(error) from None
    if row is None and result["passed"]:
        try:
            row, _ = repos.save_repo(services.db, result["repo"])
        except repos.RepoLimit:
            row = None  # 표가 가득 차도 점검 결과는 돌려준다
    if row is not None:
        repos.record_check(services.db, row.id, result)
    return result

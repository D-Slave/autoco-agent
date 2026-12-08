"""시작하기(P2 API 3장): `GET /api/setup`, `POST /api/setup/repo-check`."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.api.deps import services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.api.skill_views import api_error
from autoco_agent.nodes.common import valid_repo
from autoco_agent.runtime import setup
from autoco_agent.runtime.github_api import GitHubApi, GitHubApiError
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
    return setup.setup_report(settings, snapshot, identity, setup.checked_repos(services.db), notifications)


@router.post("/api/setup/repo-check")
async def repo_check(body: RepoCheckRequest, request: Request) -> dict[str, Any]:
    services = services_of(request)
    repo = body.repo.strip()
    if not valid_repo(repo):
        raise ApiError(422, "INVALID_REPO")
    labels = setup.label_names(services.db, repo)
    try:
        result = await setup.repo_check(GitHubApi(services.settings), repo, labels)
    except GitHubApiError as error:
        raise api_error(error) from None
    if result["passed"]:
        setup.remember_repo(services.db, result["repo"])
    return result

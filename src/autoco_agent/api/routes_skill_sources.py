"""마켓플레이스 레포 API(설계 4.4·6장). 미리 보기·설치는 `/api/skills/github/*`를 레포·경로로 다시 쓴다."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.api.deps import Services, services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.api.routes_skills import github_key, guarded
from autoco_agent.api.skill_views import source_row_json
from autoco_agent.db import skills as repo
from autoco_agent.db.models import SkillSourceRow
from autoco_agent.nodes.common import valid_repo
from autoco_agent.runtime.github_api import GitHubApi
from autoco_agent.runtime.skill_import import read_source

router = APIRouter()


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    repo: str = Field(min_length=3, max_length=140)


def _source_or_404(services: Services, source_id: str) -> SkillSourceRow:
    row = repo.get_source(services.db, source_id)
    if row is None:
        raise ApiError(404, "SOURCE_NOT_FOUND")
    return row


@router.get("/api/skill-sources")
async def list_sources(request: Request) -> dict[str, Any]:
    services = services_of(request)
    return {"sources": [source_row_json(services.settings, r) for r in repo.list_sources(services.db)]}


@router.post("/api/skill-sources", status_code=201)
async def create_source(body: SourceCreate, request: Request) -> dict[str, Any]:
    services = services_of(request)
    if not valid_repo(body.repo):
        raise ApiError(422, "INVALID_REQUEST", fields=["repo"])
    if repo.source_by_repo(services.db, body.repo) is not None:
        raise ApiError(409, "SOURCE_EXISTS")
    name, index, commit = await guarded(
        read_source(GitHubApi(services.settings), services.repo_cache, body.repo)
    )
    if repo.source_by_repo(services.db, body.repo) is not None:
        raise ApiError(409, "SOURCE_EXISTS")
    row = repo.save_source(services.db, body.repo, name, index, commit)
    return source_row_json(services.settings, row)


@router.delete("/api/skill-sources/{source_id}", status_code=204)
async def delete_source(source_id: str, request: Request) -> Response:
    if not repo.delete_source(services_of(request).db, source_id):
        raise ApiError(404, "SOURCE_NOT_FOUND")
    return Response(status_code=204)


@router.post("/api/skill-sources/{source_id}/refresh")
async def refresh_source(source_id: str, request: Request) -> dict[str, Any]:
    services = services_of(request)
    row = _source_or_404(services, source_id)
    name, index, commit = await guarded(
        read_source(GitHubApi(services.settings), services.repo_cache, row.repo)
    )
    updated = repo.save_source(services.db, row.repo, name, index, commit, source_id=row.id)
    return source_row_json(services.settings, updated)


def _plugins(row: SkillSourceRow) -> list[dict[str, Any]]:
    index = json.loads(row.index_json)
    plugins = index.get("plugins") if isinstance(index, dict) else None
    return [p for p in plugins if isinstance(p, dict)] if isinstance(plugins, list) else []


@router.get("/api/skill-sources/{source_id}/skills")
async def source_skills(source_id: str, request: Request) -> dict[str, Any]:
    services = services_of(request)
    row = _source_or_404(services, source_id)
    installed = {r.source_key: r.id for r in repo.list_skills(services.db) if r.source_key}
    plugins, skills = [], []
    for plugin in _plugins(row):
        items = [s for s in plugin.get("skills", []) if isinstance(s, dict)]
        plugins.append(
            {
                "name": plugin.get("name"),
                "description": plugin.get("description", ""),
                "supported": bool(plugin.get("supported")),
                "reason": plugin.get("reason"),
                "repo": plugin.get("repo"),
                "commitSha": plugin.get("commitSha"),
                "skillCount": len(items),
            }
        )
        for item in items:
            key = github_key(str(item.get("repo", "")), str(item.get("path", "")))
            skills.append(
                {
                    "plugin": plugin.get("name"),
                    "name": item.get("name"),
                    "repo": item.get("repo"),
                    "path": item.get("path"),
                    "commitSha": item.get("commitSha"),
                    "installedSkillId": installed.get(key),
                }
            )
    return {"source": source_row_json(services.settings, row), "plugins": plugins, "skills": skills}

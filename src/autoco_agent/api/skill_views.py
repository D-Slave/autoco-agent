"""스킬·마켓플레이스 응답 JSON 모양(계약 `docs/specs/2026-12-06-design-page-api.md`)과 오류 바꾸기."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from autoco_agent.api.errors import ApiError
from autoco_agent.api.serialize import iso
from autoco_agent.config import Settings
from autoco_agent.core.marketplace import MarketplaceInvalid
from autoco_agent.core.skills import ParsedSkill, SkillError, Skipped
from autoco_agent.db import skills as repo
from autoco_agent.db.models import SkillFileRow, SkillRow, SkillSourceRow
from autoco_agent.runtime.github_api import GitHubApiError
from autoco_agent.runtime.skill_import import FetchedSkill

GITHUB_ERRORS = {
    "unavailable": (503, "GITHUB_UNAVAILABLE"),
    "not_found": (404, "GITHUB_NOT_FOUND"),
    "failed": (502, "GITHUB_FAILED"),
}


def api_error(error: Exception) -> ApiError:
    """스킬·GitHub·마켓플레이스 예외 → API 오류(고정 문구 + 규칙 이름·다시 할 시각만)."""
    if isinstance(error, SkillError):
        return ApiError(422, error.code, rule=error.rule)
    if isinstance(error, MarketplaceInvalid):
        return ApiError(422, "MARKETPLACE_INVALID")
    if isinstance(error, GitHubApiError):
        if error.kind == "rate_limited":
            return ApiError(429, "GITHUB_RATE_LIMITED", retryAt=iso(error.retry_at))
        status, code = GITHUB_ERRORS.get(error.kind, (502, "GITHUB_FAILED"))
        return ApiError(status, code)
    raise error


def web_base(settings: Settings) -> str:
    """화면에 보일 링크의 앞부분. https 호스트를 설정했으면 그 호스트, 아니면 github.com."""
    host = settings.github_host
    return f"https://{host}" if host else "https://github.com"


def tree_url(settings: Settings, repo_name: str, sha: str, path: str) -> str:
    folder = path.rsplit("/", 1)[0] if "/" in path else ""
    tail = f"/{quote(folder, safe='/')}" if folder else ""
    return f"{web_base(settings)}/{repo_name}/tree/{sha}{tail}"


def skipped_json(items: tuple[Skipped, ...] | list[Skipped]) -> list[dict[str, str]]:
    return [{"path": s.path, "reason": s.reason} for s in items]


def source_json(settings: Settings, row: SkillRow) -> dict[str, Any]:
    source = repo.source_of(row)
    repo_name, sha, path = source.get("repo"), source.get("commitSha"), source.get("path")
    if isinstance(repo_name, str) and isinstance(sha, str) and isinstance(path, str):
        source = {**source, "url": tree_url(settings, repo_name, sha, path)}
    return source


def skill_json(settings: Settings, row: SkillRow, stats: tuple[int, int] | None = None) -> dict[str, Any]:
    count, total = stats or (0, 0)
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "sourceKind": row.source_kind,
        "source": source_json(settings, row),
        "license": row.license,
        "stages": repo.loads_list(row.stages_json),
        "trustedStages": repo.loads_list(row.trusted_stages_json),
        "contentHash": row.content_hash,
        "enabled": row.enabled,
        "builtin": row.source_kind == "BUILTIN",
        "version": row.version,
        "fileCount": count,
        "totalSize": total,
        "createdAt": iso(row.created_at),
        "updatedAt": iso(row.updated_at),
    }


def skill_detail_json(settings: Settings, row: SkillRow, files: list[SkillFileRow]) -> dict[str, Any]:
    stats = (len(files), sum(f.size for f in files))
    return {
        **skill_json(settings, row, stats),
        "files": [{"path": f.path, "size": f.size, "content": f.content} for f in files],
    }


def parsed_files_json(parsed: ParsedSkill) -> list[dict[str, Any]]:
    return [{"path": f.path, "size": f.size, "content": f.content} for f in parsed.files]


def preview_json(settings: Settings, fetched: FetchedSkill, existing_id: str | None) -> dict[str, Any]:
    parsed = fetched.parsed
    return {
        "repo": fetched.repo,
        "path": fetched.path,
        "commitSha": fetched.commit_sha,
        "contentHash": parsed.content_hash,
        "name": parsed.name,
        "description": parsed.description,
        "license": fetched.info.license,
        "stars": fetched.info.stars,
        "url": tree_url(settings, fetched.repo, fetched.commit_sha, fetched.path),
        "files": parsed_files_json(parsed),
        "skipped": skipped_json(parsed.skipped),
        "totalSize": parsed.total_size,
        "existingSkillId": existing_id,
    }


def source_row_json(settings: Settings, row: SkillSourceRow) -> dict[str, Any]:
    index = json.loads(row.index_json)
    plugins = index.get("plugins", []) if isinstance(index, dict) else []
    skills = sum(len(p.get("skills", [])) for p in plugins if isinstance(p, dict))
    return {
        "id": row.id,
        "repo": row.repo,
        "name": row.name,
        "kind": index.get("kind") if isinstance(index, dict) else None,
        "pluginCount": len(plugins),
        "skillCount": skills,
        "fetchedAt": iso(row.fetched_at),
        "fetchedCommit": row.fetched_commit,
        "url": f"{web_base(settings)}/{row.repo}",
        "createdAt": iso(row.created_at),
    }

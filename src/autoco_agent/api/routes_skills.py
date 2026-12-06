"""스킬 라이브러리 API(설계 `2026-12-06-design-page.md` 6장, 계약 `2026-12-06-design-page-api.md`).

쓰기 요청은 다른 API처럼 세션 + CSRF + Origin(`LocalSecurityMiddleware`). 오류 문구는 고정이고, 로그에는 스킬 내용·검색어를 넣지 않는다.
"""

from __future__ import annotations

import difflib
import json
import posixpath
from collections.abc import Awaitable
from typing import Annotated, Any, Literal, TypeVar

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from autoco_agent.api.deps import Services, services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.api.serialize import iso
from autoco_agent.api.skill_views import (
    api_error,
    preview_json,
    skill_detail_json,
    skill_json,
    skipped_json,
    web_base,
)
from autoco_agent.core.marketplace import MarketplaceInvalid
from autoco_agent.core.skills import (
    ID_PATTERN,
    SHA_PATTERN,
    STAGES,
    WRITE_STAGES,
    ParsedSkill,
    SkillError,
    SkillFile,
    Skipped,
    classify,
    parse_skill,
)
from autoco_agent.db import skills as repo
from autoco_agent.db.models import SkillRow, utcnow
from autoco_agent.nodes.common import valid_repo
from autoco_agent.runtime import local_skills
from autoco_agent.runtime.github_api import GitHubApi, GitHubApiError
from autoco_agent.runtime.skill_import import (
    QUERY_LIMIT,
    SEARCH_MAX_PAGE,
    FetchedSkill,
    latest,
    preview,
    search,
    skill_dir,
)

router = APIRouter()

Stage = Literal["design", "implement", "review", "test"]
DIFF_LIMIT = 200_000
MARKETPLACE_KEYS = ("sourceId", "marketplace", "plugin")
T = TypeVar("T")


def _design_only() -> list[Stage]:
    return ["design"]


def _stages(value: list[str]) -> list[str]:
    if len(set(value)) != len(value):
        raise ValueError("duplicate stage")
    return [s for s in STAGES if s in value]


class UploadFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=300)
    content: str = Field(max_length=70_000)


class UploadRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    files: list[UploadFile] = Field(min_length=1, max_length=60)
    stages: list[Stage] = Field(default_factory=_design_only, min_length=1, max_length=3)

    _check_stages = field_validator("stages")(_stages)


class LocalImport(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(pattern=local_skills.NAME_PATTERN)
    stages: list[Stage] = Field(default_factory=_design_only, min_length=1, max_length=3)

    _check_stages = field_validator("stages")(_stages)


class GithubInstall(BaseModel):
    model_config = ConfigDict(extra="ignore")

    repo: str = Field(max_length=140)
    path: str = Field(max_length=300)
    commitSha: str = Field(pattern=SHA_PATTERN)
    contentHash: str = Field(pattern=r"^[0-9a-f]{64}$")
    stages: list[Stage] = Field(default_factory=_design_only, min_length=1, max_length=3)
    sourceId: str | None = Field(default=None, pattern=ID_PATTERN)
    plugin: str | None = Field(default=None, max_length=100)

    _check_stages = field_validator("stages")(_stages)


class SkillUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    commitSha: str = Field(pattern=SHA_PATTERN)
    contentHash: str = Field(pattern=r"^[0-9a-f]{64}$")


class SkillPatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    version: int = Field(ge=1)
    enabled: bool | None = None
    stages: list[Stage] | None = Field(default=None, max_length=3)
    trustedStages: list[Literal["implement", "test"]] | None = Field(default=None, max_length=2)


async def guarded(action: Awaitable[T]) -> T:
    """스킬·GitHub·마켓플레이스 예외를 API 오류로."""
    try:
        return await action
    except (SkillError, GitHubApiError, MarketplaceInvalid) as error:
        raise api_error(error) from None


def _skill_or_404(services: Services, skill_id: str) -> SkillRow:
    row = repo.get_skill(services.db, skill_id)
    if row is None:
        raise ApiError(404, "SKILL_NOT_FOUND")
    return row


def _detail(services: Services, row: SkillRow) -> dict[str, Any]:
    return skill_detail_json(services.settings, row, repo.files_of(services.db, row.id))


def _saved(services: Services, row: SkillRow, skipped: tuple[Skipped, ...], updated: bool) -> dict[str, Any]:
    return {"skill": _detail(services, row), "skipped": skipped_json(skipped), "updated": updated}


def github_key(repo_name: str, path: str) -> str:
    return f"GITHUB:{repo_name.lower()}:{path}"


def _check_repo_path(repo_name: str, path: str) -> None:
    if not valid_repo(repo_name) or skill_dir(path) is None:
        raise ApiError(422, "INVALID_REQUEST", fields=["repo" if not valid_repo(repo_name) else "path"])


# 목록·상세 ---------------------------------------------------------------------------------
@router.get("/api/skills")
async def list_skills(request: Request, stage: Annotated[Stage | None, Query()] = None) -> dict[str, Any]:
    services = services_of(request)
    stats = repo.file_stats(services.db)
    rows = [
        r for r in repo.list_skills(services.db) if stage is None or stage in repo.loads_list(r.stages_json)
    ]
    rows.sort(key=lambda r: (r.source_kind != "BUILTIN", r.name.casefold(), r.created_at))
    return {"skills": [skill_json(services.settings, r, stats.get(r.id)) for r in rows]}


# 파일 올리기 --------------------------------------------------------------------------------
def _strip_folder(files: list[UploadFile]) -> tuple[list[tuple[str, str]], str]:
    """폴더째 고른 경우(`my-skill/SKILL.md`처럼 모두 같은 첫 폴더 아래) 그 폴더를 떼고 이름 후보로 쓴다."""
    pairs = [(f.path, f.content) for f in files]
    firsts = {p.split("/", 1)[0] for p, _ in pairs}
    if len(firsts) == 1 and all("/" in p for p, _ in pairs):
        folder = firsts.pop()
        return [(p.split("/", 1)[1], c) for p, c in pairs], folder
    return pairs, ""


def parse_upload(files: list[UploadFile]) -> ParsedSkill:
    pairs, folder = _strip_folder(files)
    kept: list[SkillFile] = []
    skipped: list[Skipped] = []
    for path, content in pairs:
        reason = classify(path)
        if reason is None:
            kept.append(SkillFile(path, content))
        else:
            skipped.append(Skipped(path, reason))
    return parse_skill(kept, folder or "업로드한 스킬", skipped)


@router.post("/api/skills/upload", status_code=201)
async def upload(body: UploadRequest, request: Request) -> dict[str, Any]:
    services = services_of(request)
    try:
        parsed = parse_upload(body.files)
    except SkillError as error:
        raise api_error(error) from None
    row = repo.create_skill(
        services.db,
        parsed,
        source_kind="UPLOAD",
        source={"uploadedAt": iso(utcnow())},
        source_key=None,
        license=None,
        stages=body.stages,
    )
    return _saved(services, row, parsed.skipped, updated=False)


# 내 Claude 스킬 ------------------------------------------------------------------------------
def _local_key(name: str) -> str:
    return f"LOCAL_CLAUDE:{name}"


@router.get("/api/skills/local")
async def list_local(request: Request) -> dict[str, Any]:
    services = services_of(request)
    available, items = local_skills.list_local()
    imported = {
        (r.source_key or ""): r.id for r in repo.list_skills(services.db) if r.source_kind == "LOCAL_CLAUDE"
    }
    return {
        "available": available,
        "skills": [
            {
                "name": i.name,
                "title": i.title,
                "description": i.description,
                "valid": i.valid,
                "importedSkillId": imported.get(_local_key(i.name)),
            }
            for i in items
        ],
    }


@router.post("/api/skills/local/import")
async def import_local(body: LocalImport, request: Request, response: Response) -> dict[str, Any]:
    services = services_of(request)
    try:
        parsed = local_skills.read_local(body.name)
    except local_skills.LocalSkillNotFound:
        raise ApiError(404, "SKILL_NOT_FOUND") from None
    except SkillError as error:
        raise api_error(error) from None
    source = {"name": body.name, "importedAt": iso(utcnow())}
    key = _local_key(body.name)
    existing = repo.find_by_source_key(services.db, key)
    if existing is None:
        try:
            row = repo.create_skill(
                services.db,
                parsed,
                source_kind="LOCAL_CLAUDE",
                source=source,
                source_key=key,
                license=None,
                stages=body.stages,
            )
        except repo.SourceKeyTaken:
            existing = repo.find_by_source_key(services.db, key)
        else:
            response.status_code = 201
            return _saved(services, row, parsed.skipped, updated=False)
    if existing is None:  # 먼저 들어간 줄이 그새 지워졌다
        raise ApiError(409, "SKILL_VERSION_CONFLICT")
    row = repo.replace_content(services.db, existing.id, parsed, source, None) or existing
    return _saved(services, row, parsed.skipped, updated=True)


# GitHub ---------------------------------------------------------------------------------------
@router.get("/api/skills/github/search")
async def github_search(
    request: Request,
    q: Annotated[str, Query(min_length=1, max_length=QUERY_LIMIT)],
    page: Annotated[int, Query(ge=1, le=SEARCH_MAX_PAGE)] = 1,
) -> dict[str, Any]:
    services = services_of(request)
    if not q.strip():
        raise ApiError(422, "INVALID_REQUEST", fields=["q"])
    result = await guarded(search(GitHubApi(services.settings), services.repo_cache, q.strip(), page))
    installed = {r.source_key: r.id for r in repo.list_skills(services.db) if r.source_key}
    items = []
    for repo_name, path in result["found"]:
        info = result["infos"].get(repo_name)
        folder = skill_dir(path) or ""
        items.append(
            {
                "repo": repo_name,
                "path": path,
                "name": posixpath.basename(folder) or repo_name.split("/", 1)[1],
                "url": f"{web_base(services.settings)}/{repo_name}",
                "stars": info.stars if info else None,
                "license": info.license if info else None,
                "pushedAt": info.pushed_at if info else None,
                "description": info.description if info else "",
                "installedSkillId": installed.get(github_key(repo_name, path)),
            }
        )
    return {"items": items, "page": page, "totalCount": result["totalCount"], "hasMore": result["hasMore"]}


@router.get("/api/skills/github/preview")
async def github_preview(
    request: Request,
    repo_name: Annotated[str, Query(alias="repo", max_length=140)],
    path: Annotated[str, Query(max_length=300)],
    ref: Annotated[str | None, Query(pattern=SHA_PATTERN)] = None,
) -> dict[str, Any]:
    services = services_of(request)
    _check_repo_path(repo_name, path)
    fetched = await guarded(preview(GitHubApi(services.settings), services.repo_cache, repo_name, path, ref))
    existing = repo.find_by_source_key(services.db, github_key(fetched.repo, path))
    return preview_json(services.settings, fetched, existing.id if existing else None)


def _github_source(fetched: FetchedSkill, branch: str | None, extra: dict[str, Any]) -> dict[str, Any]:
    return {
        "repo": fetched.repo,
        "path": fetched.path,
        "commitSha": fetched.commit_sha,
        "ref": branch,
        "fetchedAt": iso(utcnow()),
        **extra,
    }


def _plugin_pin(index_json: str, plugin: str, repo_name: str) -> str | None:
    """마켓플레이스 목록에서 그 플러그인이 고정한 sha·ref(업데이트 확인이 따른다). 없으면 None(기본 브랜치)."""
    try:
        index = json.loads(index_json)
    except ValueError:
        return None
    plugins = index.get("plugins") if isinstance(index, dict) else None
    for item in plugins if isinstance(plugins, list) else []:
        if not isinstance(item, dict) or item.get("name") != plugin:
            continue
        if str(item.get("repo", "")).lower() != repo_name.lower():
            continue
        pin = item.get("pin")
        return pin if isinstance(pin, str) and pin else None
    return None


def _marketplace_extra(services: Services, body: GithubInstall) -> tuple[str, dict[str, Any], str | None]:
    """(출처 종류, 마켓플레이스 칸, 업데이트 확인이 따를 ref)."""
    if body.sourceId is None:
        return "GITHUB", {}, None
    source = repo.get_source(services.db, body.sourceId)
    if source is None:
        raise ApiError(404, "SOURCE_NOT_FOUND")
    plugin = " ".join((body.plugin or "").split())[:100]
    pin = _plugin_pin(source.index_json, plugin, body.repo) if plugin else None
    return "MARKETPLACE", {"sourceId": source.id, "marketplace": source.repo, "plugin": plugin or None}, pin


@router.post("/api/skills/github/install")
async def github_install(body: GithubInstall, request: Request, response: Response) -> dict[str, Any]:
    services = services_of(request)
    _check_repo_path(body.repo, body.path)
    kind, extra, pin = _marketplace_extra(services, body)
    fetched = await guarded(
        preview(GitHubApi(services.settings), services.repo_cache, body.repo, body.path, body.commitSha)
    )
    if fetched.parsed.content_hash != body.contentHash:
        raise ApiError(409, "SKILL_CONTENT_CHANGED")
    key = github_key(fetched.repo, body.path)
    existing = repo.find_by_source_key(services.db, key)
    if existing is None:
        try:
            row = repo.create_skill(
                services.db,
                fetched.parsed,
                source_kind=kind,
                source=_github_source(fetched, pin, extra),
                source_key=key,
                license=fetched.info.license,
                stages=body.stages,
            )
        except repo.SourceKeyTaken:
            # 같은 스킬을 동시에 두 번 설치했다: 먼저 들어간 줄을 업데이트한다
            existing = repo.find_by_source_key(services.db, key)
        else:
            response.status_code = 201
            return _saved(services, row, fetched.parsed.skipped, updated=False)
    if existing is None:  # 먼저 들어간 줄이 그새 지워졌다
        raise ApiError(409, "SKILL_VERSION_CONFLICT")
    old = repo.source_of(existing)
    kept = {k: v for k, v in old.items() if k in MARKETPLACE_KEYS}
    ref = pin if kind == "MARKETPLACE" else old.get("ref")
    merged = kept | extra
    source = _github_source(fetched, ref, merged)
    # 검색으로 넣었던 스킬을 마켓플레이스에서 다시 설치하면 출처 종류도 마켓플레이스가 된다
    new_kind = "MARKETPLACE" if merged.get("sourceId") else existing.source_kind
    updated = repo.replace_content(
        services.db, existing.id, fetched.parsed, source, fetched.info.license, source_kind=new_kind
    )
    return _saved(services, updated or existing, fetched.parsed.skipped, updated=True)


# 상세·고치기·지우기 --------------------------------------------------------------------------------
@router.get("/api/skills/{skill_id}")
async def get_skill(skill_id: str, request: Request) -> dict[str, Any]:
    services = services_of(request)
    return _detail(services, _skill_or_404(services, skill_id))


def _patch_fields(row: SkillRow, body: SkillPatch) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    if body.enabled is not None:
        fields["enabled"] = body.enabled
    stages = repo.loads_list(row.stages_json)
    if body.stages is not None:
        try:
            stages = _stages(list(body.stages))
        except ValueError:
            raise ApiError(422, "INVALID_REQUEST", fields=["stages"]) from None
        fields["stages_json"] = json.dumps(stages)
    if body.trustedStages is not None:
        trusted = [s for s in WRITE_STAGES if s in body.trustedStages]
        if any(s not in stages for s in trusted):
            raise ApiError(422, "INVALID_REQUEST", fields=["trustedStages"])
        fields["trusted_stages_json"] = json.dumps(trusted)
    elif body.stages is not None:
        kept = [s for s in repo.loads_list(row.trusted_stages_json) if s in stages]
        fields["trusted_stages_json"] = json.dumps(kept)
    return fields


@router.patch("/api/skills/{skill_id}")
async def patch_skill(skill_id: str, body: SkillPatch, request: Request) -> dict[str, Any]:
    services = services_of(request)
    row = _skill_or_404(services, skill_id)
    if row.source_kind == "BUILTIN":
        raise ApiError(403, "SKILL_BUILTIN")
    try:
        updated = repo.patch_skill(services.db, skill_id, body.version, _patch_fields(row, body))
    except repo.VersionConflict as conflict:
        raise ApiError(409, "SKILL_VERSION_CONFLICT", currentVersion=conflict.current) from None
    if updated is None:
        raise ApiError(404, "SKILL_NOT_FOUND")
    return _detail(services, updated)


@router.delete("/api/skills/{skill_id}", status_code=204)
async def delete_skill(skill_id: str, request: Request) -> Response:
    services = services_of(request)
    row = _skill_or_404(services, skill_id)
    if row.source_kind == "BUILTIN":
        raise ApiError(403, "SKILL_BUILTIN")
    repo.delete_skill(services.db, skill_id)
    return Response(status_code=204)


# 업데이트 ----------------------------------------------------------------------------------------
def _remote(row: SkillRow) -> tuple[str, str, str | None]:
    if row.source_kind not in ("GITHUB", "MARKETPLACE"):
        raise ApiError(409, "SKILL_NOT_UPDATABLE")
    source = repo.source_of(row)
    repo_name, path, ref = source.get("repo"), source.get("path"), source.get("ref")
    if not isinstance(repo_name, str) or not isinstance(path, str) or not valid_repo(repo_name):
        raise ApiError(409, "SKILL_NOT_UPDATABLE")
    if skill_dir(path) is None:
        raise ApiError(409, "SKILL_NOT_UPDATABLE")
    return repo_name, path, ref if isinstance(ref, str) and ref else None


def file_diffs(old: dict[str, str], new: dict[str, str]) -> list[dict[str, str]]:
    """파일별 바뀐 줄(unified diff). 합계 DIFF_LIMIT에서 자른다."""
    diffs: list[dict[str, str]] = []
    budget = DIFF_LIMIT
    for path in sorted(set(old) | set(new)):
        before, after = old.get(path), new.get(path)
        if before == after:
            continue
        status = "added" if before is None else "removed" if after is None else "modified"
        lines = difflib.unified_diff(
            (before or "").splitlines(keepends=True),
            (after or "").splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
        text = "".join(lines)[: max(budget, 0)]
        budget -= len(text)
        diffs.append({"path": path, "status": status, "diff": text})
    return diffs


@router.post("/api/skills/{skill_id}/check-update")
async def check_update(skill_id: str, request: Request) -> dict[str, Any]:
    services = services_of(request)
    row = _skill_or_404(services, skill_id)
    repo_name, path, branch = _remote(row)
    fetched = await guarded(
        latest(GitHubApi(services.settings), services.repo_cache, repo_name, path, branch)
    )
    old = {f.path: f.content for f in repo.files_of(services.db, row.id)}
    new = {f.path: f.content for f in fetched.parsed.files}
    return {
        "skillId": row.id,
        "changed": fetched.parsed.content_hash != row.content_hash,
        "current": {"commitSha": repo.source_of(row).get("commitSha"), "contentHash": row.content_hash},
        "latest": preview_json(services.settings, fetched, row.id),
        "diff": file_diffs(old, new),
    }


@router.post("/api/skills/{skill_id}/update")
async def update_skill(skill_id: str, body: SkillUpdate, request: Request) -> dict[str, Any]:
    services = services_of(request)
    row = _skill_or_404(services, skill_id)
    repo_name, path, branch = _remote(row)
    fetched = await guarded(
        preview(GitHubApi(services.settings), services.repo_cache, repo_name, path, body.commitSha)
    )
    if fetched.parsed.content_hash != body.contentHash:
        raise ApiError(409, "SKILL_CONTENT_CHANGED")
    old = repo.source_of(row)
    extra = {k: v for k, v in old.items() if k in MARKETPLACE_KEYS}
    source = _github_source(fetched, branch, extra)
    updated = repo.replace_content(services.db, row.id, fetched.parsed, source, fetched.info.license)
    if updated is None:
        raise ApiError(404, "SKILL_NOT_FOUND")
    return _saved(services, updated, fetched.parsed.skipped, updated=True)

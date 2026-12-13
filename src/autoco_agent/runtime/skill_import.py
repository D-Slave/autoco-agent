"""GitHub·마켓플레이스에서 스킬 들여오기(설계 4.3·4.4).

- 미리 보기: 기본 브랜치(또는 고른 커밋) 머리 SHA를 먼저 정하고 그 SHA로 `SKILL.md` 폴더의 목록·`.md` 내용을 받는다.
- 설치·업데이트는 그 SHA로 다시 받아 내용 해시가 미리 보기와 같을 때만 저장한다(호출자가 비교).
- 마켓플레이스 레포: `.claude-plugin/marketplace.json`(512KB 상한)을 읽고, 지원하는 플러그인의 스킬을 트리 API로 찾는다.
  marketplace.json이 없으면 스킬 모음 레포로 본다.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any

from autoco_agent.core.marketplace import (
    MarketplaceInvalid,
    PluginSource,
    collection_skill_paths,
    parse_marketplace,
    plugin_skill_paths,
    valid_repo_name,
)
from autoco_agent.core.skills import (
    FILE_LIMIT,
    MAX_FILES,
    PATH_DEPTH,
    ParsedSkill,
    SkillError,
    SkillFile,
    Skipped,
    classify,
    decode_text,
    one_line,
    parse_skill,
    too_large,
    valid_sha,
)
from autoco_agent.runtime.github_api import GitHubApi, GitHubApiError, RepoInfoCache, repo_path, with_query

SEARCH_PAGE_SIZE = 30
SEARCH_MAX_PAGE = 10
SEARCH_RESULTS_CAP = 1000
QUERY_LIMIT = 200
REPO_PATH_LIMIT = 300
MAX_LISTINGS = 10
MAX_SKIPPED = 100
MARKETPLACE_LIMIT = 512 * 1024
MARKETPLACE_FILE = ".claude-plugin/marketplace.json"
MAX_EXTERNAL_REPOS = 10
REPO_INFO_CONCURRENCY = 5
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class RepoInfo:
    repo: str
    default_branch: str
    license: str | None
    stars: int | None
    pushed_at: str | None
    description: str


@dataclass(frozen=True)
class FetchedSkill:
    repo: str
    path: str
    commit_sha: str
    parsed: ParsedSkill
    info: RepoInfo


@dataclass
class TreeCache:
    """마켓플레이스 새로 읽기 한 번 안의 (레포, SHA) → 트리 blob 경로."""

    items: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    # 읽으려고 시도한 다른 레포(소문자). 못 읽은 레포도 세어 호출 수를 막는다
    tried: set[str] = field(default_factory=set)


def skill_dir(path: str) -> str | None:
    """레포 안 `SKILL.md` 경로를 검사해 그 폴더를 돌려준다(루트면 ""). 숨김 폴더(예: `.claude/skills`)는 허용한다."""
    if not path or len(path) > REPO_PATH_LIMIT or "\\" in path or _CONTROL.search(path):
        return None
    parts = path.split("/")
    if parts[-1] != "SKILL.md" or any(part in ("", ".", "..") for part in parts):
        return None
    return "/".join(parts[:-1])


def _str(value: Any, limit: int) -> str:
    return one_line(value, limit) if isinstance(value, str) else ""


def _license(raw: Any) -> str | None:
    if not isinstance(raw, dict):
        return None
    spdx = raw.get("spdx_id")
    if not isinstance(spdx, str) or spdx in ("", "NOASSERTION") or len(spdx) > 100:
        return None
    return spdx


async def repo_info(api: GitHubApi, cache: RepoInfoCache, repo: str) -> RepoInfo:
    data = cache.get(repo)
    if data is None:
        data = await api.get(repo_path(repo))
        if not isinstance(data, dict):
            raise GitHubApiError("failed")
        cache.put(repo, data)
    branch = data.get("default_branch")
    full = data.get("full_name")
    if not isinstance(branch, str) or not branch:
        raise GitHubApiError("failed")
    stars = data.get("stargazers_count")
    pushed = data.get("pushed_at")
    return RepoInfo(
        repo=full if isinstance(full, str) and valid_repo_name(full) else repo,
        default_branch=branch,
        license=_license(data.get("license")),
        stars=stars if isinstance(stars, int) else None,
        pushed_at=pushed if isinstance(pushed, str) and len(pushed) <= 40 else None,
        description=_str(data.get("description"), 300),
    )


async def head_sha(api: GitHubApi, repo: str, ref: str) -> str:
    data = await api.get(repo_path(repo, "commits", ref))
    sha = data.get("sha") if isinstance(data, dict) else None
    if not isinstance(sha, str) or not valid_sha(sha):
        raise GitHubApiError("failed")
    return sha


# 스킬 폴더 받기 -----------------------------------------------------------------------------
def _contents(repo: str, path: str, sha: str) -> str:
    return with_query(repo_path(repo, "contents", path), ref=sha)


@dataclass
class _Walk:
    markdown: list[tuple[str, str]] = field(default_factory=list)  # (스킬 기준 경로, 레포 경로)
    skipped: list[Skipped] = field(default_factory=list)
    listings: int = 0

    def skip(self, path: str, reason: str) -> None:
        if len(self.skipped) < MAX_SKIPPED:
            self.skipped.append(Skipped(path, reason))


def _entry(walk: _Walk, entry: Any, prefix: str, queue: list[tuple[str, str]]) -> None:
    if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
        return
    name, kind, repo_file = entry["name"], entry.get("type"), entry.get("path")
    relative = prefix + name
    if name.startswith("."):
        walk.skip(relative, "HIDDEN")
    elif kind == "dir" and isinstance(repo_file, str):
        if relative.count("/") + 1 >= PATH_DEPTH:
            walk.skip(relative, "TOO_DEEP")
        else:
            queue.append((repo_file, relative + "/"))
    elif kind != "file" or not isinstance(repo_file, str):
        walk.skip(relative, "NOT_REGULAR")
    else:
        _file_entry(walk, entry, relative, repo_file)


def _file_entry(walk: _Walk, entry: dict[str, Any], relative: str, repo_file: str) -> None:
    try:
        reason = classify(relative)
    except SkillError:
        walk.skip(relative[:200], "INVALID_PATH")
        return
    if reason is not None:
        walk.skip(relative, reason)
        return
    size = entry.get("size")
    if isinstance(size, int) and size > FILE_LIMIT:
        raise too_large("FILE_SIZE")
    walk.markdown.append((relative, repo_file))
    if len(walk.markdown) > MAX_FILES:
        raise too_large("FILE_COUNT")


async def _list_dir(api: GitHubApi, repo: str, folder: str, sha: str, walk: _Walk) -> None:
    queue: list[tuple[str, str]] = [(folder, "")]
    while queue:
        repo_dir, prefix = queue.pop(0)
        walk.listings += 1
        if walk.listings > MAX_LISTINGS:
            walk.skip(prefix.rstrip("/"), "TOO_DEEP")
            continue
        entries = await api.get(_contents(repo, repo_dir, sha))
        if not isinstance(entries, list):
            raise GitHubApiError("not_found")
        for entry in sorted(entries, key=lambda e: str(e.get("name")) if isinstance(e, dict) else ""):
            _entry(walk, entry, prefix, queue)


async def _file_text(api: GitHubApi, repo: str, repo_file: str, sha: str) -> str:
    data = await api.get(_contents(repo, repo_file, sha))
    if (
        not isinstance(data, dict)
        or data.get("encoding") != "base64"
        or not isinstance(data.get("content"), str)
    ):
        raise too_large("FILE_SIZE")  # 1MB 넘는 파일은 GitHub가 내용을 주지 않는다
    try:
        raw = base64.b64decode(data["content"], validate=False)
    except (binascii.Error, ValueError):
        raise GitHubApiError("failed") from None
    return decode_text(raw)


async def fetch_skill(api: GitHubApi, info: RepoInfo, path: str, sha: str) -> FetchedSkill:
    """그 SHA에서 스킬 폴더를 받아 검사한다. path는 `skill_dir`로 검사한 `SKILL.md` 경로."""
    folder = skill_dir(path)
    if folder is None:
        raise GitHubApiError("not_found")
    walk = _Walk()
    await _list_dir(api, info.repo, folder, sha, walk)
    files = [
        SkillFile(rel, await _file_text(api, info.repo, repo_file, sha)) for rel, repo_file in walk.markdown
    ]
    fallback = posixpath.basename(folder) or info.repo.split("/", 1)[1]
    parsed = parse_skill(files, fallback, walk.skipped)
    return FetchedSkill(repo=info.repo, path=path, commit_sha=sha, parsed=parsed, info=info)


async def preview(
    api: GitHubApi, cache: RepoInfoCache, repo: str, path: str, ref: str | None = None
) -> FetchedSkill:
    """ref(40자 SHA)가 없으면 기본 브랜치 머리 SHA로 고정한다."""
    info = await repo_info(api, cache, repo)
    sha = ref if ref else await head_sha(api, info.repo, info.default_branch)
    return await fetch_skill(api, info, path, sha)


async def latest(
    api: GitHubApi, cache: RepoInfoCache, repo: str, path: str, branch: str | None
) -> FetchedSkill:
    """업데이트 확인: 그 브랜치(없으면 기본 브랜치)의 지금 머리 SHA로 받는다."""
    info = await repo_info(api, cache, repo)
    sha = await head_sha(api, info.repo, branch or info.default_branch)
    return await fetch_skill(api, info, path, sha)


# 검색 ------------------------------------------------------------------------------------
def _search_item(raw: Any) -> tuple[str, str] | None:
    if not isinstance(raw, dict):
        return None
    repository, path = raw.get("repository"), raw.get("path")
    repo = repository.get("full_name") if isinstance(repository, dict) else None
    if not isinstance(repo, str) or not valid_repo_name(repo) or not isinstance(path, str):
        return None
    if skill_dir(path) is None:
        return None
    return repo, path


async def _infos(api: GitHubApi, cache: RepoInfoCache, repos: list[str]) -> dict[str, RepoInfo | None]:
    semaphore = asyncio.Semaphore(REPO_INFO_CONCURRENCY)

    async def one(repo: str) -> RepoInfo | None:
        async with semaphore:
            try:
                return await repo_info(api, cache, repo)
            except GitHubApiError:
                return None

    results = await asyncio.gather(*(one(r) for r in repos))
    return dict(zip(repos, results, strict=True))


async def search(api: GitHubApi, cache: RepoInfoCache, query: str, page: int) -> dict[str, Any]:
    """`search/code`(검색어 + `filename:SKILL.md`). 결과 레포마다 별 수·라이선스·최근 푸시(5분 캐시)."""
    path = with_query("search/code", q=f"{query} filename:SKILL.md", per_page=SEARCH_PAGE_SIZE, page=page)
    data = await api.get(path)
    if not isinstance(data, dict):
        raise GitHubApiError("failed")
    raw_items = data.get("items")
    found = [i for i in (_search_item(r) for r in (raw_items if isinstance(raw_items, list) else [])) if i]
    repos = list(dict.fromkeys(repo for repo, _ in found))[:SEARCH_PAGE_SIZE]
    infos = await _infos(api, cache, repos)
    total = data.get("total_count")
    total_count = total if isinstance(total, int) and total >= 0 else len(found)
    return {
        "found": found,
        "infos": infos,
        "totalCount": total_count,
        "hasMore": page < SEARCH_MAX_PAGE and page * SEARCH_PAGE_SIZE < min(total_count, SEARCH_RESULTS_CAP),
    }


# 마켓플레이스 ---------------------------------------------------------------------------------
async def _tree(api: GitHubApi, trees: TreeCache, repo: str, sha: str) -> list[str]:
    key = (repo.lower(), sha)
    if key not in trees.items:
        data = await api.get(with_query(repo_path(repo, "git", "trees", sha), recursive=1))
        entries = data.get("tree") if isinstance(data, dict) else None
        paths = [
            e["path"]
            for e in (entries if isinstance(entries, list) else [])
            if isinstance(e, dict) and e.get("type") == "blob" and isinstance(e.get("path"), str)
        ]
        trees.items[key] = paths
    return trees.items[key]


async def _marketplace_json(api: GitHubApi, repo: str, sha: str) -> Any:
    """marketplace.json(없으면 None). 512KB를 넘거나 JSON이 아니면 MarketplaceInvalid."""
    try:
        data = await api.get(_contents(repo, MARKETPLACE_FILE, sha))
    except GitHubApiError as error:
        if error.kind == "not_found":
            return None
        raise
    if not isinstance(data, dict) or data.get("type") != "file":
        raise MarketplaceInvalid()
    size = data.get("size")
    if not isinstance(size, int) or size > MARKETPLACE_LIMIT or data.get("encoding") != "base64":
        raise MarketplaceInvalid()
    try:
        return json.loads(base64.b64decode(str(data.get("content", ""))).decode("utf-8"))
    except (binascii.Error, ValueError):
        raise MarketplaceInvalid() from None


def _skills_json(repo: str, sha: str, paths: list[str]) -> list[dict[str, str]]:
    return [
        {"name": posixpath.basename(posixpath.dirname(p)), "path": p, "repo": repo, "commitSha": sha}
        for p in paths
    ]


async def _plugin_json(
    api: GitHubApi, cache: RepoInfoCache, trees: TreeCache, plugin: PluginSource, home: tuple[str, str]
) -> dict[str, Any]:
    base: dict[str, Any] = {"name": plugin.name, "description": plugin.description, "skills": []}
    if not plugin.supported:
        return {**base, "supported": False, "reason": plugin.reason, "repo": None, "commitSha": None}
    repo, sha = home
    target = plugin.repo if plugin.repo is not None else home[0]
    external = target.lower() != home[0].lower()
    if external:
        if target.lower() not in trees.tried and len(trees.tried) >= MAX_EXTERNAL_REPOS:
            return {**base, "supported": False, "reason": "LIMIT", "repo": plugin.repo, "commitSha": None}
        trees.tried.add(target.lower())
    if external or plugin.sha or plugin.ref:
        try:
            branch = plugin.ref
            if external:
                info = await repo_info(api, cache, target)
                repo = info.repo
                branch = branch or info.default_branch
            sha = plugin.sha or await head_sha(api, repo, branch or sha)
        except GitHubApiError as error:
            if error.kind in ("rate_limited", "unavailable"):
                raise
            return {
                **base,
                "supported": False,
                "reason": "UNREACHABLE",
                "repo": plugin.repo,
                "commitSha": None,
            }
    paths = plugin_skill_paths(await _tree(api, trees, repo, sha), plugin.dir, plugin.skill_dirs)
    return {
        **base,
        "supported": True,
        "reason": None,
        "repo": repo,
        "commitSha": sha,
        # 설치한 스킬의 업데이트 확인이 따를 고정값(sha가 있으면 그 커밋, 없으면 ref, 둘 다 없으면 기본 브랜치)
        "pin": plugin.sha or plugin.ref,
        "skills": _skills_json(repo, sha, paths),
    }


async def read_source(api: GitHubApi, cache: RepoInfoCache, repo: str) -> tuple[str, dict[str, Any], str]:
    """(이름, index_json, 읽은 커밋). 형식이 틀리면 MarketplaceInvalid."""
    info = await repo_info(api, cache, repo)
    sha = await head_sha(api, info.repo, info.default_branch)
    trees = TreeCache()
    raw = await _marketplace_json(api, info.repo, sha)
    if raw is None:
        paths = collection_skill_paths(await _tree(api, trees, info.repo, sha))
        if not paths:
            raise MarketplaceInvalid()
        name = info.repo.split("/", 1)[1]
        plugin = {
            "name": name,
            "description": info.description,
            "supported": True,
            "reason": None,
            "repo": info.repo,
            "commitSha": sha,
            "skills": _skills_json(info.repo, sha, paths),
        }
        return name, {"kind": "collection", "name": name, "plugins": [plugin]}, sha
    name, plugins = parse_marketplace(raw)
    items = [await _plugin_json(api, cache, trees, p, (info.repo, sha)) for p in plugins]
    return name, {"kind": "marketplace", "name": name, "plugins": items}, sha

"""Claude 플러그인 마켓플레이스(`.claude-plugin/marketplace.json`) 읽기(설계 4.4). 순수 함수.

- 필수: `name`(글), `plugins`(목록). 아니면 MarketplaceInvalid.
- 플러그인 `source` 중 지원: 상대 경로(같은 레포, `./`로 시작, `metadata.pluginRoot` 기준), `github`(`repo`, 선택 `ref`·`sha`),
  `git-subdir`(`url`이 GitHub `owner/repo` 줄임말일 때만, `path`, 선택 `ref`·`sha`).
- 지원 안 함(목록에 이유만): `url`·`git-subdir`의 다른 주소(URL), `npm`(NPM), `pip`(PIP), `archive`(ARCHIVE),
  명령을 실행하는 소스(COMMAND, 절대 실행하지 않는다), 그 밖(UNKNOWN), 모양이 틀림(INVALID).
- 플러그인 안 스킬 위치는 표준 배치 `<플러그인>/skills/<이름>/SKILL.md`. 플러그인 항목에 `skills`(경로 목록, 플러그인 폴더
  기준 `./…`)가 있으면 표준 배치 대신 그 경로만 본다: 경로가 스킬 폴더(`<경로>/SKILL.md`)이거나 스킬 폴더를 담은 폴더
  (`<경로>/*/SKILL.md`). 공식 `anthropics/skills`처럼 플러그인 여럿이 같은 폴더(`./`)를 쓰고 스킬을 나눠 적는 경우.
  스킬 모음 레포(marketplace.json 없음)는 `skills/*/SKILL.md`와 루트의 `*/SKILL.md`.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any

from autoco_agent.core.skills import one_line, valid_sha

MAX_PLUGINS = 200
MAX_SKILLS_PER_PLUGIN = 100
MAX_SKILL_PATHS = 100
NAME_LIMIT = 100
DESCRIPTION_LIMIT = 300
_REF = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}$")
UNSUPPORTED_KINDS = {"url": "URL", "npm": "NPM", "pip": "PIP", "archive": "ARCHIVE", "command": "COMMAND"}


class MarketplaceInvalid(Exception):
    pass


def valid_repo_name(value: str) -> bool:
    return (
        bool(_REPO.match(value)) and value.split("/", 1)[1] not in (".", "..") and not value.endswith(".git")
    )


@dataclass(frozen=True)
class PluginSource:
    name: str
    description: str
    supported: bool
    reason: str | None = None
    # None이면 마켓플레이스와 같은 레포
    repo: str | None = None
    ref: str | None = None
    sha: str | None = None
    dir: str = ""
    # 플러그인 항목의 `skills` 경로(플러그인 폴더 기준, 정규화). None이면 표준 배치
    skill_dirs: tuple[str, ...] | None = None


def relative_dir(raw: str) -> str | None:
    """레포 안 상대 폴더(정규화). 밖으로 나가거나 절대 경로·숨김이면 None. 루트는 ""."""
    if not raw or "\\" in raw or raw.startswith("/") or len(raw) > 300:
        return None
    normal = posixpath.normpath(raw)
    if normal == ".":
        return ""
    parts = normal.split("/")
    if any(part in ("", "..") or part.startswith(".") for part in parts):
        return None
    return normal


def _ref_and_sha(entry: dict[str, Any]) -> tuple[str | None, str | None, bool]:
    ref, sha = entry.get("ref"), entry.get("sha")
    if ref is not None and (not isinstance(ref, str) or not _REF.match(ref) or ".." in ref):
        return None, None, False
    if sha is not None and (not isinstance(sha, str) or not valid_sha(sha)):
        return None, None, False
    return ref, sha, True


def _unsupported(name: str, description: str, reason: str) -> PluginSource:
    return PluginSource(name, description, supported=False, reason=reason)


def _relative(name: str, description: str, raw: str, root: str) -> PluginSource:
    if not (raw == "." or raw.startswith("./")):
        return _unsupported(name, description, "INVALID")
    folder = relative_dir(posixpath.join(root, raw) if root else raw)
    if folder is None:
        return _unsupported(name, description, "INVALID")
    return PluginSource(name, description, supported=True, dir=folder)


def _object_source(name: str, description: str, source: dict[str, Any]) -> PluginSource:
    kind = source.get("source")
    if "command" in source or kind == "command":
        return _unsupported(name, description, "COMMAND")
    ref, sha, ok = _ref_and_sha(source)
    if kind == "github":
        repo = source.get("repo")
        if not ok or not isinstance(repo, str) or not valid_repo_name(repo):
            return _unsupported(name, description, "INVALID")
        return PluginSource(name, description, supported=True, repo=repo, ref=ref, sha=sha)
    if kind == "git-subdir":
        url, path = source.get("url"), source.get("path")
        if not isinstance(url, str) or not valid_repo_name(url):
            return _unsupported(name, description, "URL")
        folder = relative_dir(path) if isinstance(path, str) else None
        if not ok or folder is None:
            return _unsupported(name, description, "INVALID")
        return PluginSource(name, description, supported=True, repo=url, ref=ref, sha=sha, dir=folder)
    if isinstance(kind, str) and kind in UNSUPPORTED_KINDS:
        return _unsupported(name, description, UNSUPPORTED_KINDS[kind])
    return _unsupported(name, description, "UNKNOWN")


def _skill_dirs(raw: Any) -> tuple[str, ...] | None:
    """플러그인 항목의 `skills`(글 하나 또는 목록). `./`로 시작하는 상대 경로만, 틀린 항목은 뺀다. 없으면 None."""
    if raw is None:
        return None
    items = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
    found: list[str] = []
    for item in items[:MAX_SKILL_PATHS]:
        if not isinstance(item, str) or not (item == "." or item.startswith("./")):
            continue
        folder = relative_dir(item)
        if folder is not None and folder not in found:
            found.append(folder)
    return tuple(found)


def _plugin(entry: Any, root: str) -> PluginSource | None:
    if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
        return None
    name = one_line(entry["name"], NAME_LIMIT)
    if not name:
        return None
    raw_description = entry.get("description")
    description = one_line(raw_description, DESCRIPTION_LIMIT) if isinstance(raw_description, str) else ""
    source = entry.get("source")
    if isinstance(source, str):
        plugin = _relative(name, description, source, root)
    elif isinstance(source, dict):
        plugin = _object_source(name, description, source)
    else:
        return _unsupported(name, description, "INVALID")
    if not plugin.supported:
        return plugin
    return replace(plugin, skill_dirs=_skill_dirs(entry.get("skills")))


def parse_marketplace(data: Any) -> tuple[str, list[PluginSource]]:
    """(마켓플레이스 이름, 플러그인 목록)."""
    if not isinstance(data, dict):
        raise MarketplaceInvalid()
    name, plugins = data.get("name"), data.get("plugins")
    if not isinstance(name, str) or not one_line(name, NAME_LIMIT) or not isinstance(plugins, list):
        raise MarketplaceInvalid()
    metadata = data.get("metadata")
    root_raw = metadata.get("pluginRoot") if isinstance(metadata, dict) else None
    root = ""
    if isinstance(root_raw, str) and root_raw.strip():
        folder = relative_dir(root_raw)
        if folder is None:
            raise MarketplaceInvalid()
        root = folder
    parsed = [p for p in (_plugin(entry, root) for entry in plugins[:MAX_PLUGINS]) if p is not None]
    return one_line(name, NAME_LIMIT), parsed


def _children(paths: Iterable[str], folder: str) -> list[str]:
    """`<folder>/<이름>/SKILL.md`(이름은 숨김 아님, 한 단계)."""
    prefix = f"{folder}/" if folder else ""
    found = []
    for path in paths:
        if not path.startswith(prefix) or not path.endswith("/SKILL.md"):
            continue
        middle = path[len(prefix) : -len("/SKILL.md")]
        if middle and "/" not in middle and not middle.startswith("."):
            found.append(path)
    return found


def plugin_skill_paths(
    tree_paths: Iterable[str], folder: str, skill_dirs: tuple[str, ...] | None = None
) -> list[str]:
    """트리(blob 경로들)에서 플러그인의 스킬. 기본은 `<folder>/skills/<이름>/SKILL.md`.
    `skill_dirs`가 있으면 그 경로(플러그인 폴더 기준)만: 스킬 폴더 자체이거나 스킬 폴더를 담은 폴더."""
    paths = list(tree_paths)
    if skill_dirs is None:
        return sorted(_children(paths, posixpath.join(folder, "skills") if folder else "skills"))[
            :MAX_SKILLS_PER_PLUGIN
        ]
    present = set(paths)
    found: set[str] = set()
    for sub in skill_dirs:
        target = posixpath.join(folder, sub) if folder and sub else (folder or sub)
        own = f"{target}/SKILL.md" if target else "SKILL.md"
        if target and own in present:
            found.add(own)
        else:
            found.update(_children(paths, target))
    return sorted(found)[:MAX_SKILLS_PER_PLUGIN]


def collection_skill_paths(tree_paths: Iterable[str]) -> list[str]:
    """스킬 모음 레포: `skills/*/SKILL.md`와 루트의 `*/SKILL.md`."""
    paths = list(tree_paths)
    nested = plugin_skill_paths(paths, "")
    top = [
        p
        for p in paths
        if p.count("/") == 1 and p.endswith("/SKILL.md") and not p.startswith(".") and not p.startswith("/")
    ]
    return sorted(set(nested) | set(top))[:MAX_SKILLS_PER_PLUGIN]

"""내 Claude 스킬 읽기(설계 4.2).

- 읽는 곳은 `~/.claude/skills/<이름>/`로 고정(`CLAUDE_CONFIG_DIR`가 있으면 그 아래 `skills/`). 디스크의 다른 곳은 보지 않는다.
- 심볼릭 링크는 따라가지 않는다(lstat, O_NOFOLLOW). 스킬 폴더의 realpath가 스킬 폴더 루트 안이어야 한다.
- 플러그인이 설치한 스킬(`~/.claude/plugins/...`)은 다루지 않는다.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from autoco_agent.core.skills import (
    FILE_LIMIT,
    MAX_FILES,
    PATH_DEPTH,
    SKILL_FILE,
    ParsedSkill,
    SkillError,
    SkillFile,
    Skipped,
    decode_text,
    describe,
    is_markdown,
    parse_skill,
    too_large,
)

NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
_NAME = re.compile(NAME_PATTERN)
MAX_ENTRIES = 500
MAX_LISTED = 200


class LocalSkillNotFound(Exception):
    pass


@dataclass(frozen=True)
class LocalSkill:
    name: str
    title: str
    description: str
    valid: bool


def skills_root() -> Path:
    config = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    base = Path(config).expanduser() if config else Path.home() / ".claude"
    return base / "skills"


def _real_root() -> str | None:
    root = os.path.realpath(skills_root())
    return root if os.path.isdir(root) else None


def _skill_dir(root: str, name: str) -> str | None:
    """루트 바로 아래 진짜 폴더(링크 아님)이고 realpath가 루트 안일 때만."""
    if not _NAME.match(name):
        return None
    path = os.path.join(root, name)
    try:
        info = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISDIR(info.st_mode) or os.path.realpath(path) != path:
        return None
    return path if os.path.commonpath([root, path]) == root else None


def _read_regular(path: str) -> bytes:
    """링크면 열지 않는다(O_NOFOLLOW). 64KB를 넘으면 SKILL_TOO_LARGE."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError("not a regular file")
        if info.st_size > FILE_LIMIT:
            raise too_large("FILE_SIZE")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            return handle.read(FILE_LIMIT + 1)
    finally:
        os.close(fd)


def list_local() -> tuple[bool, list[LocalSkill]]:
    """(스킬 폴더가 있는지, 목록)."""
    root = _real_root()
    if root is None:
        return False, []
    items: list[LocalSkill] = []
    with os.scandir(root) as entries:
        names = sorted(e.name for e in entries)[:MAX_ENTRIES]
    for name in names:
        folder = _skill_dir(root, name)
        if folder is None:
            continue
        item = _describe_local(folder, name)
        if item is not None:
            items.append(item)
        if len(items) >= MAX_LISTED:
            break
    return True, items


def _describe_local(folder: str, name: str) -> LocalSkill | None:
    try:
        raw = _read_regular(os.path.join(folder, SKILL_FILE))
    except (OSError, SkillError):
        return None
    try:
        title, description = describe(decode_text(raw), name)
    except SkillError:
        return LocalSkill(name, name, "", valid=False)
    return LocalSkill(name, title, description, valid=True)


def read_local(name: str) -> ParsedSkill:
    root = _real_root()
    folder = _skill_dir(root, name) if root else None
    if folder is None:
        raise LocalSkillNotFound()
    files: list[SkillFile] = []
    skipped: list[Skipped] = []
    _walk(folder, "", files, skipped, [0])
    if not any(f.path == SKILL_FILE for f in files):
        raise LocalSkillNotFound()
    return parse_skill(files, name, skipped)


def _walk(folder: str, prefix: str, files: list[SkillFile], skipped: list[Skipped], seen: list[int]) -> None:
    with os.scandir(folder) as entries:
        ordered = sorted(entries, key=lambda e: e.name)
    for entry in ordered:
        seen[0] += 1
        if seen[0] > MAX_ENTRIES:
            raise too_large("FILE_COUNT")
        _visit(entry, prefix, files, skipped, seen)


def _visit(
    entry: os.DirEntry[str], prefix: str, files: list[SkillFile], skipped: list[Skipped], seen: list[int]
) -> None:
    relative = prefix + entry.name
    if entry.name.startswith("."):
        skipped.append(Skipped(relative, "HIDDEN"))
    elif entry.is_symlink():
        skipped.append(Skipped(relative, "NOT_REGULAR"))
    elif entry.is_dir(follow_symlinks=False):
        if relative.count("/") + 1 >= PATH_DEPTH:
            skipped.append(Skipped(relative, "TOO_DEEP"))
        else:
            _walk(entry.path, relative + "/", files, skipped, seen)
    elif not entry.is_file(follow_symlinks=False):
        skipped.append(Skipped(relative, "NOT_REGULAR"))
    elif not is_markdown(relative):
        skipped.append(Skipped(relative, "NOT_MARKDOWN"))
    else:
        if len(files) >= MAX_FILES:
            raise too_large("FILE_COUNT")
        try:
            raw = _read_regular(entry.path)
        except OSError:
            skipped.append(Skipped(relative, "NOT_REGULAR"))
            return
        files.append(SkillFile(relative, decode_text(raw)))

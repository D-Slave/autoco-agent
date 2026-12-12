"""내 컴퓨터의 레포 폴더 읽기(설계 P4 4.2·4.3, 위협 7장).

- 그 폴더에서 git을 돌리지 않는다: `.git/config`·`.git/HEAD`를 파일로 읽어 레포의 git 설정·훅이 실행되지 않게 한다.
- 경로는 홈 폴더 아래만. 실제 경로로 바꾼 뒤 다시 확인하고(링크로 홈 밖에 나가지 않게), 데이터 폴더 안은 거부한다.
- 읽는 파일은 `.git` 안의 `config`·`HEAD`·`commondir`과 레포의 `.autoco-agent.yml`뿐이다. 링크인 파일은 읽지 않고 크기 상한을 둔다.
- 로컬 `.autoco-agent.yml`은 미리 보기 검사에만 쓴다. 실행은 언제나 기본 브랜치의 파일을 읽는다.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from autoco_agent.nodes.checks_config import FILE_NAME, MAX_BYTES, ChecksConfigError, parse_config
from autoco_agent.nodes.common import valid_repo

MAX_GIT_FILE = 64 * 1024
MAX_HEAD = 1024
MAX_FOLDERS = 500
DETAIL_LIMIT = 300

LocalErrorCode = Literal[
    "PATH_NOT_ALLOWED", "PATH_NOT_FOUND", "FOLDER_UNREADABLE", "NOT_GIT_REPO", "NOT_GITHUB_REPO"
]


class LocalRepoError(Exception):
    def __init__(self, code: LocalErrorCode) -> None:
        super().__init__(code)
        self.code: LocalErrorCode = code


@dataclass(frozen=True)
class LocalRepo:
    path: Path
    repo: str
    branch: str | None


# 경로 ----------------------------------------------------------------------------------------
def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def allowed_folder(raw: str, home: Path, data_dir: Path, *, allow_home: bool = False) -> Path:
    """화면에서 넘긴 경로를 실제 폴더 경로로. 규칙에 맞지 않으면 `LocalRepoError`."""
    text = raw.strip()
    if not text or "\x00" in text or len(text) > 4096:
        raise LocalRepoError("PATH_NOT_ALLOWED")
    path = Path(text).expanduser()
    if not path.is_absolute():
        raise LocalRepoError("PATH_NOT_ALLOWED")
    homes = {Path(os.path.normpath(home.absolute())), home.resolve()}
    datas = {Path(os.path.normpath(data_dir.absolute())), data_dir.resolve()}
    # 링크를 풀기 전과 뒤 모두 홈 아래여야 한다(홈 자체가 링크일 수 있어 두 모양 모두와 비교)
    for candidate in (Path(os.path.normpath(path)), path.resolve()):
        if not any(_inside(candidate, h) for h in homes) or any(_inside(candidate, d) for d in datas):
            raise LocalRepoError("PATH_NOT_ALLOWED")
        if candidate in homes and not allow_home:
            raise LocalRepoError("PATH_NOT_ALLOWED")
    real = path.resolve()
    if not real.is_dir():
        raise LocalRepoError("PATH_NOT_FOUND")
    return real


def _read_small(path: Path, limit: int) -> bytes | None:
    """링크가 아닌 보통 파일만, 상한까지. 없거나 링크·너무 크면 None."""
    try:
        info = path.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        return None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    with os.fdopen(fd, "rb") as handle:
        data = handle.read(limit + 1)
    return data if len(data) <= limit else None


# .git 읽기 -----------------------------------------------------------------------------------
def git_dirs(folder: Path, home: Path, data_dir: Path) -> tuple[Path, Path]:
    """(작업 트리의 git 폴더, 설정이 있는 공용 git 폴더). worktree는 `.git` 파일의 `gitdir:`과 `commondir`을 따른다."""
    dot_git = folder / ".git"
    try:
        info = dot_git.lstat()
    except OSError:
        raise LocalRepoError("NOT_GIT_REPO") from None
    if stat.S_ISDIR(info.st_mode):
        git_dir = dot_git
    elif stat.S_ISREG(info.st_mode):
        raw = _read_small(dot_git, MAX_HEAD)
        line = raw.decode("utf-8", "replace").strip() if raw else ""
        if not line.startswith("gitdir:"):
            raise LocalRepoError("NOT_GIT_REPO")
        git_dir = (folder / line.removeprefix("gitdir:").strip()).resolve()
    else:
        raise LocalRepoError("NOT_GIT_REPO")
    common = git_dir
    raw_common = _read_small(git_dir / "commondir", MAX_HEAD)
    if raw_common:
        common = (git_dir / raw_common.decode("utf-8", "replace").strip()).resolve()
    home_real, data_real = home.resolve(), data_dir.resolve()
    for found in (git_dir.resolve(), common.resolve()):
        if not _inside(found, home_real) or _inside(found, data_real) or not found.is_dir():
            raise LocalRepoError("NOT_GIT_REPO")
    return git_dir, common


_SECTION = re.compile(r'^\[\s*([A-Za-z0-9.-]+)(?:\s+"((?:[^"\\]|\\.)*)")?\s*\]')
_ENTRY = re.compile(r"^([A-Za-z][A-Za-z0-9-]*)\s*(?:=\s*(.*))?$")


def _value(raw: str) -> str:
    """git 설정 값 한 줄: 따옴표를 벗기고 따옴표 밖의 `#`·`;` 주석을 뗀다."""
    out: list[str] = []
    quoted = False
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch == "\\" and i + 1 < len(raw):
            out.append(raw[i + 1])
            i += 2
            continue
        if ch == '"':
            quoted = not quoted
        elif ch in "#;" and not quoted:
            break
        else:
            out.append(ch)
        i += 1
    return "".join(out).strip()


def origin_url(config: str) -> str | None:
    """`[remote "origin"]`의 첫 `url`. 없으면 None."""
    in_origin = False
    for line in config.splitlines():
        stripped = line.strip()
        if not stripped or stripped[0] in "#;":
            continue
        section = _SECTION.match(stripped)
        if section:
            in_origin = section.group(1).lower() == "remote" and section.group(2) == "origin"
            stripped = stripped[section.end() :].strip()
            if not stripped:
                continue
        if not in_origin:
            continue
        entry = _ENTRY.match(stripped)
        if entry and entry.group(1).lower() == "url" and entry.group(2) is not None:
            return _value(entry.group(2)) or None
    return None


def _owner_name(path: str) -> str | None:
    rest = path.strip("/")
    if rest.endswith(".git"):
        rest = rest[: -len(".git")]
    return rest if valid_repo(rest) else None


def repo_from_url(url: str, github_url: str) -> str | None:
    """설정한 GitHub(`github_url`)의 레포 주소면 `owner/name`, 아니면 None.

    받는 모양: `https://host/owner/name(.git)`, `ssh://user@host(:port)/owner/name(.git)`, `user@host:owner/name(.git)`.
    `github_url`이 `file://` 폴더(시험)면 그 폴더 아래 `owner/name(.git)`.
    """
    base = urlsplit(github_url)
    url = url.strip()
    if base.scheme == "file":
        prefix = github_url.rstrip("/") + "/"
        return _owner_name(url[len(prefix) :]) if url.startswith(prefix) else None
    host = (base.hostname or "").lower()
    if not host:
        return None
    scp = re.match(r"^[A-Za-z0-9._-]+@([A-Za-z0-9.-]+):(?!//)(.+)$", url)
    if scp:
        return _owner_name(scp.group(2)) if scp.group(1).lower() == host else None
    parsed = urlsplit(url)
    if parsed.scheme not in ("https", "ssh") or (parsed.hostname or "").lower() != host:
        return None
    if parsed.scheme == "https" and parsed.port not in (None, base.port, 443):
        return None
    if parsed.query or parsed.fragment:
        return None
    return _owner_name(parsed.path)


def current_branch(head: str) -> str | None:
    line = head.strip()
    if line.startswith("ref: refs/heads/"):
        branch = line.removeprefix("ref: refs/heads/").strip()
        return branch or None
    return None  # 떨어진 HEAD(커밋에 바로)


def inspect_folder(raw_path: str, home: Path, data_dir: Path, github_url: str) -> LocalRepo:
    """경로 → 실제 폴더, `owner/name`, 현재 브랜치. git은 돌리지 않는다."""
    folder = allowed_folder(raw_path, home, data_dir)
    git_dir, common = git_dirs(folder, home, data_dir)
    config = _read_small(common / "config", MAX_GIT_FILE)
    if config is None:
        raise LocalRepoError("NOT_GIT_REPO")
    url = origin_url(config.decode("utf-8", "replace"))
    repo = repo_from_url(url, github_url) if url else None
    if repo is None:
        raise LocalRepoError("NOT_GITHUB_REPO")
    head = _read_small(git_dir / "HEAD", MAX_HEAD)
    branch = current_branch(head.decode("utf-8", "replace")) if head else None
    return LocalRepo(path=folder, repo=repo, branch=branch)


# 폴더 고르기 --------------------------------------------------------------------------------
def list_folders(raw_path: str | None, home: Path, data_dir: Path) -> dict[str, Any]:
    """홈 아래 폴더 한 단계(이름만, 숨김·링크·데이터 폴더 제외, 이름 순 `MAX_FOLDERS`개까지). git 레포 폴더는 표시."""
    folder = allowed_folder(raw_path or str(home), home, data_dir, allow_home=True)
    home_real, data_real = home.resolve(), data_dir.resolve()
    try:
        entries = list(os.scandir(folder))
    except OSError:
        raise LocalRepoError("FOLDER_UNREADABLE") from None
    found: list[tuple[str, Path]] = []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        path = Path(entry.path)
        if _inside(path, data_real):
            continue
        found.append((entry.name, path))
    found.sort(key=lambda item: (item[0].lower(), item[0]))
    folders = [
        {"name": name, "path": str(path), "isRepo": os.path.lexists(path / ".git")}
        for name, path in found[:MAX_FOLDERS]
    ]
    parent = None if folder == home_real else str(folder.parent)
    return {
        "path": str(folder),
        "home": str(home_real),
        "parent": parent,
        "isRepo": os.path.lexists(folder / ".git"),
        "folders": folders,
        "truncated": len(found) > MAX_FOLDERS,
    }


# 로컬 검사 설정 -----------------------------------------------------------------------------
LocalConfigState = Literal["same", "differs", "localOnly", "missing", "invalid", "unreadable"]

LOCAL_CONFIG_TEXT: dict[str, str] = {
    "same": "기본 브랜치의 파일과 같습니다",
    "differs": "로컬 파일이 기본 브랜치와 다릅니다. 실행은 기본 브랜치의 파일을 씁니다(push하세요)",
    "localOnly": "로컬에만 있습니다. 실행은 기본 브랜치의 파일을 씁니다(push하세요)",
    "missing": f"로컬 폴더에 {FILE_NAME}가 없습니다",
    "unreadable": "로컬 폴더를 읽을 수 없습니다",
}


def local_config_check(folder: Path | None, remote: bytes | None) -> dict[str, Any]:
    """로컬 `.autoco-agent.yml` 줄(설계 P4 4.3). 같음은 통과, 모양 오류는 실패, 나머지는 알림(passed null)."""

    def check(state: LocalConfigState, passed: bool | None, detail: str) -> dict[str, Any]:
        return {"key": "localChecksConfig", "passed": passed, "detail": detail[:DETAIL_LIMIT], "state": state}

    if folder is None or not folder.is_dir():
        return check("unreadable", None, LOCAL_CONFIG_TEXT["unreadable"])
    path = folder / FILE_NAME
    if not os.path.lexists(path):
        return check("missing", None, LOCAL_CONFIG_TEXT["missing"])
    raw = _read_small(path, MAX_BYTES)
    if raw is None:
        return check("invalid", False, f"{FILE_NAME}가 링크이거나 {MAX_BYTES // 1024}KB보다 큽니다")
    try:
        parse_config(raw)
    except ChecksConfigError as error:
        return check("invalid", False, str(error))
    if remote is None:
        return check("localOnly", None, LOCAL_CONFIG_TEXT["localOnly"])
    if raw.replace(b"\r\n", b"\n") == remote.replace(b"\r\n", b"\n"):
        return check("same", True, LOCAL_CONFIG_TEXT["same"])
    return check("differs", None, LOCAL_CONFIG_TEXT["differs"])

"""데이터 폴더(권한 700)와 열쇠 파일(600).

열쇠는 처음 한 번 만들고 서버를 다시 띄워도 바꾸지 않는다(`--reset-key`로만 바꾼다).
"""

from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path

from autoco_agent.config import Settings

KEY_BYTES = 32
DIR_MODE = 0o700
FILE_MODE = 0o600
# 프로세스가 새로 만드는 파일·폴더를 나만 읽게(600·700). SQLite의 `data.db-wal`·`data.db-shm`, 로그, 작업 폴더도 포함
PRIVATE_UMASK = 0o077
# 데이터 폴더 바로 아래의 DB 파일들(옛 버전이 0644로 만들었을 수 있다)
DB_SUFFIXES = ("", "-wal", "-shm", "-journal")


class DataDirError(Exception):
    pass


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise DataDirError("data folder entry is not a real directory")
    if info.st_uid != os.getuid():
        raise DataDirError("data folder is owned by another user")
    if stat.S_IMODE(info.st_mode) != DIR_MODE:
        path.chmod(DIR_MODE)


def apply_private_umask() -> int:
    """이 프로세스의 umask를 077로 바꾸고 이전 값을 돌려준다(서버·명령줄 시작 때)."""
    return os.umask(PRIVATE_UMASK)


def ensure_data_dir(settings: Settings) -> None:
    for path in (settings.data_dir, settings.runs_dir, settings.logs_dir):
        _ensure_private_dir(path)
    for suffix in DB_SUFFIXES:
        db_file = settings.db_path.with_name(settings.db_path.name + suffix)
        try:
            info = db_file.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) != FILE_MODE:
            db_file.chmod(FILE_MODE)


def _write_key(path: Path) -> str:
    key = secrets.token_urlsafe(KEY_BYTES)
    tmp = path.with_name(".key.tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, FILE_MODE)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(key + "\n")
    tmp.replace(path)
    return key


def read_key(settings: Settings) -> str | None:
    path = settings.key_path
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise DataDirError("key file is not a regular file")
    if stat.S_IMODE(info.st_mode) != FILE_MODE:
        path.chmod(FILE_MODE)
    key = path.read_text(encoding="ascii").strip()
    return key or None


def ensure_key(settings: Settings, reset: bool = False) -> str:
    ensure_data_dir(settings)
    if not reset:
        existing = read_key(settings)
        if existing:
            return existing
    return _write_key(settings.key_path)

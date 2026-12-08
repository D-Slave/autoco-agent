"""Slack 웹훅 주소 읽기(P2 설계 3.4). 주소는 비밀값이라 DB·화면·로그에 넣지 않는다.

넣는 곳은 둘이고 앞의 것이 이긴다.
1. 서버를 띄운 셸의 환경변수 `AUTOCO_AGENT_SLACK_WEBHOOK_URL`.
2. 데이터 폴더의 `env` 파일. 서버가 `KEY=VALUE` 줄을 직접 읽는다(셸로 실행하지 않는다).
   600보다 넓은 권한·남의 파일·링크·64KB 넘는 파일은 읽지 않는다. 보낼 때마다 다시 읽는다.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

SLACK_ENV = "AUTOCO_AGENT_SLACK_WEBHOOK_URL"
SLACK_PREFIX = "https://hooks.slack.com/services/"
ENV_FILE_NAME = "env"
ENV_FILE_LIMIT = 64 * 1024

Source = Literal["env", "file"]
Problem = Literal["missing", "bad_url", "bad_permissions", "not_owner", "symlink", "too_large"]


@dataclass(frozen=True)
class SlackConfig:
    url: str | None
    source: Source | None
    problem: Problem | None

    @property
    def suffix(self) -> str | None:
        return self.url[-4:] if self.url else None


def valid_slack_url(url: str) -> bool:
    """`https://hooks.slack.com/services/…`만(사용자 정보·포트·다른 호스트·공백 없음)."""
    if not url.startswith(SLACK_PREFIX) or len(url) > 500 or any(c.isspace() for c in url):
        return False
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and parts.netloc == "hooks.slack.com"
        and len(parts.path) > len("/services/")
        and not parts.query
        and not parts.fragment
    )


def parse_env_file(text: str) -> dict[str, str]:
    """`KEY=VALUE` 줄. `#` 주석·빈 줄 무시, 앞의 `export `는 벗기고, 값 앞뒤의 같은 따옴표 한 쌍을 벗긴다. 뒤의 줄이 이긴다."""
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export ") :].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def env_file_path(data_dir: Path) -> Path:
    return data_dir / ENV_FILE_NAME


def _problem_of(info: os.stat_result) -> Problem | None:
    if stat.S_ISLNK(info.st_mode):
        return "symlink"
    if not stat.S_ISREG(info.st_mode):
        return "bad_permissions"
    if info.st_uid != os.getuid():
        return "not_owner"
    if info.st_mode & 0o077:
        return "bad_permissions"
    if info.st_size > ENV_FILE_LIMIT:
        return "too_large"
    return None


def _read_file(path: Path) -> tuple[str | None, Problem | None]:
    try:
        problem = _problem_of(path.lstat())
    except FileNotFoundError:
        return None, "missing"
    except OSError:
        return None, "bad_permissions"
    if problem is not None:
        return None, problem
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None, "symlink"
    with os.fdopen(fd, "rb") as handle:
        # 확인과 열기 사이에 바뀌었어도 연 파일 자체를 다시 본다
        problem = _problem_of(os.fstat(handle.fileno()))
        data = b"" if problem else handle.read(ENV_FILE_LIMIT + 1)
    if problem is not None:
        return None, problem
    if len(data) > ENV_FILE_LIMIT:
        return None, "too_large"
    return data.decode("utf-8", "replace"), None


def slack_config(data_dir: Path, environ: Mapping[str, str] | None = None) -> SlackConfig:
    env = (os.environ if environ is None else environ).get(SLACK_ENV, "").strip()
    if env:
        return SlackConfig(env, "env", None) if valid_slack_url(env) else SlackConfig(None, "env", "bad_url")
    text, problem = _read_file(env_file_path(data_dir))
    if text is None:
        return SlackConfig(None, None if problem == "missing" else "file", problem)
    value = parse_env_file(text).get(SLACK_ENV, "").strip()
    if not value:
        return SlackConfig(None, None, "missing")
    if not valid_slack_url(value):
        return SlackConfig(None, "file", "bad_url")
    return SlackConfig(value, "file", None)

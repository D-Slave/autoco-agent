"""앱에 저장한 레포 검사 설정(설계 `docs/specs/2026-12-14-app-checks-config.md`).

- 레포에 `.autoco-agent.yml`을 커밋하지 않아도 검사 실행 노드가 돌 수 있게, 같은 형식의 설정을 앱 데이터 폴더
  `checks/<owner>/<name>.yml`(소문자)에 둔다. 레포 파일이 있으면 그쪽이 먼저다.
- 앱 데이터 폴더는 실행 작업 폴더 밖이라, 샌드박스에서 도는 구현·검사 단계가 이 파일을 바꿀 수 없다.
- 저장할 때 형식을 검사한다(검사 노드와 같은 `parse_config`). 파일은 0600.
- `suggest`: 레포의 `package.json` 스크립트와 잠금 파일로 고칠 수 있는 초안을 만든다(저장은 사람이).
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from autoco_agent.config import Settings
from autoco_agent.nodes.checks_config import MAX_BYTES, ChecksConfig, ChecksConfigError, parse_config
from autoco_agent.nodes.common import valid_repo

DIR_NAME = "checks"
SCRIPT_NAME = re.compile(r"^[A-Za-z0-9:._-]{1,60}$")
# 검사로 돌릴 만한 스크립트(이 순서로)
CHECK_SCRIPTS = ("lint", "typecheck", "type-check", "tsc", "test", "build")
LOCKS = (
    ("pnpm-lock.yaml", "pnpm install --frozen-lockfile", "registry.npmjs.org", "pnpm"),
    ("yarn.lock", "yarn install --frozen-lockfile", "registry.yarnpkg.com", "yarn"),
    ("package-lock.json", "npm ci", "registry.npmjs.org", "npm"),
)


def config_path(settings: Settings, repo: str) -> Path:
    if not valid_repo(repo):
        raise ChecksConfigError("레포 이름이 올바르지 않습니다")
    owner, name = repo.lower().split("/", 1)
    return settings.data_dir / DIR_NAME / owner / f"{name}.yml"


def read_config(settings: Settings, repo: str) -> bytes | None:
    """저장한 설정 내용. 없으면 None. 너무 크면 ChecksConfigError(검사 노드가 형식 오류로 알린다)."""
    path = config_path(settings, repo)
    if not path.is_file() or path.is_symlink():
        return None
    data = path.read_bytes()
    if len(data) > MAX_BYTES:
        raise ChecksConfigError(f"앱에 저장한 검사 설정이 {MAX_BYTES // 1024}KB보다 큽니다")
    return data


def write_config(settings: Settings, repo: str, text: str) -> ChecksConfig:
    """형식이 맞으면 저장한다(틀리면 ChecksConfigError, 아무것도 쓰지 않음)."""
    data = text.encode("utf-8")
    config = parse_config(data)
    path = config_path(settings, repo)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_suffix(".yml.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.replace(temp, path)
    return config


def has_config(settings: Settings, repo: str) -> bool:
    try:
        path = config_path(settings, repo)
    except ChecksConfigError:
        return False
    return path.is_file() and not path.is_symlink()


def delete_config(settings: Settings, repo: str) -> bool:
    path = config_path(settings, repo)
    if not path.is_file():
        return False
    path.unlink()
    return True


def summary(config: ChecksConfig) -> str:
    return f"setup {len(config.setup)}개, checks {len(config.checks)}개"


def suggest(package_json: bytes | None, files: set[str]) -> str | None:
    """`package.json`의 스크립트로 초안. 쓸 스크립트가 없으면 None."""
    if package_json is None:
        return None
    try:
        package: Any = json.loads(package_json.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    scripts = package.get("scripts") if isinstance(package, dict) else None
    if not isinstance(scripts, dict):
        return None
    found = [name for name in CHECK_SCRIPTS if isinstance(scripts.get(name), str) and SCRIPT_NAME.match(name)]
    if not found:
        return None
    install, host, tool = next(
        ((cmd, host, tool) for lock, cmd, host, tool in LOCKS if lock in files),
        ("npm install", "registry.npmjs.org", "npm"),
    )
    lines = [
        "# 앱에 저장하는 검사 설정(형식은 레포의 .autoco-agent.yml과 같다). 레포에 그 파일이 있으면 그쪽을 쓴다.",
        "version: 1",
        "setup:",
        "  - name: 의존성 설치",
        f"    run: {install}",
        "    timeoutMinutes: 15",
        "    network:",
        f"      - {host}",
        "checks:",
    ]
    for name in found:
        lines += [f"  - name: {name}", f"    run: {tool} run {name}"]
    return "\n".join(lines) + "\n"

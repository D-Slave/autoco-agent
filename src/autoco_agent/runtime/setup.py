"""시작하기(P2 설계 4장, API 3장): 환경 점검 결과를 처음 쓰는 사람 순서로 다시 묶고, 레포를 미리 점검한다.

- `fix`는 사용자가 터미널에서 칠 명령이다. 화면·서버는 실행하지 않는다.
- git 사용자 이름·이메일은 있는지만 본다(값은 읽어 보이지 않는다).
- 레포 미리 점검은 gh로 API만 읽는다(복제 없음). 점검한 레포는 등록한 레포 표(`repos`, 설계 P4 4.1)에 결과와 함께 남긴다.
"""

from __future__ import annotations

import base64
import binascii
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import quote

from sqlalchemy import Engine

from autoco_agent.config import Settings
from autoco_agent.core.errors import StepErrorCode
from autoco_agent.db import triggers
from autoco_agent.nodes.checks_config import FILE_NAME, MAX_BYTES, ChecksConfigError, parse_config
from autoco_agent.runtime.environment import ToolCheck, _run, install_hint
from autoco_agent.runtime.github_api import GitHubApiError, repo_path, with_query
from autoco_agent.runtime.local_repo import local_config_check
from autoco_agent.runtime.poller import label_params
from autoco_agent.runtime.runners import RUNNERS, RunnerSpec

Status = Literal["ok", "action", "optional"]
DETAIL_LIMIT = 300
PERMISSION_ORDER = ("admin", "maintain", "push", "triage", "pull")
PERMISSION_NAMES = {
    "admin": "admin",
    "maintain": "maintain",
    "push": "write",
    "triage": "triage",
    "pull": "read",
}
NO_LABEL_TRIGGER = "흐름에 라벨 트리거가 없으면 보지 않습니다"
SKIPPED = "레포를 읽지 못해 보지 않았습니다"


@dataclass(frozen=True)
class GitIdentity:
    name: bool
    email: bool


class Getter(Protocol):
    async def get(self, path: str) -> Any: ...


def _item(
    key: str, status: Status, title: str, detail: str | None = None, fix: str | None = None
) -> dict[str, Any]:
    return {"key": key, "status": status, "title": title, "detail": detail, "fix": fix}


def _tool(snapshot: dict[str, Any], name: str) -> dict[str, Any]:
    for tool in snapshot.get("tools", []):
        if tool.get("name") == name:
            return dict(tool)
    return {"installed": False}


def _linux() -> bool:
    return sys.platform.startswith("linux")


def runner_item(spec: RunnerSpec, tool: dict[str, Any]) -> dict[str, Any]:
    """실행기 하나(설계 P3 6장). 준비되지 않았으면 action(다른 실행기가 준비됐는지는 `runner_items`가 본다)."""
    title = f"{spec.title} 설치·로그인(실행기)"
    if not tool.get("installed"):
        return _item(spec.id, "action", title, spec.hint_missing, None)
    if tool.get("outdated"):
        return _item(spec.id, "action", title, tool.get("hint"), spec.fix_update)
    if tool.get("loggedIn") is False:
        return _item(spec.id, "action", title, "로그인돼 있지 않습니다", spec.fix_login)
    return _item(spec.id, "ok", title, tool.get("version"))


def runner_items(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """실행기마다 한 줄. 실행기는 하나 이상 준비되면 되니, 하나라도 됐으면 나머지는 선택으로 보인다(설계 P3 2장)."""
    items = [runner_item(spec, _tool(snapshot, spec.id)) for spec in RUNNERS.values()]
    ready = [spec.title for spec, item in zip(RUNNERS.values(), items, strict=True) if item["status"] == "ok"]
    if not ready:
        return items
    note = f"{'·'.join(ready)}를 쓸 수 있어 없어도 됩니다"
    return [
        item
        if item["status"] == "ok"
        else {**item, "status": "optional", "detail": f"{item['detail'] or ''} ({note})".strip()}
        for item in items
    ]


def gh_item(tool: dict[str, Any], host: str | None) -> dict[str, Any]:
    title = "GitHub CLI 설치·로그인"
    host_args = f" -h {host}" if host else ""
    if not tool.get("installed"):
        fix = "sudo apt install gh" if _linux() else "brew install gh"
        return _item("gh", "action", title, "gh CLI를 찾을 수 없습니다", fix)
    if tool.get("loggedIn") is False:
        return _item("gh", "action", title, "로그인돼 있지 않습니다", f"gh auth login{host_args}")
    scopes = tool.get("scopes")
    if scopes and "repo" not in scopes:
        return _item(
            "gh",
            "action",
            title,
            "토큰에 repo 범위가 없습니다(PR·이슈를 쓸 수 없음)",
            f"gh auth refresh{host_args} -s repo",
        )
    return _item("gh", "ok", title, tool.get("version"))


def sandbox_item(sandbox: dict[str, Any]) -> dict[str, Any]:
    title = "샌드박스"
    if sandbox.get("available"):
        detail = " ".join(str(part) for part in (sandbox.get("kind"), sandbox.get("version")) if part)
        return _item("sandbox", "ok", title, detail or None)
    fix: str | None = "sudo apt install bubblewrap" if _linux() and not sandbox.get("kind") else None
    return _item("sandbox", "action", title, sandbox.get("hint"), fix)


def git_item(tool: dict[str, Any], identity: GitIdentity | None) -> dict[str, Any]:
    title = "git 사용자 이름·이메일"
    if not tool.get("installed"):
        install = "sudo apt install git" if _linux() else "xcode-select --install"
        return _item("gitIdentity", "action", title, install_hint("git"), install)
    if identity is not None and identity.name and identity.email:
        return _item("gitIdentity", "ok", title, "설정됨")
    missing = (
        []
        if identity is None
        else [k for k, v in (("user.name", identity.name), ("user.email", identity.email)) if not v]
    )
    examples = {"user.name": "내 이름", "user.email": "me@example.com"}
    commands = "\n".join(f'git config --global {key} "{examples[key]}"' for key in missing)
    return _item(
        "gitIdentity",
        "optional",
        title,
        "설정하지 않으면 설계 PR 커밋 작성자가 autoco-agent로 남습니다",
        commands or None,
    )


def repo_item(checked: list[str]) -> dict[str, Any]:
    title = "레포 미리 점검"
    if checked:
        return _item("repoCheck", "ok", title, checked[-1])
    return _item("repoCheck", "action", title, "흐름을 돌릴 레포를 한 번 점검하세요")


def notifications_item(desktop: str | None, desktop_on: bool, slack: bool, slack_on: bool) -> dict[str, Any]:
    title = "알림(선택)"
    ways = [
        name
        for name, ok in ((desktop or "데스크톱", bool(desktop) and desktop_on), ("Slack", slack and slack_on))
        if ok
    ]
    if ways:
        return _item("notifications", "ok", title, ", ".join(ways))
    return _item(
        "notifications", "optional", title, "승인 대기·실행 끝을 알림으로 받을 수 있습니다(알림 화면)"
    )


def setup_report(
    settings: Settings,
    snapshot: dict[str, Any],
    identity: GitIdentity | None,
    checked: list[str],
    notifications: dict[str, Any],
) -> dict[str, Any]:
    items = [
        *runner_items(snapshot),
        gh_item(_tool(snapshot, "gh"), settings.github_host),
        sandbox_item(snapshot.get("sandbox") or {}),
        git_item(_tool(snapshot, "git"), identity),
        repo_item(checked),
        notifications_item(**notifications),
    ]
    done = all(item["status"] == "ok" for item in items if item["status"] != "optional")
    return {"items": items, "done": done}


async def git_identity(settings: Settings) -> GitIdentity | None:
    """`git config --get user.name·user.email`이 있는지(값은 버린다). git이 없거나 시간이 넘으면 None."""
    tool = ToolCheck("git", settings.git_command, True, None, "", None)
    found: list[bool] = []
    for key in ("user.name", "user.email"):
        code, output = await _run(settings.git_command, ["config", "--get", key], settings, tool)
        if code in (124, 127):
            return None
        found.append(code == 0 and bool(output.strip()))
    return GitIdentity(name=found[0], email=found[1])


def _check(key: str, passed: bool | None, detail: str | None = None) -> dict[str, Any]:
    return {"key": key, "passed": passed, "detail": detail[:DETAIL_LIMIT] if detail else detail}


def _permission(info: dict[str, Any]) -> str | None:
    permissions = info.get("permissions")
    if not isinstance(permissions, dict):
        return None
    for key in PERMISSION_ORDER:
        if permissions.get(key) is True:
            return PERMISSION_NAMES[key]
    return None


def label_names(db: Engine, repo: str) -> list[str]:
    """켜진 흐름 중 이 레포를 보는 라벨 트리거의 라벨(겹침 없이, 순서 유지)."""
    labels: list[str] = []
    for row in triggers.active_flows(db):
        params = label_params(row)
        if params is not None and params.repo.lower() == repo.lower() and params.label not in labels:
            labels.append(params.label)
    return labels


async def _config_check(
    api: Getter, repo: str, branch: str
) -> tuple[dict[str, Any], list[str], bytes | None]:
    """(검사 줄, setup이 여는 호스트, 기본 브랜치의 파일 내용(없거나 읽지 못하면 None))."""
    code_missing = StepErrorCode.CHECKS_NOT_CONFIGURED.value
    code_invalid = StepErrorCode.CHECKS_CONFIG_INVALID.value
    try:
        body = await api.get(with_query(repo_path(repo, "contents", FILE_NAME), ref=branch))
    except GitHubApiError as error:
        if error.kind == "not_found":
            return _check("checksConfig", False, code_missing), [], None
        raise
    if not isinstance(body, dict) or body.get("type") != "file":
        return _check("checksConfig", False, f"{code_invalid}: {FILE_NAME}가 파일이 아닙니다"), [], None
    size = body.get("size")
    if isinstance(size, int) and size > MAX_BYTES:
        return (
            _check("checksConfig", False, f"{code_invalid}: {FILE_NAME}가 {MAX_BYTES // 1024}KB보다 큽니다"),
            [],
            None,
        )
    if body.get("encoding") != "base64":
        return _check("checksConfig", False, f"{code_invalid}: {FILE_NAME}를 읽을 수 없습니다"), [], None
    try:
        raw = base64.b64decode(str(body.get("content", "")), validate=False)
    except binascii.Error:
        return _check("checksConfig", False, f"{code_invalid}: {FILE_NAME}를 읽을 수 없습니다"), [], None
    try:
        config = parse_config(raw)
    except ChecksConfigError as error:
        return _check("checksConfig", False, f"{code_invalid}: {error}"), [], raw
    hosts = sorted({host for step in config.setup for host in step.network})
    summary = f"setup {len(config.setup)}개, checks {len(config.checks)}개"
    return _check("checksConfig", True, summary), hosts, raw


def _app_config_check(app_config: bytes) -> tuple[dict[str, Any], list[str]]:
    """레포에 파일이 없을 때 앱에 저장한 검사 설정으로 본 줄(설계 2026-12-14-app-checks-config)."""
    try:
        config = parse_config(app_config)
    except ChecksConfigError as error:
        code_invalid = StepErrorCode.CHECKS_CONFIG_INVALID.value
        return _check("checksConfig", False, f"{code_invalid}: 앱에 저장한 설정: {error}"), []
    hosts = sorted({host for step in config.setup for host in step.network})
    return _check(
        "checksConfig", True, f"앱에 저장한 설정: setup {len(config.setup)}개, checks {len(config.checks)}개"
    ), hosts


async def _label_check(api: Getter, repo: str, labels: list[str]) -> dict[str, Any]:
    if not labels:
        return _check("label", None, NO_LABEL_TRIGGER)
    missing: list[str] = []
    for label in labels:
        try:
            # 라벨에 /가 있을 수 있어 조각 전체를 인코딩한다
            await api.get(f"{repo_path(repo, 'labels')}/{quote(label, safe='')}")
        except GitHubApiError as error:
            if error.kind != "not_found":
                raise
            missing.append(label)
    if missing:
        return _check("label", False, "레포에 없는 라벨: " + ", ".join(missing))
    return _check("label", True, ", ".join(labels))


async def repo_check(
    api: Getter,
    repo: str,
    labels: list[str],
    local_folder: Path | None = None,
    local: bool = False,
    app_config: bytes | None = None,
) -> dict[str, Any]:
    """레포 미리 점검. 레포가 없으면 나머지는 `passed: null`. gh가 없거나 실패하면 `GitHubApiError`를 그대로 올린다.

    `local`이면(로컬 폴더를 등록한 레포) 로컬 `.autoco-agent.yml` 줄을 덧붙인다(설계 P4 4.3). 미리 보기라 `passed`에 넣지 않는다.
    """
    try:
        info = await api.get(repo_path(repo))
    except GitHubApiError as error:
        if error.kind != "not_found":
            raise
        info = None
    if not isinstance(info, dict):
        skipped = [_check(key, None, SKIPPED) for key in ("push", "defaultBranch", "checksConfig", "label")]
        return {
            "repo": repo,
            "checks": [_check("exists", False), *skipped],
            "setupHosts": [],
            "passed": False,
        }
    name = info.get("full_name") if isinstance(info.get("full_name"), str) else repo
    permission = _permission(info)
    branch = info.get("default_branch") if isinstance(info.get("default_branch"), str) else None
    checks = [
        _check("exists", True, None),
        _check("push", permission in ("admin", "maintain", "write"), permission),
        _check("defaultBranch", branch is not None, branch),
    ]
    hosts: list[str] = []
    remote: bytes | None = None
    if branch is None:
        checks.append(_check("checksConfig", None, SKIPPED))
    else:
        config, hosts, remote = await _config_check(api, repo, branch)
        if (
            remote is None
            and app_config is not None
            and config["detail"] == StepErrorCode.CHECKS_NOT_CONFIGURED.value
        ):
            config, hosts = _app_config_check(app_config)
        checks.append(config)
    checks.append(await _label_check(api, repo, labels))
    passed = all(
        check["passed"] is not False and (check["key"] == "label" or check["passed"]) for check in checks
    )
    if local:
        if branch is None:
            checks.append({**_check("localChecksConfig", None, SKIPPED), "state": "skipped"})
        else:
            checks.append(local_config_check(local_folder, remote))
    return {"repo": name, "checks": checks, "setupHosts": hosts, "passed": passed}

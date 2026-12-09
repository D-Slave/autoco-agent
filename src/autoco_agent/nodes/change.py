"""`change`·`feedback` 포트 값과 구현 결과 모으기(설계 P1 2장·5.1).

- 모델은 샌드박스 안에서 작업 폴더 파일만 고친다(`.git`은 샌드박스가 쓰기를 막는다). 커밋은 작업자가 샌드박스 밖에서,
  훅을 끈 git으로 한다(`GitHub.git`).
- 바뀐 파일을 보고 민감 경로(`.github/` 등)·심볼릭 링크·실행 권한을 표시하고, 크기 상한을 넘으면 실패시킨다.
- 커밋·push 전에 더한 줄에서 비밀값(이 실행의 gh 토큰, 토큰·키 모양)을 찾으면 실패시킨다(`SECRET_IN_CHANGE`).
  모델 CLI는 샌드박스 안에서도 키체인을 읽을 수 있어서, 조종당한 모델이 토큰을 파일에 적어 올리는 길을 여기서 막는다.
- 되돌림 지적은 신뢰하지 않는 글이다. 다음 모델 프롬프트에 넣을 때 태그로 감싸고 길이를 자른다.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.registry import Failed
from autoco_agent.nodes.common import tag
from autoco_agent.runtime.github import GitHub, GitHubError
from autoco_agent.runtime.scrub import find_secret_kinds

MAX_FILES = 200
MAX_CHANGED_LINES = 50_000
FEEDBACK_ITEMS = 50
FEEDBACK_ITEM_BYTES = 2_000
FEEDBACK_TOTAL_BYTES = 32_000
IDENTITY = ["-c", "user.name=autoco-agent", "-c", "user.email=autoco-agent@users.noreply.github.com"]
SENSITIVE_PREFIXES = (".github/", ".claude/")
SENSITIVE_FILES = frozenset(
    {".autoco-agent.yml", "CODEOWNERS", "CLAUDE.md", "AGENTS.md", ".mcp.json", ".gitmodules"}
)
SECRET_REPORT_LIMIT = 20
MODE_SYMLINK = "120000"
MODE_EXECUTABLE = "100755"


class ChangedFile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    path: str
    added: int = 0
    removed: int = 0
    status: Literal["added", "modified", "deleted", "renamed"] = "modified"


class CheckResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    phase: Literal["setup", "check"] = "check"
    passed: bool
    exitCode: int | None = None
    timedOut: bool = False
    durationMs: int = 0
    outputTail: str = ""


class ChecksValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    checkedSha: str
    passed: bool
    results: list[CheckResult] = Field(default_factory=list)


class ChangeValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    repo: str
    branch: str
    # PR을 올릴 기본 브랜치(복제 때 받은 값)
    baseBranch: str = ""
    baseSha: str = Field(pattern=r"^[0-9a-f]{40}$")
    headSha: str = Field(pattern=r"^[0-9a-f]{40}$")
    files: list[ChangedFile] = Field(default_factory=list)
    truncatedFiles: int = 0
    sensitive: bool = False
    sensitivePaths: list[str] = Field(default_factory=list)
    summary: str = ""
    checks: ChecksValue | None = None


class FeedbackItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    path: str | None = None
    line: int | None = None
    severity: Literal["blocker", "major", "minor"] | None = None
    # 글쓴이 GitHub 로그인(출처 github만)
    author: str | None = None
    text: str


class FeedbackValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    source: Literal["review", "checks", "human", "ci", "github"]
    summary: str = ""
    iteration: int = 0
    items: list[FeedbackItem] = Field(default_factory=list, max_length=FEEDBACK_ITEMS)


def _cut(text: str, limit: int) -> str:
    data = text.encode("utf-8")
    return text if len(data) <= limit else data[:limit].decode("utf-8", "ignore") + "…"


def make_feedback(
    source: str, summary: str, items: list[dict[str, Any]], iteration: int = 0
) -> dict[str, Any]:
    """길이를 자른 feedback 값(포트 출력용)."""
    kept: list[dict[str, Any]] = []
    total = 0
    for raw in items[:FEEDBACK_ITEMS]:
        text = _cut(str(raw.get("text") or ""), FEEDBACK_ITEM_BYTES)
        total += len(text.encode("utf-8"))
        if total > FEEDBACK_TOTAL_BYTES:
            break
        kept.append({**raw, "text": text})
    return FeedbackValue.model_validate(
        {
            "source": source,
            "summary": _cut(summary, FEEDBACK_ITEM_BYTES),
            "iteration": iteration,
            "items": kept,
        }
    ).model_dump(mode="json")


def feedback_prompt(feedback: FeedbackValue) -> str:
    """다음 모델에 넘길 지적(태그 안은 데이터)."""
    lines = [f"출처: {feedback.source}", f"요약: {feedback.summary}"]
    for item in feedback.items:
        where = f"{item.path}:{item.line}" if item.path and item.line else (item.path or "")
        level = f"[{item.severity}] " if item.severity else ""
        who = f"({item.author}) " if item.author else ""
        lines.append(f"- {level}{where} {who}{item.text}".rstrip())
    return tag("feedback", "\n".join(lines))


def is_sensitive(path: str) -> bool:
    return path in SENSITIVE_FILES or path.startswith(SENSITIVE_PREFIXES) or path.endswith("/CODEOWNERS")


def branch_name(run_id: str, run_inputs: dict[str, Any]) -> str:
    issue = run_inputs.get("issue")
    return (
        f"autoco-agent/issue-{issue}-{run_id[:8]}"
        if isinstance(issue, int)
        else f"autoco-agent/run-{run_id[:8]}"
    )


def _split_z(text: str) -> list[str]:
    return [part for part in text.split("\0") if part]


def _parse_raw(out: str) -> list[tuple[str, str, str]]:
    """`git diff --raw -z` → (새 모드, 상태 글자, 경로)."""
    parts = _split_z(out)
    entries: list[tuple[str, str, str]] = []
    for index in range(0, len(parts) - 1, 2):
        meta = parts[index].lstrip(":").split()
        if len(meta) >= 5:
            entries.append((meta[1], meta[4], parts[index + 1]))
    return entries


def _secrets_in_diff(diff: str, known: Iterable[str]) -> list[str]:
    """`git diff -U0` 글에서 더한 줄(과 새 경로)에 든 비밀값을 `경로: 종류`로. 값은 담지 않는다."""
    known = tuple(known)
    found: set[str] = set()
    path = "?"
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[4:].removeprefix("b/")
            body = path
        elif line.startswith("+"):
            body = line[1:]
        else:
            continue
        for kind in find_secret_kinds(body, known):
            found.add(f"{path}: {kind}")
    return sorted(found)


async def secret_findings(
    github: GitHub, repo_dir: Any, diff_args: list[str], known: Iterable[str]
) -> list[str]:
    """`git diff <diff_args>`(예: `--cached`, `base head`)에서 더한 비밀값. 바이너리도 글로 본다."""
    out = await github.git(
        ["diff", "--no-color", "--no-ext-diff", "--no-textconv", "--text", "-U0", "--no-renames", *diff_args],
        repo_dir,
    )
    return _secrets_in_diff(out.text, known)


class SecretInChange(Exception):
    def __init__(self, findings: list[str]) -> None:
        super().__init__("secret in change")
        self.findings = findings


async def known_secrets(github: GitHub) -> tuple[str, ...]:
    """변경 검사에 쓸 실제 비밀값: 이 실행이 아는 값과 gh 토큰(gh에 로그인돼 있지 않으면 모양 검사만)."""
    with contextlib.suppress(GitHubError):
        await github.token()
    return github.ctx.scrubber.secrets


async def guard_secrets(github: GitHub, repo_dir: Any, diff_args: list[str]) -> None:
    """`diff_args`의 변경에 비밀값이 있으면 SecretInChange."""
    leaks = await secret_findings(github, repo_dir, diff_args, await known_secrets(github))
    if leaks:
        raise SecretInChange(leaks)


def secret_failure(findings: list[str]) -> Failed:
    shown = findings[:SECRET_REPORT_LIMIT]
    more = len(findings) - len(shown)
    return Failed(
        StepErrorCode.SECRET_IN_CHANGE,
        "; ".join(shown) + (f" 외 {more}곳" if more > 0 else ""),
    )


async def commit_changes(
    github: GitHub, repo_dir: Any, message: str, known_secrets: Iterable[str] = ()
) -> Failed | None:
    """작업 폴더의 변경을 커밋한다. 바뀐 것이 없으면 CHANGE_EMPTY, 파일이 너무 많으면 CHANGE_TOO_LARGE,
    더한 줄에 비밀값이 있으면 SECRET_IN_CHANGE(커밋하지 않는다)."""
    await github.git(["add", "-A"], repo_dir)
    staged = _parse_raw(
        (await github.git(["diff", "--cached", "--raw", "-z", "--no-renames"], repo_dir)).text
    )
    if not staged:
        return Failed(StepErrorCode.CHANGE_EMPTY)
    if len(staged) > MAX_FILES:
        return Failed(StepErrorCode.CHANGE_TOO_LARGE, f"바뀐 파일 {len(staged)}개(최대 {MAX_FILES})")
    leaks = await secret_findings(github, repo_dir, ["--cached"], known_secrets)
    if leaks:
        return secret_failure(leaks)
    await github.git([*IDENTITY, "commit", "-q", "--no-verify", "-m", message], repo_dir)
    return None


async def sensitive_paths(github: GitHub, repo_dir: Any, base_sha: str) -> list[str]:
    """base..HEAD에서 바뀐 민감 경로·심볼릭 링크·실행 파일(첫 회차부터 지금까지)."""
    out = (await github.git(["diff", "--raw", "-z", "--no-renames", base_sha, "HEAD"], repo_dir)).text
    return sorted(
        {
            path
            for mode, _s, path in _parse_raw(out)
            if is_sensitive(path) or mode in (MODE_SYMLINK, MODE_EXECUTABLE)
        }
    )


async def describe_change(
    github: GitHub, repo_dir: Any, base_sha: str
) -> tuple[list[dict[str, Any]], int, str]:
    """base..HEAD 변경 파일 목록(최대 MAX_FILES), 잘린 수, HEAD sha. 줄 수 상한을 넘으면 ValueError."""
    head = (await github.git(["rev-parse", "HEAD"], repo_dir)).text.strip()
    numstat = _split_z(
        (await github.git(["diff", "--numstat", "-z", "--no-renames", base_sha, head], repo_dir)).text
    )
    status = _split_z(
        (await github.git(["diff", "--name-status", "-z", "--no-renames", base_sha, head], repo_dir)).text
    )
    kinds = {status[i + 1]: status[i] for i in range(0, len(status) - 1, 2)}
    names = {"A": "added", "D": "deleted", "M": "modified"}
    files: list[dict[str, Any]] = []
    total = 0
    for entry in numstat:
        fields = entry.split("\t")
        if len(fields) != 3:
            continue
        added, removed, path = fields
        lines = (int(added) if added.isdigit() else 0) + (int(removed) if removed.isdigit() else 0)
        total += lines
        files.append(
            {
                "path": path,
                "added": int(added) if added.isdigit() else 0,
                "removed": int(removed) if removed.isdigit() else 0,
                "status": names.get(kinds.get(path, "M")[:1], "modified"),
            }
        )
    if total > MAX_CHANGED_LINES:
        raise ValueError(f"바뀐 줄 {total}개(최대 {MAX_CHANGED_LINES})")
    return files[:MAX_FILES], max(0, len(files) - MAX_FILES), head

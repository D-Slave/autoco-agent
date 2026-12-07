"""변경 diff 읽기(P1 API 3.4): 작업 폴더 레포에서 `baseSha..headSha`. 화면은 텍스트로만 보인다.

- 두 커밋 사이만 읽는다(작업 트리는 보지 않는다). 외부 diff·textconv·fsmonitor는 끈다.
- 경로는 목록에 있는 것만, `:(literal)`로 넘긴다. 글은 256KB까지 자르고 작업 폴더·홈 경로·토큰 모양을 가린다.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from autoco_agent.config import Settings
from autoco_agent.runtime.github import GIT_FIXED_ENV
from autoco_agent.runtime.process import Oversize, ProcessStartError, child_env, run_process
from autoco_agent.runtime.scrub import Scrubber

DIFF_BYTES = 256 * 1024
LIST_BYTES = 4 * 1024 * 1024
GIT_SECONDS = 30.0
STATUS_NAMES = {"A": "added", "D": "deleted", "M": "modified", "T": "modified"}
SAFE_CONFIG = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "diff.external="]


class DiffUnavailable(Exception):
    """git을 시작하지 못했거나 실패했다(커밋이 없음 등)."""


async def _git(settings: Settings, repo_dir: Path, args: list[str], limit: int) -> tuple[str, bool]:
    kept = bytearray()
    state = {"truncated": False}

    def on_line(line: bytes | Oversize) -> None:
        if state["truncated"]:
            return
        piece = line if isinstance(line, bytes) else b"(too long line)"
        if len(kept) + len(piece) + 1 > limit:
            state["truncated"] = True
            return
        kept.extend(piece + b"\n")

    env = child_env(settings.child_path, (), GIT_FIXED_ENV)
    try:
        result = await asyncio.wait_for(
            run_process(
                [settings.git_command, *SAFE_CONFIG, *args],
                cwd=repo_dir,
                env=env,
                on_line=on_line,
                max_line=limit,
                kill_grace=settings.kill_grace_seconds,
            ),
            GIT_SECONDS,
        )
    except (ProcessStartError, TimeoutError):
        raise DiffUnavailable() from None
    if result.exit_code != 0:
        raise DiffUnavailable()
    return kept.decode("utf-8", "replace"), state["truncated"]


def _split_z(text: str) -> list[str]:
    # 줄 단위로 읽으며 붙인 마지막 줄바꿈만 뗀다(-z 출력은 NUL로 끝나고, 경로 안 줄바꿈은 그대로 둔다)
    return [part for part in text.removesuffix("\n").split("\0") if part]


async def changed_files(settings: Settings, repo_dir: Path, base: str, head: str) -> list[dict[str, Any]]:
    numstat, _ = await _git(
        settings, repo_dir, ["diff", "--numstat", "-z", "--no-renames", base, head, "--"], LIST_BYTES
    )
    status, _ = await _git(
        settings, repo_dir, ["diff", "--name-status", "-z", "--no-renames", base, head, "--"], LIST_BYTES
    )
    parts = _split_z(status)
    kinds = {parts[i + 1]: parts[i] for i in range(0, len(parts) - 1, 2)}
    files: list[dict[str, Any]] = []
    for entry in _split_z(numstat):
        fields = entry.split("\t", 2)
        if len(fields) != 3:
            continue
        added, removed, path = fields
        binary = added == "-" and removed == "-"
        files.append(
            {
                "path": path,
                "added": int(added) if added.isdigit() else 0,
                "removed": int(removed) if removed.isdigit() else 0,
                "status": STATUS_NAMES.get(kinds.get(path, "M")[:1], "modified"),
                "binary": binary,
            }
        )
    return files


async def file_diff(
    settings: Settings, repo_dir: Path, work_dir: Path, base: str, head: str, path: str
) -> tuple[str, bool]:
    text, truncated = await _git(
        settings,
        repo_dir,
        [
            "diff",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            base,
            head,
            "--",
            f":(literal){path}",
        ],
        DIFF_BYTES,
    )
    return Scrubber(work_dir=work_dir).clean(text), truncated

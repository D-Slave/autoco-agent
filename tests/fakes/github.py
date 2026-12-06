"""가짜 gh의 `gh api` 응답 픽스처(실제 GitHub를 부르지 않는다). 파일 이름 규칙은 `tests/fakes/bin/gh`와 같다."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any
from urllib.parse import quote


def api_name(path: str) -> str:
    return path.split("?", 1)[0].replace("/", "__")


def put(
    bin_dir: Path,
    path: str,
    body: Any,
    status: str = "200 OK",
    headers: dict[str, str] | None = None,
    pretty: bool = True,
) -> None:
    """`path`(쿼리 없이, 퍼센트 인코딩한 모양)에 응답을 둔다. GitHub처럼 들여쓴 JSON(여러 줄)."""
    folder = bin_dir / "api"
    folder.mkdir(exist_ok=True)
    lines = [f"HTTP/2.0 {status}", "Content-Type: application/json; charset=utf-8"]
    lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
    text = json.dumps(body, ensure_ascii=False, indent=2 if pretty else None)
    (folder / api_name(path)).write_text("\n".join(lines) + "\n\n" + text + "\n")


def remove(bin_dir: Path, path: str) -> None:
    (bin_dir / "api" / api_name(path)).unlink(missing_ok=True)


def repo_info(
    bin_dir: Path, repo: str, branch: str = "main", license: str | None = "MIT", stars: int = 5
) -> None:
    put(
        bin_dir,
        f"repos/{repo}",
        {
            "full_name": repo,
            "default_branch": branch,
            "stargazers_count": stars,
            "pushed_at": "2026-12-01T00:00:00Z",
            "description": "skills <b>repo</b>",
            "license": {"spdx_id": license} if license else None,
        },
    )


def head(bin_dir: Path, repo: str, ref: str, sha: str) -> None:
    put(bin_dir, f"repos/{repo}/commits/{ref}", {"sha": sha})


def skill_folder(bin_dir: Path, repo: str, folder: str, files: dict[str, str]) -> None:
    """폴더 안 파일(한 단계 아래 하위 폴더까지)의 contents 목록·내용 응답."""
    listing: dict[str, list[dict[str, Any]]] = {}
    for relative, content in files.items():
        parts = relative.split("/")
        parent = "/".join([folder, *parts[:-1]]).strip("/")
        full = f"{parent}/{parts[-1]}".strip("/")
        raw = content.encode("utf-8")
        entry = {"name": parts[-1], "path": full, "type": "file", "size": len(raw)}
        listing.setdefault(parent, []).append(entry)
        if relative.endswith(".md"):
            put(
                bin_dir,
                f"repos/{repo}/contents/{quote(full, safe='/')}",
                {
                    "type": "file",
                    "path": full,
                    "size": len(raw),
                    "encoding": "base64",
                    "content": base64.b64encode(raw).decode(),
                },
            )
        if len(parts) == 2:
            sub = {"name": parts[0], "path": f"{folder}/{parts[0]}".strip("/"), "type": "dir", "size": 0}
            if sub not in listing.setdefault(folder, []):
                listing[folder].append(sub)
    for parent, entries in listing.items():
        suffix = f"/{quote(parent, safe='/')}" if parent else ""
        put(bin_dir, f"repos/{repo}/contents{suffix}", entries)


def tree(bin_dir: Path, repo: str, sha: str, paths: list[str]) -> None:
    put(
        bin_dir,
        f"repos/{repo}/git/trees/{sha}",
        {"sha": sha, "truncated": False, "tree": [{"path": p, "type": "blob"} for p in paths]},
    )


def file_json(bin_dir: Path, repo: str, path: str, content: str) -> None:
    raw = content.encode("utf-8")
    put(
        bin_dir,
        f"repos/{repo}/contents/{path}",
        {
            "type": "file",
            "path": path,
            "size": len(raw),
            "encoding": "base64",
            "content": base64.b64encode(raw).decode(),
        },
    )

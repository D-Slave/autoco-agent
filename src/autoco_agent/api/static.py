"""정적 화면(Next.js 정적 내보내기 결과) 제공. API가 아닌 GET 경로를 받는다."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

NOT_BUILT_HTML = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>autoco-agent</title></head>
<body style="font-family: system-ui, sans-serif; padding: 24px">
<h1>autoco-agent</h1>
<p>서버는 실행 중이지만 화면이 빌드되지 않았습니다. <code>./run.sh</code>로 다시 시작하면 화면을 빌드합니다.</p>
</body></html>
"""


def _resolve(root: Path, raw: str) -> Path | None:
    if "\x00" in raw or any(part.startswith(".") for part in raw.split("/") if part):
        return None
    base = root.resolve()
    candidate = (base / raw.lstrip("/")).resolve()
    if candidate != base and base not in candidate.parents:
        return None
    for path in (candidate, candidate / "index.html", candidate.with_name(candidate.name + ".html")):
        if path.is_file() and (path == base or base in path.resolve().parents):
            return path
    return None


def static_router(root: Path = STATIC_DIR) -> APIRouter:
    router = APIRouter()

    @router.get("/{path:path}", include_in_schema=False)
    async def serve(path: str, request: Request) -> Response:
        if not root.is_dir():
            return HTMLResponse(NOT_BUILT_HTML)
        found = _resolve(root, path)
        if found is not None:
            return FileResponse(found)
        not_found = root / "404.html"
        if not_found.is_file():
            return FileResponse(not_found, status_code=404)
        return HTMLResponse("Not Found", status_code=404)

    return router

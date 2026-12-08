"""`GET /api/app`: 화면 아래에 보이는 앱 버전과 설치 형태(P2 API 6장)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from autoco_agent import __version__, install_kind

router = APIRouter()


@router.get("/api/app")
async def app_info() -> dict[str, Any]:
    return {"version": __version__, "install": install_kind()}

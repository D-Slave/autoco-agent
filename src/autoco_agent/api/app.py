"""FastAPI 앱 조립: API·정적 화면을 한 프로세스에서."""

from __future__ import annotations

from fastapi import FastAPI

from autoco_agent import __version__
from autoco_agent.api.static import static_router
from autoco_agent.config import Settings


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="autoco-agent", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.include_router(static_router())
    return app

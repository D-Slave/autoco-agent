"""FastAPI 앱 조립: API·실행기·정적 화면을 한 프로세스에서."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from autoco_agent import __version__
from autoco_agent.api import (
    routes_design,
    routes_environment,
    routes_flows,
    routes_health,
    routes_node_types,
    routes_runs,
    routes_session,
    routes_skill_sources,
    routes_skills,
)
from autoco_agent.api.deps import Services
from autoco_agent.api.errors import ApiError, install_error_handlers
from autoco_agent.api.security import LocalSecurityMiddleware, SessionSigner
from autoco_agent.api.static import static_router
from autoco_agent.config import Settings
from autoco_agent.core.registry import NodeRegistry
from autoco_agent.db.engine import create_db_engine, migrate
from autoco_agent.nodes import build_registry
from autoco_agent.runtime.datadir import ensure_data_dir, ensure_key
from autoco_agent.runtime.environment import EnvironmentProbe
from autoco_agent.runtime.events import EventHub
from autoco_agent.runtime.executor import Executor
from autoco_agent.seed import seed_example, sync_builtin_skills


def build_services(settings: Settings, registry: NodeRegistry | None = None) -> Services:
    ensure_data_dir(settings)
    key = ensure_key(settings)
    db = create_db_engine(settings.db_path)
    migrate(db)
    settings.db_path.chmod(0o600)
    sync_builtin_skills(db)
    if settings.seed_example_flow:
        seed_example(db)
    registry = registry or build_registry()
    hub = EventHub()
    return Services(
        settings=settings,
        db=db,
        signer=SessionSigner(key),
        registry=registry,
        hub=hub,
        executor=Executor(settings, db, registry, hub),
        environment=EnvironmentProbe(settings),
    )


def _api_not_found() -> APIRouter:
    router = APIRouter()

    @router.api_route(
        "/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False
    )
    async def not_found(rest: str) -> None:
        raise ApiError(404, "NOT_FOUND")

    return router


def create_app(settings: Settings, registry: NodeRegistry | None = None) -> FastAPI:
    services = build_services(settings, registry)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await services.executor.start()
        try:
            yield
        finally:
            await services.executor.stop()
            services.db.dispose()

    app = FastAPI(
        title="autoco-agent",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.services = services
    install_error_handlers(app)
    for router in (
        routes_health.router,
        routes_session.router,
        routes_node_types.router,
        routes_flows.router,
        routes_runs.router,
        routes_environment.router,
        routes_skills.router,
        routes_skill_sources.router,
        routes_design.router,
        _api_not_found(),
        static_router(),
    ):
        app.include_router(router)
    app.add_middleware(LocalSecurityMiddleware, settings=settings, signer=services.signer)
    return app

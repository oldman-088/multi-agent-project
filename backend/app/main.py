"""NEXUS AGENT OS FastAPI Modular Monolith entrypoint (backend.app.main:app)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api import (
    agents,
    chat,
    events,
    routes_auth,
    routes_conformance,
    routes_connections,
    routes_ops,
    routes_runs,
)
from backend.app.api.deps import ApiErrorException
from backend.app.core.config import Settings, get_settings
from backend.app.core.db import get_db_session, get_session_factory, init_schema
from backend.app.runtimes.native_react import is_emergency_stop_engaged


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    if getattr(application.state, "session_factory", None) is None:
        await init_schema()
    yield


def _default_error_code(status_code: int) -> str:
    if status_code == 401:
        return "unauthenticated"
    if status_code == 403:
        return "forbidden"
    if status_code == 404:
        return "not_found"
    if status_code == 409:
        return "conflict"
    if status_code == 422:
        return "validation_error"
    if status_code == 423:
        return "emergency_stop_engaged"
    return "error"


def create_app(settings: Settings | None = None) -> FastAPI:
    application = FastAPI(
        title="NEXUS AGENT OS",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.settings = settings
    application.state.conformance_mode = bool(settings is not None and settings.env == "test")

    @application.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        code = (
            exc.code if isinstance(exc, ApiErrorException) else _default_error_code(exc.status_code)
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": exc.detail,
                "error": {"code": code, "message": str(exc.detail)},
            },
        )

    application.include_router(routes_auth.router)
    application.include_router(agents.router)
    application.include_router(routes_connections.router)
    application.include_router(chat.router)
    application.include_router(routes_runs.router)
    application.include_router(events.router)
    application.include_router(routes_ops.router)
    application.include_router(routes_conformance.router)

    @application.get("/api/health", tags=["system"])
    async def health(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
        await session.execute(text("SELECT 1"))
        engaged, _ = await is_emergency_stop_engaged(session)
        return {
            "status": "ok",
            "database": "ok",
            "bridge": "ok",
            "emergency_stop": engaged,
        }

    @application.websocket("/ws/runs/{run_id}")
    async def run_events_ws(websocket: WebSocket, run_id: str) -> None:
        """Live event stream of one run; the implementation is owned by the events surface."""
        eff_settings = settings if settings is not None else get_settings()
        override_factory = getattr(application.state, "session_factory", None)
        factory = override_factory if override_factory is not None else get_session_factory()
        await events.run_events_websocket(
            websocket,
            run_id,
            settings=eff_settings,
            session_factory=factory,
            jwt_secret=eff_settings.jwt_secret if settings is not None else None,
        )

    return application


app = create_app()

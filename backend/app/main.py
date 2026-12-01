"""NEXUS AGENT OS FastAPI Modular Monolith entrypoint (backend.app.main:app)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api import (
    agents,
    chat,
    routes_agents,
    routes_auth,
    routes_conformance,
    routes_connections,
    routes_ops,
    routes_runs,
)
from backend.app.api import (
    state as app_state,
)
from backend.app.api.deps import SESSION_COOKIE_NAME, ApiErrorException, authenticate_raw_token
from backend.app.api.routes.events import events_router
from backend.app.core.config import Settings, assert_production_secrets, get_settings
from backend.app.core.db import get_db_session, get_session_factory, init_schema
from backend.app.events.bus import event_bus
from backend.app.runtimes.native_react import is_emergency_stop_engaged
from backend.app.services import resource_access


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    if getattr(application.state, "session_factory", None) is None:
        await init_schema()
    yield


def _consume_task_result(task: asyncio.Task[Any]) -> None:
    """Retrieve exceptions from cancelled background helper tasks to avoid warnings."""
    if not task.cancelled():
        task.exception()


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

    # Startup barrier: refuse to run production with development-default secrets.
    # When no settings are injected we still validate the ambient environment so a
    # production process booted with dev-default secrets fails fast, but the
    # discarded ambient settings must not override `conformance_mode` above.
    effective_settings = settings if settings is not None else get_settings()
    assert_production_secrets(effective_settings)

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
    application.include_router(routes_agents.router)
    application.include_router(routes_connections.router)
    application.include_router(chat.router)
    application.include_router(routes_runs.router)
    application.include_router(events_router)
    application.include_router(routes_ops.router)
    application.include_router(routes_conformance.router)

    async def _health_payload(session: AsyncSession) -> dict[str, Any]:
        """Prove the database is reachable and report the kill-switch state."""
        await session.execute(text("SELECT 1"))
        engaged, _ = await is_emergency_stop_engaged(session)
        return {
            "status": "ok",
            "database": "ok",
            "bridge": "ok",
            "emergency_stop": engaged,
        }

    # The contract path (docs/API.md) and the short probe path required by
    # AGENTS.md/task contract both answer; they share one handler so the two
    # can never report a different status.
    @application.get("/api/health", tags=["system"])
    async def health(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
        return await _health_payload(session)

    @application.get("/health", tags=["system"], include_in_schema=False)
    async def health_probe(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
        return await _health_payload(session)

    @application.websocket("/ws/runs/{run_id}")
    async def run_events_ws(websocket: WebSocket, run_id: str) -> None:
        eff_settings = settings if settings is not None else get_settings()
        origin = websocket.headers.get("origin")
        if origin and origin not in eff_settings.allowed_origins:
            await websocket.close(code=4403)
            return

        query_token = websocket.query_params.get("token")
        cookie_token = websocket.cookies.get(SESSION_COOKIE_NAME)
        raw_token = query_token or cookie_token
        after_seq_raw = websocket.query_params.get("after_sequence", "0")
        after_seq = int(after_seq_raw) if after_seq_raw.isdigit() else 0

        override_factory = getattr(application.state, "session_factory", None)
        factory = override_factory if override_factory is not None else get_session_factory()
        queue: asyncio.Queue[dict[str, Any]] | None = None
        queue_task: asyncio.Task[Any] | None = None
        recv_task: asyncio.Task[Any] | None = None
        try:
            async with factory() as session:
                try:
                    principal = await authenticate_raw_token(
                        session,
                        raw_token,
                        jwt_secret=eff_settings.jwt_secret if settings is not None else None,
                    )
                except Exception:
                    await websocket.close(code=4401)
                    return

                try:
                    await resource_access.get_run(session, principal, run_id)
                except HTTPException as exc:
                    await websocket.close(code=4404 if exc.status_code == 404 else 4403)
                    return

                # Subscribe before reading durable replay so events emitted during
                # replay/handshake are buffered instead of dropped, then deduped by sequence.
                queue = event_bus.subscribe(run_id)
                replay = await app_state.services.event_service.list_events(
                    session,
                    organization_id=principal.organization_id,
                    run_id=run_id,
                    after_sequence=after_seq,
                )

            await websocket.accept()
            last_sent_seq = after_seq
            for item in replay:
                await websocket.send_json(item)
                last_sent_seq = max(last_sent_seq, int(item["sequence"]))

            while True:
                if queue_task is None:
                    queue_task = asyncio.create_task(queue.get())
                if recv_task is None:
                    recv_task = asyncio.create_task(websocket.receive())
                done, _pending = await asyncio.wait(
                    {queue_task, recv_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if recv_task in done:
                    msg = recv_task.result()
                    recv_task = None
                    if msg.get("type") == "websocket.disconnect":
                        break
                if queue_task in done:
                    live_evt = queue_task.result()
                    queue_task = None
                    if int(live_evt.get("sequence", 0)) > last_sent_seq:
                        await websocket.send_json(live_evt)
                        last_sent_seq = int(live_evt["sequence"])
        except WebSocketDisconnect:
            pass
        finally:
            if queue is not None:
                event_bus.unsubscribe(run_id, queue)
            pending_tasks = [task for task in (queue_task, recv_task) if task is not None]
            for task in pending_tasks:
                task.add_done_callback(_consume_task_result)
                if not task.done():
                    task.cancel()
            if pending_tasks:
                try:
                    await asyncio.gather(*pending_tasks, return_exceptions=True)
                except asyncio.CancelledError:
                    pass

    return application


app = create_app()

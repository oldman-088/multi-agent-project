"""NEXUS AGENT OS FastAPI Modular Monolith entrypoint (backend.app.main:app)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, WebSocket, WebSocketDisconnect
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api import (
    routes_agents,
    routes_auth,
    routes_connections,
    routes_ops,
    routes_runs,
)
from backend.app.api import (
    state as app_state,
)
from backend.app.api.deps import SESSION_COOKIE_NAME, authenticate_raw_token
from backend.app.core.config import get_settings
from backend.app.core.db import get_db_session, get_session_factory, init_schema
from backend.app.events.bus import event_bus
from backend.app.models import Run
from backend.app.runtimes.native_react import is_emergency_stop_engaged


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await init_schema()
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="NEXUS AGENT OS",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.include_router(routes_auth.router)
    application.include_router(routes_agents.router)
    application.include_router(routes_connections.router)
    application.include_router(routes_runs.router)
    application.include_router(routes_ops.router)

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
        settings = get_settings()
        origin = websocket.headers.get("origin")
        if origin and origin not in settings.allowed_origins:
            await websocket.close(code=4403)
            return

        query_token = websocket.query_params.get("token")
        cookie_token = websocket.cookies.get(SESSION_COOKIE_NAME)
        raw_token = query_token or cookie_token
        after_seq_raw = websocket.query_params.get("after_sequence", "0")
        after_seq = int(after_seq_raw) if after_seq_raw.isdigit() else 0

        factory = get_session_factory()
        async with factory() as session:
            try:
                principal = await authenticate_raw_token(session, raw_token)
            except Exception:
                await websocket.close(code=4401)
                return

            run_row = await session.get(Run, run_id)
            if run_row is None or run_row.organization_id != principal.organization_id:
                await websocket.close(code=4404)
                return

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

        queue = event_bus.subscribe(run_id)
        try:
            while True:
                queue_task = asyncio.create_task(queue.get())
                recv_task = asyncio.create_task(websocket.receive())
                done, pending = await asyncio.wait(
                    {queue_task, recv_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                if recv_task in done:
                    msg = recv_task.result()
                    if msg.get("type") == "websocket.disconnect":
                        break
                if queue_task in done:
                    live_evt = queue_task.result()
                    if int(live_evt.get("sequence", 0)) > last_sent_seq:
                        await websocket.send_json(live_evt)
                        last_sent_seq = int(live_evt["sequence"])
        except WebSocketDisconnect:
            pass
        finally:
            event_bus.unsubscribe(run_id, queue)

    return application


app = create_app()

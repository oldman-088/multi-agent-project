"""Canonical event-stream API surface: ``stream_events``, the organization
stream, and the live WebSocket replay.

Ownership (AATM-90e02f15): the event contract documented in ``docs/API.md`` has
exactly one implementation. The REST replay route used to live in
``backend/app/api/routes/events.py`` and the live WebSocket stream used to live
in ``backend/app/main.py``; both are served from this module now, so the
replay cursor semantics are defined once.

Contract summary (docs/API.md):

* ``GET /api/runs/{run_id}/events`` — ``stream_events``: the durable event
  timeline of one run, ordered by ``sequence`` ascending. ``after_sequence`` is
  an **exclusive** replay cursor, so a reconnecting client resumes exactly
  where it stopped without repeating or skipping an event.
* ``GET /api/events`` — the organization-wide event stream, with the same
  exclusive ``after_sequence`` cursor plus an optional ``event_type`` filter.
* ``WS /ws/runs/{run_id}`` — the live stream: durable replay first, then the
  in-process bus fan-out, deduplicated by ``sequence``.

Event *creation* is not part of this surface: every state-changing route
writes its events to the outbox inside its own transaction
(``event_service.append_event`` / ``EventService.emit``), and these routes only
expose the resulting timeline.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.api import state as app_state
from backend.app.api.deps import (
    SESSION_COOKIE_NAME,
    Principal,
    authenticate_raw_token,
    get_current_principal,
)
from backend.app.core.config import Settings
from backend.app.core.db import get_db_session
from backend.app.events.bus import event_bus, serialize_event
from backend.app.models import Event
from backend.app.services import resource_access

router = APIRouter(tags=["events"])
#: Explicit alias so the app wiring can name the event surface unambiguously.
events_router = router


@router.get("/api/runs/{run_id}/events")
async def stream_events(
    run_id: str,
    after_sequence: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    """Return the run's event timeline after the exclusive ``after_sequence`` cursor."""
    await resource_access.get_run(session, principal, run_id)
    return await app_state.services.event_service.list_events(
        session,
        organization_id=principal.organization_id,
        run_id=run_id,
        after_sequence=after_sequence,
    )


@router.get("/api/events")
async def list_organization_events(
    after_sequence: int = Query(default=0, ge=0),
    event_type: str | None = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    """Return the organization event stream after the exclusive ``after_sequence`` cursor."""
    stmt = select(Event).where(
        Event.organization_id == principal.organization_id,
        Event.sequence > after_sequence,
    )
    if event_type is not None:
        stmt = stmt.where(Event.event_type == event_type)
    stmt = stmt.order_by(Event.sequence.asc(), Event.created_at.asc())
    rows = (await session.execute(stmt)).scalars().all()
    return [serialize_event(row) for row in rows]


async def run_events_websocket(
    websocket: WebSocket,
    run_id: str,
    *,
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    jwt_secret: str | None = None,
) -> None:
    """Authenticate, authorize, then stream the run's events over the socket.

    The socket answers with the durable replay first and continues with the
    in-process bus fan-out, so a client that reconnects with
    ``?after_sequence=<last seen>`` never observes a gap or a duplicate.
    """
    origin = websocket.headers.get("origin")
    if origin and origin not in settings.allowed_origins:
        await websocket.close(code=4403)
        return

    query_token = websocket.query_params.get("token")
    cookie_token = websocket.cookies.get(SESSION_COOKIE_NAME)
    raw_token = query_token or cookie_token
    after_seq_raw = websocket.query_params.get("after_sequence", "0")
    after_seq = int(after_seq_raw) if after_seq_raw.isdigit() else 0

    queue: asyncio.Queue[dict[str, Any]] | None = None
    queue_task: asyncio.Task[Any] | None = None
    recv_task: asyncio.Task[Any] | None = None
    try:
        async with session_factory() as session:
            try:
                principal = await authenticate_raw_token(
                    session,
                    raw_token,
                    jwt_secret=jwt_secret,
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


def _consume_task_result(task: asyncio.Task[Any]) -> None:
    """Retrieve exceptions from cancelled background helper tasks to avoid warnings."""
    if not task.cancelled():
        task.exception()


#: Backwards-compatible alias for the pre-rename route handler name.
get_run_events = stream_events

"""Standalone events route module: ``events_router`` for the event outbox timeline.

This module is the events REST surface (AATM-d3daa0d6): the event routes live
in their own route module instead of being carried inside ``routes_runs.py`` /
``routes_conformance.py``.

* ``GET /api/runs/{run_id}/events`` — one run's event timeline.
* ``GET /api/events`` — the organization event stream, filterable by
  ``event_type``.

Both accept the ``after_sequence`` replay cursor (exclusive), so a reconnecting
client resumes exactly where it stopped without repeating or skipping events.
Event creation is the outbox write each state-changing route performs in its own
transaction (``event_service.append_event`` / ``EventService.emit``, the
docs/SPEC.md §10 outbox pattern); the routes below expose the resulting timeline
and its replay cursor.
"""

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api import state as app_state
from backend.app.api.deps import Principal, get_current_principal
from backend.app.core.db import get_db_session
from backend.app.events.bus import serialize_event
from backend.app.models import Event
from backend.app.services import resource_access

events_router = APIRouter(tags=["events"])


@events_router.get("/api/runs/{run_id}/events")
async def get_run_events(
    run_id: str,
    after_sequence: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    await resource_access.get_run(session, principal, run_id)
    return await app_state.services.event_service.list_events(
        session,
        organization_id=principal.organization_id,
        run_id=run_id,
        after_sequence=after_sequence,
    )


@events_router.get("/api/events")
async def list_organization_events(
    after_sequence: int = Query(default=0, ge=0),
    event_type: str | None = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = select(Event).where(
        Event.organization_id == principal.organization_id,
        Event.sequence > after_sequence,
    )
    if event_type is not None:
        stmt = stmt.where(Event.event_type == event_type)
    stmt = stmt.order_by(Event.sequence.asc(), Event.created_at.asc())
    rows = (await session.execute(stmt)).scalars().all()
    return [serialize_event(row) for row in rows]

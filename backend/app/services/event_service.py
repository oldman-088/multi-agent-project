"""Event appending service enforcing monotonic per-run and per-org sequence numbers (SPEC §7)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.security import redact_secrets
from backend.app.events.bus import (
    VALID_EVENT_TYPES,
    abort_sequenced_event,
    allocate_sequence,
    event_bus,
    publish_sequenced_event,
    serialize_event,
)
from backend.app.models import Event, new_id, utc_now_iso


async def append_event(
    session: AsyncSession,
    *,
    organization_id: str,
    event_type: str,
    payload: dict[str, Any] | None = None,
    run_id: str | None = None,
    agent_id: str | None = None,
    task_id: str | None = None,
    correlation_id: str | None = None,
    sequence: int | None = None,
    source_runtime: str = "native",
) -> Event:
    """Append an event row (with secret redaction and monotonic sequence) and fan out."""
    if event_type not in VALID_EVENT_TYPES:
        raise ValueError(f"Unsupported event_type {event_type!r}")

    tracked_run_id: str | None = None
    if sequence is None:
        tracked_run_id = run_id
        next_sequence = await allocate_sequence(
            session,
            organization_id=organization_id,
            run_id=run_id,
            track_publish=run_id is not None,
        )
    else:
        next_sequence = sequence

    published = False
    try:
        redacted = redact_secrets(payload or {})
        now = utc_now_iso()
        row = Event(
            event_id=new_id("evt"),
            event_version=1,
            organization_id=organization_id,
            run_id=run_id,
            task_id=task_id,
            agent_id=agent_id,
            correlation_id=correlation_id or run_id or new_id("cor"),
            sequence=next_sequence,
            event_type=event_type,
            source_runtime=source_runtime,
            payload_json=json.dumps(redacted, ensure_ascii=False),
            created_at=now,
        )
        session.add(row)
        await session.flush()
        if tracked_run_id is not None:
            await publish_sequenced_event(
                event_bus, tracked_run_id, next_sequence, serialize_event(row)
            )
            published = True
        elif run_id is not None:
            await event_bus.publish(serialize_event(row))
        return row
    finally:
        if tracked_run_id is not None and not published:
            await abort_sequenced_event(tracked_run_id, next_sequence)

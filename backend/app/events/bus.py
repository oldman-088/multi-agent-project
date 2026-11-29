"""Transactional event outbox writer and async pub/sub fan-out with sequence replay."""

from __future__ import annotations

import asyncio
import json
import threading
from collections import defaultdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.security import redact_secrets
from backend.app.models import Event, new_id, utc_now_iso

VALID_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "run.created",
        "run.started",
        "run.paused",
        "run.resumed",
        "run.completed",
        "run.failed",
        "run.cancelled",
        "agent.started",
        "agent.message",
        "agent.stream",
        "agent.code",
        "agent.delegated",
        "agent.waiting",
        "agent.completed",
        "agent.failed",
        "plan.proposed",
        "plan.approved",
        "plan.rejected",
        "task.created",
        "task.assigned",
        "task.started",
        "task.completed",
        "task.failed",
        "tool.execution.started",
        "tool.execution.completed",
        "tool.execution.failed",
        "approval.requested",
        "approval.approved",
        "approval.rejected",
        "pr.opened",
        "pr.reviewed",
        "pr.merged",
        "pr.closed",
        "checkpoint.created",
        "artifact.created",
        "memory.updated",
        "connection.state_changed",
        "browser.connected",
        "browser.disconnected",
        "browser.session.expired",
        "browser.waiting_for_user",
        "browser.resumed",
        "provider.response.received",
        "system.health",
        "emergency_stop.engaged",
        "emergency_stop.cleared",
    }
)


# Sequence allocation (SPEC §7: ``sequence`` is monotonic per run).
#
# ``MAX(sequence) + 1`` is only correct for a single writer: two writers that read
# the same maximum before either commits both compute the same next value, and the
# second flush violates ``uq_events_run_sequence``. The high-water mark below keeps
# every number that was already handed out — committed or still uncommitted in a
# caller's transaction — from being handed out twice, so concurrent appenders stay
# strictly monotonic. It is process wide because the runtime may build several
# ``EventService`` instances over the same database.
_SEQUENCE_LOCK = threading.Lock()
_SEQUENCE_HIGH_WATER: dict[str, int] = {}


def sequence_scope(run_id: str | None, organization_id: str) -> str:
    """Return the sequence scope key: per run, or per organisation for run-less events."""
    return f"run:{run_id}" if run_id is not None else f"org:{organization_id}"


def reserve_sequence(scope: str, observed_max: int) -> int:
    """Atomically reserve the next sequence number of ``scope``.

    The critical section is deliberately synchronous: it only compares numbers and
    never awaits, so it cannot interleave with another appender's reservation.
    """
    with _SEQUENCE_LOCK:
        next_sequence = max(observed_max, _SEQUENCE_HIGH_WATER.get(scope, 0)) + 1
        _SEQUENCE_HIGH_WATER[scope] = next_sequence
        return next_sequence


def reset_sequence_allocator() -> None:
    """Forget every high-water mark. Only valid for a fresh database (tests)."""
    with _SEQUENCE_LOCK:
        _SEQUENCE_HIGH_WATER.clear()


async def allocate_sequence(
    session: AsyncSession,
    *,
    organization_id: str,
    run_id: str | None,
) -> int:
    """Allocate the next durable ``sequence`` for a run (or for run-less org events)."""
    if run_id is not None:
        seq_stmt = select(func.coalesce(func.max(Event.sequence), 0)).where(Event.run_id == run_id)
    else:
        seq_stmt = select(func.coalesce(func.max(Event.sequence), 0)).where(
            Event.organization_id == organization_id,
            Event.run_id.is_(None),
        )
    observed_max = int((await session.execute(seq_stmt)).scalar_one())
    return reserve_sequence(sequence_scope(run_id, organization_id), observed_max)


def serialize_event(row: Event) -> dict[str, Any]:
    """Serialize an Event ORM row to the normalized SPEC §7 schema (+ API.md created_at)."""
    return {
        "event_id": row.event_id,
        "event_version": row.event_version,
        "organization_id": row.organization_id,
        "run_id": row.run_id,
        "task_id": row.task_id,
        "agent_id": row.agent_id,
        "correlation_id": row.correlation_id,
        "sequence": row.sequence,
        "event_type": row.event_type,
        "timestamp": row.created_at,
        "created_at": row.created_at,
        "source_runtime": row.source_runtime,
        "payload": json.loads(row.payload_json),
    }


class EventBus:
    """In-process async event bus behind a clean pub/sub interface (SPEC §4.2)."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    def subscribe(self, run_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._subscribers[run_id].add(queue)
        return queue

    def unsubscribe(self, run_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(run_id)
        if subs is not None:
            subs.discard(queue)
            if not subs:
                self._subscribers.pop(run_id, None)

    async def publish(self, event_dict: dict[str, Any]) -> None:
        run_id = str(event_dict.get("run_id", ""))
        for queue in list(self._subscribers.get(run_id, ())):
            try:
                queue.put_nowait(event_dict)
            except asyncio.QueueFull:
                pass


event_bus = EventBus()


class EventService:
    """Writes monotonic per-run events in the DB outbox and fans them out on EventBus."""

    def __init__(self, bus: EventBus | None = None) -> None:
        self._bus = bus or event_bus

    async def emit(
        self,
        session: AsyncSession,
        *,
        organization_id: str,
        run_id: str,
        agent_id: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
        correlation_id: str | None = None,
        task_id: str | None = None,
        source_runtime: str = "native",
    ) -> Event:
        if event_type not in VALID_EVENT_TYPES:
            raise ValueError(f"Unsupported event_type {event_type!r}")

        next_sequence = await allocate_sequence(
            session,
            organization_id=organization_id,
            run_id=run_id,
        )
        redacted_payload = redact_secrets(payload or {})
        now = utc_now_iso()

        row = Event(
            event_id=new_id("evt"),
            event_version=1,
            organization_id=organization_id,
            run_id=run_id,
            task_id=task_id,
            agent_id=agent_id,
            correlation_id=correlation_id or run_id,
            sequence=next_sequence,
            event_type=event_type,
            source_runtime=source_runtime,
            payload_json=json.dumps(redacted_payload, ensure_ascii=False),
            created_at=now,
        )
        session.add(row)
        await session.flush()
        await self._bus.publish(serialize_event(row))
        return row

    async def list_events(
        self,
        session: AsyncSession,
        *,
        organization_id: str,
        run_id: str,
        after_sequence: int = 0,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(Event)
            .where(
                Event.organization_id == organization_id,
                Event.run_id == run_id,
                Event.sequence > after_sequence,
            )
            .order_by(Event.sequence.asc())
        )
        rows = (await session.execute(stmt)).scalars().all()
        return [serialize_event(row) for row in rows]

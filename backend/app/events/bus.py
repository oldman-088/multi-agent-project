"""Transactional event outbox writer and async pub/sub fan-out with sequence replay."""

from __future__ import annotations

import asyncio
import json
import threading
from collections import OrderedDict, defaultdict
from typing import Any

from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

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
#
# To prevent unbounded memory growth over long-running workloads, the high-water
# map is bounded as an LRU cache that never evicts scopes with active uncommitted
# transactions or in-flight event publishes. An evicted idle run recovers its
# exact committed maximum from ``SELECT COALESCE(MAX(sequence), 0)`` on its next
# write. In-flight publish tracking also ensures concurrent writers on one run
# always fan out to ``EventBus`` in strictly ascending sequence order.
DEFAULT_MAX_SEQUENCE_SCOPES = 128
_SESSION_SCOPES_KEY = "_nexus_sequence_scopes"

_SEQUENCE_LOCK = threading.Lock()
_SEQUENCE_HIGH_WATER: OrderedDict[str, int] = OrderedDict()
_ACTIVE_SCOPE_REFS: dict[str, int] = {}
_IN_FLIGHT_PUBLISH: dict[str, set[int]] = {}
_READY_PUBLISH: dict[str, dict[int, tuple[EventBus, dict[str, Any]]]] = {}


def sequence_scope(run_id: str | None, organization_id: str) -> str:
    """Return the sequence scope key: per run, or per organisation for run-less events."""
    return f"run:{run_id}" if run_id is not None else f"org:{organization_id}"


def _evict_sequence_high_water_locked(max_scopes: int = DEFAULT_MAX_SEQUENCE_SCOPES) -> None:
    """Evict least-recently-used idle sequence scopes once above ``max_scopes``."""
    excess = len(_SEQUENCE_HIGH_WATER) - max_scopes
    if excess <= 0:
        return
    evictable: list[str] = []
    for candidate in _SEQUENCE_HIGH_WATER:
        if _ACTIVE_SCOPE_REFS.get(candidate, 0) > 0:
            continue
        if candidate.startswith("run:") and candidate[4:] in _IN_FLIGHT_PUBLISH:
            continue
        evictable.append(candidate)
        if len(evictable) >= excess:
            break
    for candidate in evictable:
        _SEQUENCE_HIGH_WATER.pop(candidate, None)


def _release_session_scopes(sync_session: Session) -> None:
    """Unpin all sequence scopes held by a completed or rolled-back session."""
    held = sync_session.info.pop(_SESSION_SCOPES_KEY, None)
    if not held:
        return
    with _SEQUENCE_LOCK:
        for scope in held:
            remaining = _ACTIVE_SCOPE_REFS.get(scope, 0) - 1
            if remaining <= 0:
                _ACTIVE_SCOPE_REFS.pop(scope, None)
            else:
                _ACTIVE_SCOPE_REFS[scope] = remaining
        _evict_sequence_high_water_locked()


@event.listens_for(Session, "after_transaction_end")
def _on_session_transaction_end(sync_session: Session, transaction: Any) -> None:
    if not getattr(transaction, "nested", False):
        _release_session_scopes(sync_session)


def _pin_scope_to_session_locked(session: AsyncSession, scope: str) -> None:
    sync_session = session.sync_session
    held: set[str] | None = sync_session.info.get(_SESSION_SCOPES_KEY)
    if held is None:
        held = set()
        sync_session.info[_SESSION_SCOPES_KEY] = held
    if scope not in held:
        held.add(scope)
        _ACTIVE_SCOPE_REFS[scope] = _ACTIVE_SCOPE_REFS.get(scope, 0) + 1


def reserve_sequence(
    scope: str,
    observed_max: int,
    *,
    track_run_publish: str | None = None,
) -> int:
    """Atomically reserve the next sequence number of ``scope``.

    The critical section is deliberately synchronous: it only compares numbers and
    never awaits, so it cannot interleave with another appender's reservation.
    """
    with _SEQUENCE_LOCK:
        next_sequence = max(observed_max, _SEQUENCE_HIGH_WATER.get(scope, 0)) + 1
        _SEQUENCE_HIGH_WATER[scope] = next_sequence
        _SEQUENCE_HIGH_WATER.move_to_end(scope)
        if track_run_publish is not None:
            _IN_FLIGHT_PUBLISH.setdefault(track_run_publish, set()).add(next_sequence)
        _evict_sequence_high_water_locked()
        return next_sequence


def sequence_high_water_size() -> int:
    """Return the number of sequence scopes currently cached in memory."""
    with _SEQUENCE_LOCK:
        return len(_SEQUENCE_HIGH_WATER)


def active_sequence_scope_count() -> int:
    """Return the number of scopes pinned by uncommitted transactions."""
    with _SEQUENCE_LOCK:
        return len(_ACTIVE_SCOPE_REFS)


def in_flight_publish_count() -> int:
    """Return total in-flight or buffered event publishes across all runs."""
    with _SEQUENCE_LOCK:
        in_flight = sum(len(seqs) for seqs in _IN_FLIGHT_PUBLISH.values())
        buffered = sum(len(items) for items in _READY_PUBLISH.values())
        return in_flight + buffered


def reset_sequence_allocator() -> None:
    """Forget every high-water mark. Only valid for a fresh database (tests)."""
    with _SEQUENCE_LOCK:
        _SEQUENCE_HIGH_WATER.clear()
        _ACTIVE_SCOPE_REFS.clear()
        _IN_FLIGHT_PUBLISH.clear()
        _READY_PUBLISH.clear()


def _drain_ready_locked(run_id: str) -> list[tuple[EventBus, dict[str, Any]]]:
    """Drain buffered events for ``run_id`` strictly below the lowest in-flight sequence."""
    in_flight = _IN_FLIGHT_PUBLISH.get(run_id)
    ready = _READY_PUBLISH.get(run_id)
    if not ready:
        if not in_flight:
            _IN_FLIGHT_PUBLISH.pop(run_id, None)
            _READY_PUBLISH.pop(run_id, None)
            _evict_sequence_high_water_locked()
        return []

    barrier = min(in_flight) if in_flight else None
    deliverable_seqs = sorted(seq for seq in ready if barrier is None or seq < barrier)
    to_publish: list[tuple[EventBus, dict[str, Any]]] = [ready.pop(seq) for seq in deliverable_seqs]
    if not ready:
        _READY_PUBLISH.pop(run_id, None)
    if not in_flight:
        _IN_FLIGHT_PUBLISH.pop(run_id, None)
        _evict_sequence_high_water_locked()
    return to_publish


async def publish_sequenced_event(
    bus: EventBus,
    run_id: str,
    sequence: int,
    event_dict: dict[str, Any],
) -> None:
    """Mark ``sequence`` flushed and fan out all newly contiguous events in ascending order."""
    with _SEQUENCE_LOCK:
        in_flight = _IN_FLIGHT_PUBLISH.get(run_id)
        if in_flight is not None:
            in_flight.discard(sequence)
        _READY_PUBLISH.setdefault(run_id, {})[sequence] = (bus, event_dict)
        to_publish = _drain_ready_locked(run_id)
    for target_bus, payload in to_publish:
        await target_bus.publish(payload)


async def abort_sequenced_event(run_id: str, sequence: int) -> None:
    """Release an in-flight publish slot after a failed flush and unblock waiting events."""
    with _SEQUENCE_LOCK:
        in_flight = _IN_FLIGHT_PUBLISH.get(run_id)
        if in_flight is not None:
            in_flight.discard(sequence)
        to_publish = _drain_ready_locked(run_id)
    for target_bus, payload in to_publish:
        await target_bus.publish(payload)


async def allocate_sequence(
    session: AsyncSession,
    *,
    organization_id: str,
    run_id: str | None,
    track_publish: bool = False,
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
    scope = sequence_scope(run_id, organization_id)
    with _SEQUENCE_LOCK:
        _pin_scope_to_session_locked(session, scope)
        next_sequence = max(observed_max, _SEQUENCE_HIGH_WATER.get(scope, 0)) + 1
        _SEQUENCE_HIGH_WATER[scope] = next_sequence
        _SEQUENCE_HIGH_WATER.move_to_end(scope)
        if track_publish and run_id is not None:
            _IN_FLIGHT_PUBLISH.setdefault(run_id, set()).add(next_sequence)
        _evict_sequence_high_water_locked()
        return next_sequence


def serialize_event(row: Event) -> dict[str, Any]:
    """Serialize an Event ORM row to the normalized SPEC §7 schema (+ API.md created_at).

    The payload is redacted again at serialization (SPEC §§3.2, 7): rows are
    redacted when written by ``append_event``, so this is a no-op for normal
    traffic, but any event view — REST replay, the organization stream, or the
    WebSocket fan-out — can never expose a secret-like value even if a row was
    persisted before redaction existed.
    """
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
        "payload": redact_secrets(json.loads(row.payload_json)),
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

    def subscriber_count(self) -> int:
        return sum(len(subs) for subs in self._subscribers.values())

    def topic_count(self) -> int:
        return len(self._subscribers)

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
            track_publish=True,
        )
        published = False
        try:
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
            await publish_sequenced_event(self._bus, run_id, next_sequence, serialize_event(row))
            published = True
            return row
        finally:
            if not published:
                await abort_sequenced_event(run_id, next_sequence)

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

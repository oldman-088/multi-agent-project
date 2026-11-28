"""Authoritative DB event outbox and in-process pub/sub bus (docs/SPEC.md §4.3 & §7)."""

from backend.app.events.bus import EventBus, EventService, event_bus

__all__ = ["EventBus", "EventService", "event_bus"]

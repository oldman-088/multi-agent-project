"""Backwards-compatible alias for the canonical event-stream API surface.

The event routes now live in :mod:`backend.app.api.events` (one owner per
endpoint, docs/API.md). This module keeps the historical import path working
for anything that still reaches for ``backend.app.api.routes.events``.
"""

from __future__ import annotations

from backend.app.api.events import (
    events_router,
    get_run_events,
    list_organization_events,
    router,
    run_events_websocket,
    stream_events,
)

__all__ = [
    "events_router",
    "get_run_events",
    "list_organization_events",
    "router",
    "run_events_websocket",
    "stream_events",
]

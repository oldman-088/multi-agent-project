"""Backwards-compatible alias for the canonical agent API surface.

The agent routes now live in :mod:`backend.app.api.agents` (one owner per
endpoint, docs/API.md). This module keeps the historical import path working
for anything that still reaches for ``backend.app.api.routes_agents``.
"""

from __future__ import annotations

from backend.app.api.agents import (
    VALID_RUNTIMES,
    CreateAgentBody,
    UpdateAgentBody,
    agents_router,
    create_agent,
    delete_agent,
    get_agent,
    list_agent_versions,
    list_agents,
    router,
    update_agent,
)

__all__ = [
    "VALID_RUNTIMES",
    "CreateAgentBody",
    "UpdateAgentBody",
    "agents_router",
    "create_agent",
    "delete_agent",
    "get_agent",
    "list_agent_versions",
    "list_agents",
    "router",
    "update_agent",
]

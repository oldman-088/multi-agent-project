"""Agent list endpoint matching the public API contract in ``docs/API.md``."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import Principal, get_current_principal
from backend.app.core.db import get_db_session
from backend.app.models import Agent
from backend.app.services import resource_access

router = APIRouter(tags=["agents"])


def serialize_agent(row: Agent) -> dict[str, Any]:
    """Return the stable public representation shared by agent endpoints."""
    out: dict[str, Any] = {
        "id": row.id,
        "name": row.name,
        "goal": row.goal,
        "runtime": row.runtime,
        "connection_id": row.connection_id,
        "current_version": row.current_version,
        "autonomy_level": row.autonomy_level,
        "enabled": row.enabled,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
    if row.description is not None:
        out["description"] = row.description
    return out


@router.get("/api/agents")
async def list_agents(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> Any:
    """List this principal's organization agents, oldest first.

    The normal API contract is a JSON array, including when no agents exist.
    The legacy conformance harness wraps list values with ``items`` and ``total``
    while exercising its envelope-specific tests.
    """
    rows = await resource_access.list_agents(session, principal)
    items = [serialize_agent(row) for row in rows]
    if getattr(request.app.state, "conformance_mode", False):
        return {"items": items, "total": len(items)}
    return items

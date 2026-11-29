"""Canonical agent API surface: agent CRUD, immutable versions, and ``list_agents``.

Ownership (AATM-90e02f15): every ``/api/agents`` route is served from this
module, so the agent contract documented in ``docs/API.md`` has exactly one
implementation. ``backend/app/api/routes_agents.py`` is kept as a
backwards-compatible alias that re-exports the names below.

Contract summary (docs/API.md):

* ``GET /api/agents`` — ``list_agents``: the caller's organization agents,
  oldest first. Returns a JSON array; in conformance mode the same list is
  wrapped in ``{"items": [...], "total": n}``.
* ``POST /api/agents`` — create an agent and its first immutable version.
* ``GET /api/agents/{id}`` — fetch one agent.
* ``PATCH /api/agents/{id}`` — update an agent and record a new version.
* ``DELETE /api/agents/{id}`` — delete an agent (``204 No Content``).
* ``GET /api/agents/{id}/versions`` — the immutable version history.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import Principal, get_current_principal, require_roles
from backend.app.core.db import get_db_session
from backend.app.core.security import sanitize_untrusted_content
from backend.app.models import Agent, AgentVersion, new_id, utc_now_iso
from backend.app.services import resource_access

router = APIRouter(tags=["agents"])
#: Explicit alias so the app wiring can name the agent surface unambiguously.
agents_router = router

VALID_RUNTIMES = {"native", "langgraph", "software_team"}


class CreateAgentBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    goal: str = Field(default="Assist organization", min_length=1, max_length=4000)
    description: str | None = Field(default=None, max_length=4000)
    role: str = Field(default="assistant", max_length=120)
    instructions: str = Field(default="", max_length=20_000)
    runtime: str = Field(default="native")
    connection_id: str | None = None
    tools: list[str] | None = None
    max_steps: int = Field(default=8, ge=1, le=50)
    max_tool_calls: int = Field(default=6, ge=0, le=50)
    autonomy_level: int | None = Field(default=None, ge=0, le=3)


class UpdateAgentBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    goal: str | None = Field(default=None, min_length=1, max_length=4000)
    description: str | None = Field(default=None, max_length=4000)
    runtime: str | None = None
    connection_id: str | None = None
    tools: list[str] | None = None
    max_steps: int | None = Field(default=None, ge=1, le=50)
    max_tool_calls: int | None = Field(default=None, ge=0, le=50)
    autonomy_level: int | None = Field(default=None, ge=0, le=3)
    enabled: bool | None = None


def _serialize_agent(row: Agent) -> dict[str, Any]:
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


def _snapshot_config(row: Agent) -> dict[str, Any]:
    return {
        "name": row.name,
        "goal": row.goal,
        "description": row.description,
        "runtime": row.runtime,
        "connection_id": row.connection_id,
        "tools": json.loads(row.tools_json),
        "max_steps": row.max_steps,
        "max_tool_calls": row.max_tool_calls,
        "autonomy_level": row.autonomy_level,
        "enabled": row.enabled,
    }


@router.get("/api/agents")
async def list_agents(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> Any:
    """List the agents of the caller's organization (oldest first)."""
    rows = await resource_access.list_agents(session, principal)
    items = [_serialize_agent(row) for row in rows]
    if getattr(request.app.state, "conformance_mode", False):
        return {"items": items, "total": len(items)}
    return items


@router.post("/api/agents", status_code=status.HTTP_201_CREATED)
async def create_agent(
    body: CreateAgentBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    resource_access.authorize(principal, resource_access.WRITE_ROLES)
    if body.runtime not in VALID_RUNTIMES:
        raise HTTPException(status_code=422, detail=f"Invalid runtime {body.runtime!r}")
    now = utc_now_iso()
    tools_list = (
        body.tools
        if body.tools is not None
        else ["calculator", "current_time", "http_get", "knowledge_search", "workspace_note"]
    )
    row = Agent(
        id=new_id("agent"),
        organization_id=principal.organization_id,
        name=sanitize_untrusted_content(body.name.strip(), max_length=200),
        goal=sanitize_untrusted_content(body.goal.strip(), max_length=4000),
        description=(
            sanitize_untrusted_content(body.description.strip(), max_length=4000)
            if body.description is not None
            else None
        ),
        runtime=body.runtime,
        connection_id=body.connection_id,
        tools_json=json.dumps(tools_list),
        max_steps=body.max_steps,
        max_tool_calls=body.max_tool_calls,
        autonomy_level=body.autonomy_level,
        current_version=1,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.flush()

    session.add(
        AgentVersion(
            id=new_id("aver"),
            organization_id=principal.organization_id,
            agent_id=row.id,
            version=1,
            config_json=json.dumps(_snapshot_config(row), ensure_ascii=False),
            created_at=now,
        )
    )
    await session.commit()
    return _serialize_agent(row)


@router.get("/api/agents/{agent_id}")
async def get_agent(
    agent_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await resource_access.get_agent(session, principal, agent_id)
    return _serialize_agent(row)


@router.patch("/api/agents/{agent_id}")
async def update_agent(
    agent_id: str,
    body: UpdateAgentBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await resource_access.get_agent(session, principal, agent_id, write=True)
    if body.runtime is not None and body.runtime not in VALID_RUNTIMES:
        raise HTTPException(status_code=422, detail=f"Invalid runtime {body.runtime!r}")

    if body.name is not None:
        row.name = sanitize_untrusted_content(body.name.strip(), max_length=200)
    if body.goal is not None:
        row.goal = sanitize_untrusted_content(body.goal.strip(), max_length=4000)
    if body.description is not None:
        row.description = sanitize_untrusted_content(body.description.strip(), max_length=4000)
    if body.runtime is not None:
        row.runtime = body.runtime
    if body.connection_id is not None:
        row.connection_id = body.connection_id
    if body.tools is not None:
        row.tools_json = json.dumps(body.tools)
    if body.max_steps is not None:
        row.max_steps = body.max_steps
    if body.max_tool_calls is not None:
        row.max_tool_calls = body.max_tool_calls
    if body.autonomy_level is not None:
        row.autonomy_level = body.autonomy_level
    if body.enabled is not None:
        row.enabled = body.enabled

    now = utc_now_iso()
    row.current_version += 1
    row.updated_at = now
    session.add(
        AgentVersion(
            id=new_id("aver"),
            organization_id=principal.organization_id,
            agent_id=row.id,
            version=row.current_version,
            config_json=json.dumps(_snapshot_config(row), ensure_ascii=False),
            created_at=now,
        )
    )
    await session.commit()
    return _serialize_agent(row)


@router.delete("/api/agents/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(
    agent_id: str,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    row = await resource_access.get_agent(session, principal, agent_id, write=True)
    await session.delete(row)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/agents/{agent_id}/versions")
async def list_agent_versions(
    agent_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    rows = await resource_access.list_versions(session, principal, agent_id)
    return [
        {
            "id": r.id,
            "agent_id": r.agent_id,
            "version": r.version,
            "config": json.loads(r.config_json),
            "created_at": r.created_at,
        }
        for r in rows
    ]

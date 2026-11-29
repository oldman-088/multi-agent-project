"""Authorization of agent and conversation references for run creation."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import Principal
from backend.app.models import Agent
from backend.app.services import resource_access


async def authorize_run_creation(
    session: AsyncSession,
    *,
    principal: Principal,
    agent_id: str,
    conversation_id: str | None,
) -> Agent:
    """Resolve run references within the caller's tenant before any run is created."""
    agent = await resource_access.get_agent(session, principal, agent_id, write=True)
    if conversation_id == "default":
        raise HTTPException(
            status_code=422,
            detail=(
                "Use a concrete conversation ID for direct run creation; 'default' is not supported"
            ),
        )
    if conversation_id is not None:
        await resource_access.get_conversation(session, principal, conversation_id, write=True)
    return agent

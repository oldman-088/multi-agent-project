"""Authorization of agent and conversation references for run creation."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import Principal
from backend.app.models import Agent, Conversation


async def authorize_run_creation(
    session: AsyncSession,
    *,
    principal: Principal,
    agent_id: str,
    conversation_id: str | None,
) -> Agent:
    """Resolve run references within the caller's tenant before any run is created."""
    if principal.role not in {"owner", "admin", "member"}:
        raise HTTPException(status_code=403, detail="Role is not permitted to create runs")

    agent = (
        await session.execute(
            select(Agent).where(
                Agent.id == agent_id, Agent.organization_id == principal.organization_id
            )
        )
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")

    if conversation_id is not None:
        conversation = (
            await session.execute(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.organization_id == principal.organization_id,
                )
            )
        ).scalar_one_or_none()
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
    return agent

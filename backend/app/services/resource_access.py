"""Tenant-scoped resource access and role checks for the API services.

Principals must be produced by authentication; callers must not construct them from
untrusted request data. Resource lookups deliberately hide cross-tenant existence.
"""

from __future__ import annotations

from collections.abc import Sequence

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import Principal
from backend.app.models import (
    Agent,
    AgentVersion,
    Approval,
    Conversation,
    Message,
    Run,
    new_id,
    utc_now_iso,
)

READ_ROLES = frozenset({"owner", "admin", "member", "viewer"})
WRITE_ROLES = frozenset({"owner", "admin", "member"})
APPROVAL_ROLES = frozenset({"owner", "admin"})


def authorize(principal: Principal, roles: frozenset[str] = READ_ROLES) -> None:
    if principal.role not in roles:
        raise HTTPException(status_code=403, detail="Role is not permitted")


async def get_agent(
    session: AsyncSession, principal: Principal, agent_id: str, *, write: bool = False
) -> Agent:
    authorize(principal, WRITE_ROLES if write else READ_ROLES)
    row = (
        await session.execute(
            select(Agent).where(
                Agent.id == agent_id, Agent.organization_id == principal.organization_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return row


async def list_agents(session: AsyncSession, principal: Principal) -> Sequence[Agent]:
    authorize(principal)
    return (
        (
            await session.execute(
                select(Agent)
                .where(Agent.organization_id == principal.organization_id)
                .order_by(Agent.created_at.asc())
            )
        )
        .scalars()
        .all()
    )


async def list_versions(
    session: AsyncSession, principal: Principal, agent_id: str
) -> Sequence[AgentVersion]:
    await get_agent(session, principal, agent_id)
    return (
        (
            await session.execute(
                select(AgentVersion)
                .where(
                    AgentVersion.organization_id == principal.organization_id,
                    AgentVersion.agent_id == agent_id,
                )
                .order_by(AgentVersion.version.asc())
            )
        )
        .scalars()
        .all()
    )


async def get_conversation(
    session: AsyncSession, principal: Principal, conversation_id: str, *, write: bool = False
) -> Conversation:
    authorize(principal, WRITE_ROLES if write else READ_ROLES)
    row = (
        await session.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return row


async def list_conversations(session: AsyncSession, principal: Principal) -> Sequence[Conversation]:
    authorize(principal)
    return (
        (
            await session.execute(
                select(Conversation)
                .where(Conversation.organization_id == principal.organization_id)
                .order_by(Conversation.created_at.asc())
            )
        )
        .scalars()
        .all()
    )


async def list_messages(
    session: AsyncSession, principal: Principal, conversation_id: str
) -> Sequence[Message]:
    await get_conversation(session, principal, conversation_id)
    return (
        (
            await session.execute(
                select(Message)
                .where(
                    Message.organization_id == principal.organization_id,
                    Message.conversation_id == conversation_id,
                )
                .order_by(Message.created_at.asc(), Message.id.asc())
            )
        )
        .scalars()
        .all()
    )


async def get_run(
    session: AsyncSession, principal: Principal, run_id: str, *, write: bool = False
) -> Run:
    authorize(principal, WRITE_ROLES if write else READ_ROLES)
    row = (
        await session.execute(
            select(Run).where(Run.id == run_id, Run.organization_id == principal.organization_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return row


async def list_runs(session: AsyncSession, principal: Principal) -> Sequence[Run]:
    authorize(principal)
    return (
        (
            await session.execute(
                select(Run)
                .where(Run.organization_id == principal.organization_id)
                .order_by(Run.created_at.desc(), Run.id.desc())
            )
        )
        .scalars()
        .all()
    )


async def get_approval(
    session: AsyncSession, principal: Principal, approval_id: str, *, decide: bool = False
) -> Approval:
    authorize(principal, APPROVAL_ROLES if decide else READ_ROLES)
    row = (
        await session.execute(
            select(Approval).where(
                Approval.id == approval_id, Approval.organization_id == principal.organization_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Approval not found")
    return row


async def list_approvals(session: AsyncSession, principal: Principal) -> Sequence[Approval]:
    authorize(principal)
    return (
        (
            await session.execute(
                select(Approval)
                .where(Approval.organization_id == principal.organization_id)
                .order_by(Approval.created_at.desc())
            )
        )
        .scalars()
        .all()
    )


async def resolve_or_create_conversation(
    session: AsyncSession,
    principal: Principal,
    conversation_id: str,
    *,
    write: bool = False,
) -> Conversation:
    authorize(principal, WRITE_ROLES if write else READ_ROLES)
    organization_id = principal.organization_id
    if conversation_id == "default":
        stmt = (
            select(Conversation)
            .where(Conversation.organization_id == organization_id)
            .order_by(Conversation.created_at.asc())
            .limit(1)
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            return existing

        # Resolving this alias may create an agent and conversation, even on GET.
        authorize(principal, WRITE_ROLES)
        agent_stmt = (
            select(Agent)
            .where(Agent.organization_id == organization_id)
            .order_by(Agent.created_at.asc())
            .limit(1)
        )
        agent = (await session.execute(agent_stmt)).scalar_one_or_none()
        if agent is None:
            now = utc_now_iso()
            agent = Agent(
                id=new_id("agent"),
                organization_id=organization_id,
                name="Default Assistant",
                goal="Assist the owner.",
                runtime="native",
                current_version=1,
                created_at=now,
                updated_at=now,
            )
            session.add(agent)
            await session.flush()
            session.add(
                AgentVersion(
                    id=new_id("aver"),
                    organization_id=organization_id,
                    agent_id=agent.id,
                    version=1,
                    config_json='{"name":"Default Assistant","runtime":"native"}',
                    created_at=now,
                )
            )
        conv = Conversation(
            id=new_id("conv"),
            organization_id=organization_id,
            agent_id=agent.id,
            title="General Chat",
            created_at=utc_now_iso(),
        )
        session.add(conv)
        await session.commit()
        return conv

    return await get_conversation(session, principal, conversation_id, write=write)

"""Conversations, chat messages, runs, event outbox timeline, and Live Browser resume routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api import state as app_state
from backend.app.api.deps import Principal, get_current_principal, require_roles
from backend.app.core.db import get_db_session
from backend.app.core.security import sanitize_untrusted_content
from backend.app.models import (
    Agent,
    AgentVersion,
    BrowserSession,
    Conversation,
    Message,
    Run,
    new_id,
    utc_now_iso,
)
from backend.app.runtimes.base import EmergencyStopActiveError, RunSpec

router = APIRouter(tags=["runs", "conversations"])


class CreateConversationBody(BaseModel):
    agent_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)


class SendMessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=120_000)
    autonomy_level: int | None = Field(default=None, ge=0, le=3)


class CreateRunBody(BaseModel):
    agent_id: str = Field(min_length=1, max_length=64)
    prompt: str = Field(min_length=1, max_length=120_000)
    conversation_id: str | None = None
    autonomy_level: int | None = Field(default=None, ge=0, le=3)


def _serialize_conversation(row: Conversation) -> dict[str, Any]:
    return {
        "id": row.id,
        "agent_id": row.agent_id,
        "title": row.title,
        "created_at": row.created_at,
    }


def _serialize_message(row: Message, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": row.id,
        "conversation_id": row.conversation_id,
        "role": row.role,
        "content": row.content,
        "created_at": row.created_at,
    }
    if row.run_id is not None:
        out["run_id"] = row.run_id
    if row.tool_name is not None:
        out["tool_name"] = row.tool_name
    if extra:
        out.update(extra)
    return out


def _serialize_run(row: Run) -> dict[str, Any]:
    return {
        "id": row.id,
        "agent_id": row.agent_id,
        "agent_version_id": row.agent_version_id,
        "conversation_id": row.conversation_id,
        "status": row.status,
        "autonomy_level": row.autonomy_level,
        "output_text": row.output_text,
        "error_message": row.error_message,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


async def _resolve_or_create_conversation(
    session: AsyncSession,
    organization_id: str,
    conversation_id: str,
) -> Conversation:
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

    found = await session.get(Conversation, conversation_id)
    if found is None or found.organization_id != organization_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return found


@router.get("/api/conversations")
async def list_conversations(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = (
        select(Conversation)
        .where(Conversation.organization_id == principal.organization_id)
        .order_by(Conversation.created_at.asc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_conversation(row) for row in rows]


@router.post("/api/conversations", status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: CreateConversationBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    agent = await session.get(Agent, body.agent_id)
    if agent is None or agent.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Agent not found")
    conv = Conversation(
        id=new_id("conv"),
        organization_id=principal.organization_id,
        agent_id=agent.id,
        title=sanitize_untrusted_content(body.title.strip(), max_length=255),
        created_at=utc_now_iso(),
    )
    session.add(conv)
    await session.commit()
    return _serialize_conversation(conv)


@router.get("/api/conversations/{conversation_id}/messages")
async def list_messages(
    conversation_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    conv = await _resolve_or_create_conversation(
        session, principal.organization_id, conversation_id
    )
    stmt = (
        select(Message)
        .where(
            Message.organization_id == principal.organization_id,
            Message.conversation_id == conv.id,
        )
        .order_by(Message.created_at.asc(), Message.id.asc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_message(row) for row in rows]


@router.post("/api/conversations/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
async def send_message(
    conversation_id: str,
    body: SendMessageBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    conv = await _resolve_or_create_conversation(
        session, principal.organization_id, conversation_id
    )
    clean_content = sanitize_untrusted_content(body.content.strip(), max_length=120_000)
    user_msg = Message(
        id=new_id("msg"),
        organization_id=principal.organization_id,
        conversation_id=conv.id,
        role="user",
        content=clean_content,
        created_at=utc_now_iso(),
    )
    session.add(user_msg)
    await session.commit()

    runtime = app_state.services.build_runtime()
    try:
        handle = await runtime.start(
            RunSpec(
                organization_id=principal.organization_id,
                agent_id=conv.agent_id,
                prompt=clean_content,
                conversation_id=conv.id,
                autonomy_level=body.autonomy_level,
                actor_id=principal.user_id,
            )
        )
    except EmergencyStopActiveError as exc:
        raise HTTPException(status_code=423, detail=str(exc)) from exc

    return _serialize_message(
        user_msg,
        extra={
            "run_id": handle.run_id,
            "run_status": handle.status,
            "pending_approval_id": handle.pending_approval_id,
        },
    )


@router.get("/api/runs")
async def list_runs(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = (
        select(Run)
        .where(Run.organization_id == principal.organization_id)
        .order_by(Run.created_at.desc(), Run.id.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_run(row) for row in rows]


@router.post("/api/runs", status_code=status.HTTP_201_CREATED)
async def create_run(
    body: CreateRunBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    agent = await session.get(Agent, body.agent_id)
    if agent is None or agent.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Agent not found")

    runtime = app_state.services.build_runtime()
    try:
        handle = await runtime.start(
            RunSpec(
                organization_id=principal.organization_id,
                agent_id=agent.id,
                prompt=body.prompt,
                conversation_id=body.conversation_id,
                autonomy_level=body.autonomy_level,
                actor_id=principal.user_id,
            )
        )
    except EmergencyStopActiveError as exc:
        raise HTTPException(status_code=423, detail=str(exc)) from exc

    run_row = await session.get(Run, handle.run_id)
    assert run_row is not None
    await session.refresh(run_row)
    return _serialize_run(run_row)


@router.get("/api/runs/{run_id}")
async def get_run(
    run_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await session.get(Run, run_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Run not found")
    return _serialize_run(row)


@router.get("/api/runs/{run_id}/events")
async def get_run_events(
    run_id: str,
    after_sequence: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    row = await session.get(Run, run_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Run not found")
    return await app_state.services.event_service.list_events(
        session,
        organization_id=principal.organization_id,
        run_id=run_id,
        after_sequence=after_sequence,
    )


@router.post("/api/runs/{run_id}/cancel")
async def cancel_run(
    run_id: str,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await session.get(Run, run_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Run not found")
    runtime = app_state.services.build_runtime()
    await runtime.cancel(run_id)
    await session.refresh(row)
    return _serialize_run(row)


@router.post("/api/runs/{run_id}/resume")
async def resume_run(
    run_id: str,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await session.get(Run, run_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Run not found")

    # Clear WAITING_FOR_USER tabs in this organization after human resolution in Live Browser.
    bs_stmt = select(BrowserSession).where(
        BrowserSession.organization_id == principal.organization_id
    )
    for bs_row in (await session.execute(bs_stmt)).scalars().all():
        try:
            tab = app_state.services.bridge.get_tab(bs_row.id)
            if tab.state == "WAITING_FOR_USER":
                app_state.services.bridge.resolve_waiting_for_user(bs_row.id)
                bs_row.state = "READY"
                bs_row.agent_page_state = "ready"
        except KeyError:
            pass
    await session.commit()

    runtime = app_state.services.build_runtime()
    try:
        await runtime.resume(run_id, {"actor_id": principal.user_id})
    except EmergencyStopActiveError as exc:
        raise HTTPException(status_code=423, detail=str(exc)) from exc

    updated = await session.get(Run, run_id)
    assert updated is not None
    await session.refresh(updated)
    return _serialize_run(updated)

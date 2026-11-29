"""Conversations, chat messages, runs, event outbox timeline, and Live Browser resume routes."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api import state as app_state
from backend.app.api.deps import ApiErrorException, Principal, get_current_principal, require_roles
from backend.app.core.db import get_db_session
from backend.app.core.security import sanitize_untrusted_content
from backend.app.models import (
    Agent,
    AgentVersion,
    BrowserSession,
    Conversation,
    Event,
    Message,
    Run,
    SystemState,
    new_id,
    utc_now_iso,
)
from backend.app.runtimes.base import EmergencyStopActiveError, RunSpec
from backend.app.services import event_service
from backend.app.services.run_access import authorize_run_creation

router = APIRouter(tags=["runs", "conversations"])


class CreateConversationBody(BaseModel):
    agent_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)


class SendMessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=120_000)
    autonomy_level: int | None = Field(default=None, ge=0, le=3)


class CreateRunBody(BaseModel):
    agent_id: str = Field(min_length=1, max_length=64)
    prompt: str | None = Field(default=None, max_length=120_000)
    directive: str | None = Field(default=None, max_length=120_000)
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


async def _is_org_kill_switch_engaged(
    session: AsyncSession, org_id: str
) -> tuple[bool, str | None]:
    for key in (f"emergency_stop:{org_id}", "emergency_stop"):
        row = await session.get(SystemState, key)
        if row is not None:
            data = json.loads(row.value_json or "{}")
            if bool(data.get("engaged", False)):
                reason = data.get("reason")
                return True, str(reason) if reason is not None else None
    return False, None


@router.get("/api/runs")
async def list_runs(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> Any:
    stmt = (
        select(Run)
        .where(Run.organization_id == principal.organization_id)
        .order_by(Run.created_at.desc(), Run.id.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    items = [_serialize_run(row) for row in rows]
    if getattr(request.app.state, "conformance_mode", False):
        return {"items": items, "total": len(items)}
    return items


@router.post("/api/runs", status_code=status.HTTP_201_CREATED)
async def create_run(
    body: CreateRunBody,
    request: Request,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    conformance_mode = bool(getattr(request.app.state, "conformance_mode", False))
    engaged, reason = await _is_org_kill_switch_engaged(session, principal.organization_id)
    if engaged:
        status_code = 409 if conformance_mode else 423
        raise ApiErrorException(
            status_code,
            "emergency_stop_engaged",
            f"Global emergency stop is engaged: {reason or 'halted'}",
        )

    agent = await authorize_run_creation(
        session,
        principal=principal,
        agent_id=body.agent_id,
        conversation_id=body.conversation_id,
    )

    if body.directive is not None and body.prompt is None:
        clean_dir = sanitize_untrusted_content(body.directive, max_length=120_000)
        now = utc_now_iso()
        run_row = Run(
            id=new_id("run"),
            organization_id=principal.organization_id,
            agent_id=agent.id,
            status="created",
            source_runtime=agent.runtime,
            autonomy_level=body.autonomy_level if body.autonomy_level is not None else 3,
            input_prompt=clean_dir,
            checkpoint_json="{}",
            created_at=now,
            updated_at=now,
        )
        session.add(run_row)
        await session.flush()
        evt = await event_service.append_event(
            session,
            organization_id=principal.organization_id,
            run_id=run_row.id,
            agent_id=agent.id,
            event_type="run.created",
            payload={"directive_length": len(clean_dir)},
        )
        await session.commit()
        return {**_serialize_run(run_row), "last_sequence": evt.sequence}

    effective_prompt = body.prompt if body.prompt is not None else (body.directive or "")
    if not effective_prompt.strip():
        raise HTTPException(status_code=422, detail="prompt or directive is required")

    runtime = app_state.services.build_runtime(getattr(request.app.state, "session_factory", None))
    try:
        handle = await runtime.start(
            RunSpec(
                organization_id=principal.organization_id,
                agent_id=agent.id,
                prompt=effective_prompt,
                conversation_id=body.conversation_id,
                autonomy_level=body.autonomy_level,
                actor_id=principal.user_id,
            )
        )
    except EmergencyStopActiveError as exc:
        raise ApiErrorException(423, "emergency_stop_engaged", str(exc)) from exc

    run_row_opt = await session.get(Run, handle.run_id)
    assert run_row_opt is not None
    await session.refresh(run_row_opt)
    return _serialize_run(run_row_opt)


@router.get("/api/runs/{run_id}")
async def get_run(
    run_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await session.get(Run, run_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Run not found")
    max_seq = int(
        (
            await session.execute(
                select(func.coalesce(func.max(Event.sequence), 0)).where(Event.run_id == run_id)
            )
        ).scalar_one()
    )
    return {**_serialize_run(row), "last_sequence": max_seq}


@router.post("/api/runs/{run_id}/start")
async def start_run_lifecycle(
    run_id: str,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    engaged, reason = await _is_org_kill_switch_engaged(session, principal.organization_id)
    if engaged:
        raise ApiErrorException(
            409,
            "emergency_stop_engaged",
            f"Global emergency stop is engaged: {reason or 'halted'}",
        )
    row = await session.get(Run, run_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Run not found")
    row.status = "running"
    row.updated_at = utc_now_iso()
    evt = await event_service.append_event(
        session,
        organization_id=principal.organization_id,
        run_id=row.id,
        agent_id=row.agent_id,
        event_type="run.started",
        payload={"agent_id": row.agent_id},
    )
    await session.commit()
    return {**_serialize_run(row), "last_sequence": evt.sequence}


@router.post("/api/runs/{run_id}/pause")
async def pause_run_lifecycle(
    run_id: str,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await session.get(Run, run_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Run not found")
    row.status = "paused"
    row.updated_at = utc_now_iso()
    evt = await event_service.append_event(
        session,
        organization_id=principal.organization_id,
        run_id=row.id,
        agent_id=row.agent_id,
        event_type="run.paused",
        payload={},
    )
    await session.commit()
    return {**_serialize_run(row), "last_sequence": evt.sequence}


@router.post("/api/runs/{run_id}/complete")
async def complete_run_lifecycle(
    run_id: str,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await session.get(Run, run_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Run not found")
    row.status = "completed"
    row.updated_at = utc_now_iso()
    evt = await event_service.append_event(
        session,
        organization_id=principal.organization_id,
        run_id=row.id,
        agent_id=row.agent_id,
        event_type="run.completed",
        payload={},
    )
    await session.commit()
    return {**_serialize_run(row), "last_sequence": evt.sequence}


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
    request: Request,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await session.get(Run, run_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Run not found")

    if row.status == "paused" and row.checkpoint_json == "{}":
        row.status = "running"
        row.updated_at = utc_now_iso()
        evt = await event_service.append_event(
            session,
            organization_id=principal.organization_id,
            run_id=row.id,
            agent_id=row.agent_id,
            event_type="run.resumed",
            payload={},
        )
        await session.commit()
        return {**_serialize_run(row), "last_sequence": evt.sequence}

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

    runtime = app_state.services.build_runtime(getattr(request.app.state, "session_factory", None))
    try:
        await runtime.resume(run_id, {"actor_id": principal.user_id})
    except EmergencyStopActiveError as exc:
        raise HTTPException(status_code=423, detail=str(exc)) from exc

    updated = await session.get(Run, run_id)
    assert updated is not None
    await session.refresh(updated)
    return _serialize_run(updated)

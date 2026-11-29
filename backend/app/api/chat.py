"""Canonical chat API surface: conversations, messages, and ``send_chat_message``.

Ownership (AATM-90e02f15): the chat contract documented in ``docs/API.md`` has
exactly one implementation. The conversation and message routes used to live
inside ``backend/app/api/routes_runs.py``; they now live here so the chat
surface can be read, reviewed, and tested on its own.

Contract summary (docs/API.md):

* ``GET /api/conversations`` — the caller's organization conversations.
* ``POST /api/conversations`` — create a conversation for one of the caller's
  agents.
* ``GET /api/conversations/{id}/messages`` — the messages of a conversation,
  oldest first.
* ``POST /api/conversations/{id}/messages`` — ``send_chat_message``: persist
  the user message, start the agent run that answers it, and answer with the
  stored message plus the run handle (``run_id``, ``run_status`` and
  ``pending_approval_id``).

``{id}`` accepts the ``default`` alias: it resolves to the organization's
first conversation, creating one (and its default agent) when the organization
has none. Resolving that alias may write, so it requires a write-capable role.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api import state as app_state
from backend.app.api.deps import Principal, get_current_principal, require_roles
from backend.app.core.db import get_db_session
from backend.app.core.security import sanitize_untrusted_content
from backend.app.models import Conversation, Message, new_id, utc_now_iso
from backend.app.runtimes.base import EmergencyStopActiveError, RunSpec
from backend.app.services import resource_access

router = APIRouter(tags=["chat"])
#: Explicit alias so the app wiring can name the chat surface unambiguously.
chat_router = router


class CreateConversationBody(BaseModel):
    agent_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)


class SendMessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=120_000)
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


@router.get("/api/conversations")
async def list_conversations(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    rows = await resource_access.list_conversations(session, principal)
    return [_serialize_conversation(row) for row in rows]


@router.post("/api/conversations", status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: CreateConversationBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    agent = await resource_access.get_agent(session, principal, body.agent_id, write=True)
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
    conv = await resource_access.resolve_or_create_conversation(session, principal, conversation_id)
    rows = await resource_access.list_messages(session, principal, conv.id)
    return [_serialize_message(row) for row in rows]


@router.post("/api/conversations/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
async def send_chat_message(
    conversation_id: str,
    body: SendMessageBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Store the user message and start the agent run that answers it."""
    conv = await resource_access.resolve_or_create_conversation(
        session, principal, conversation_id, write=True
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


#: Backwards-compatible alias for the pre-rename route handler name.
send_message = send_chat_message

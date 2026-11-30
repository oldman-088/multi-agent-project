"""Chat message endpoint matching the public API contract in ``docs/API.md``."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api import state as app_state
from backend.app.api.deps import Principal, require_roles
from backend.app.core.db import get_db_session
from backend.app.core.security import sanitize_untrusted_content
from backend.app.models import Conversation, Message, new_id, utc_now_iso
from backend.app.runtimes.base import EmergencyStopActiveError, RunSpec
from backend.app.services import resource_access

router = APIRouter(tags=["conversations", "chat"])


class SendMessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=120_000)
    autonomy_level: int | None = Field(default=None, ge=0, le=3)

    @field_validator("content")
    @classmethod
    def require_non_blank_content(cls, content: str) -> str:
        """Reject whitespace-only messages before resolving/creating a conversation."""
        content = content.strip()
        if not content:
            raise ValueError("content must contain non-whitespace characters")
        return content


def serialize_message(row: Message, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a stable message representation for both sends and history reads."""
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


@router.post(
    "/api/conversations/{conversation_id}/messages",
    status_code=status.HTTP_201_CREATED,
)
async def send_chat_message(
    conversation_id: str,
    body: SendMessageBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Persist a user message and start its agent run.

    The returned resource is the accepted user message, with run metadata attached;
    the assistant response is delivered through the run event stream and history.
    """
    clean_content = sanitize_untrusted_content(body.content, max_length=120_000)
    if not clean_content:
        raise HTTPException(
            status_code=422,
            detail="content must contain non-whitespace characters",
        )

    conv: Conversation = await resource_access.resolve_or_create_conversation(
        session, principal, conversation_id, write=True
    )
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

    # Keep the run relationship in persisted chat history as well as in this
    # response so callers can recover the run after a page reload.
    user_msg.run_id = handle.run_id
    await session.commit()
    return serialize_message(
        user_msg,
        extra={
            "run_status": handle.status,
            "pending_approval_id": handle.pending_approval_id,
        },
    )

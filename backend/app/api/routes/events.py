"""Authenticated, tenant-scoped run event replay."""

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api import state as app_state
from backend.app.api.deps import Principal, get_current_principal
from backend.app.core.db import get_db_session
from backend.app.services import resource_access

router = APIRouter(tags=["events"])


@router.get("/api/runs/{run_id}/events")
async def get_run_events(
    run_id: str,
    after_sequence: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    await resource_access.get_run(session, principal, run_id)
    return await app_state.services.event_service.list_events(
        session,
        organization_id=principal.organization_id,
        run_id=run_id,
        after_sequence=after_sequence,
    )

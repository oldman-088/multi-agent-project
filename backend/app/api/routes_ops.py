"""Approvals inbox, Action Policies, Audit Logs, Missions, and Global Emergency Stop routes."""

from __future__ import annotations

import json
from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api import state as app_state
from backend.app.api.deps import Principal, get_current_principal, require_roles
from backend.app.core.db import get_db_session
from backend.app.core.security import SecurityViolationError, sanitize_untrusted_content
from backend.app.models import Approval, AuditLog, Mission, MissionTask, new_id, utc_now_iso
from backend.app.runtimes.base import EmergencyStopActiveError
from backend.app.runtimes.native_react import (
    clear_emergency_stop,
    engage_emergency_stop,
    is_emergency_stop_engaged,
)
from orchestrator.engine import OrchestrationEngine
from orchestrator.manifest import ManifestError

router = APIRouter(tags=["approvals", "policies", "missions", "system"])


class ApprovalDecisionBody(BaseModel):
    decision: str | None = Field(default=None, pattern=r"^(approved|rejected)$")
    approve: bool | None = None
    reason: str | None = Field(default=None, max_length=1000)


class SavePolicyBody(BaseModel):
    rules: list[dict[str, Any]]
    host_execution_enabled: bool = False
    confirmation_phrase: str | None = None


class CreateMissionBody(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    directive: str = Field(min_length=1, max_length=20_000)
    manifest: dict[str, Any] | None = None


class EmergencyStopBody(BaseModel):
    reason: str = Field(default="Owner activated emergency stop", max_length=500)


def _serialize_approval(row: Approval) -> dict[str, Any]:
    return {
        "id": row.id,
        "run_id": row.run_id,
        "agent_id": row.agent_id,
        "tool_name": row.tool_name,
        "tool_slug": row.tool_name,
        "action_type": row.action_type,
        "arguments": json.loads(row.arguments_json),
        "status": row.status,
        "decided_by": row.decided_by,
        "reason": row.reason,
        "decided_at": row.decided_at,
        "created_at": row.created_at,
    }


@router.get("/api/approvals")
async def list_approvals(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> Any:
    stmt = (
        select(Approval)
        .where(Approval.organization_id == principal.organization_id)
        .order_by(Approval.created_at.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    items = [_serialize_approval(row) for row in rows]
    if getattr(request.app.state, "conformance_mode", False):
        return {"items": items, "total": len(items)}
    return items


@router.get("/api/approvals/{approval_id}")
async def get_approval(
    approval_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await session.get(Approval, approval_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Approval not found")
    return _serialize_approval(row)


@router.post("/api/approvals/{approval_id}/decide")
async def decide_approval(
    approval_id: str,
    body: ApprovalDecisionBody,
    request: Request,
    principal: Principal = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await session.get(Approval, approval_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Approval not found")
    if row.status != "pending":
        raise HTTPException(status_code=409, detail=f"Approval is already {row.status}")

    resolved_decision = body.decision
    if resolved_decision is None:
        if body.approve is True:
            resolved_decision = "approved"
        elif body.approve is False:
            resolved_decision = "rejected"
        else:
            raise HTTPException(status_code=422, detail="Provide decision or approve")

    if row.run_id is not None:
        engaged, stop_reason = await is_emergency_stop_engaged(session)
        if engaged:
            raise HTTPException(
                status_code=423,
                detail=f"Cannot resume while emergency stop is engaged: {stop_reason}",
            )

    # Atomically claim the pending approval so concurrent callers cannot both win
    # and resume/execute the gated tool more than once.
    now = utc_now_iso()
    values: dict[str, Any] = {
        "status": resolved_decision,
        "decided_by": principal.user_id,
        "decided_at": now,
    }
    if body.reason is not None:
        values["reason"] = sanitize_untrusted_content(body.reason, max_length=1000)

    claim_stmt = (
        update(Approval)
        .where(
            Approval.id == approval_id,
            Approval.organization_id == principal.organization_id,
            Approval.status == "pending",
        )
        .values(**values)
    )
    claim_result = cast(CursorResult[Any], await session.execute(claim_stmt))
    await session.commit()
    if (claim_result.rowcount or 0) == 0:
        session.expire_all()
        latest = await session.get(Approval, approval_id)
        if latest is None or latest.organization_id != principal.organization_id:
            raise HTTPException(status_code=404, detail="Approval not found")
        raise HTTPException(status_code=409, detail=f"Approval is already {latest.status}")

    await session.refresh(row)

    if row.run_id is not None:
        runtime = app_state.services.build_runtime(
            getattr(request.app.state, "session_factory", None)
        )
        try:
            await runtime.resume(
                row.run_id,
                {"approval_decision": resolved_decision, "actor_id": principal.user_id},
            )
        except EmergencyStopActiveError as exc:
            raise HTTPException(status_code=423, detail=str(exc)) from exc
        await session.refresh(row)

    return _serialize_approval(row)


@router.put("/api/policies/{autonomy_level}")
async def update_action_policy(
    autonomy_level: int,
    body: SavePolicyBody,
    principal: Principal = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    if autonomy_level not in {0, 1, 2, 3}:
        raise HTTPException(status_code=422, detail="autonomy_level must be 0, 1, 2, or 3")
    try:
        policy = await app_state.services.policy_service.save_policy(
            session,
            organization_id=principal.organization_id,
            actor_id=principal.user_id,
            autonomy_level=autonomy_level,
            rules=body.rules,
            host_execution_enabled=body.host_execution_enabled,
            confirmation_phrase=body.confirmation_phrase,
        )
    except SecurityViolationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return {
        "id": policy.id,
        "autonomy_level": policy.autonomy_level,
        "version": policy.version,
        "rules": json.loads(policy.rules_json),
        "host_execution_enabled": policy.host_execution_enabled,
        "created_at": policy.created_at,
    }


@router.get("/api/audit-logs")
async def list_audit_logs(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = (
        select(AuditLog)
        .where(AuditLog.organization_id == principal.organization_id)
        .order_by(AuditLog.created_at.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [
        {
            "id": r.id,
            "actor_id": r.actor_id,
            "run_id": r.run_id,
            "action": r.action,
            "decision": r.decision,
            "details": json.loads(r.details_json),
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.post("/api/missions", status_code=status.HTTP_201_CREATED)
async def create_mission(
    body: CreateMissionBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    engaged, reason = await is_emergency_stop_engaged(session)
    if engaged:
        raise HTTPException(
            status_code=423,
            detail=f"Global emergency stop is engaged: {reason or 'halted'}",
        )

    directive = sanitize_untrusted_content(body.directive.strip(), max_length=20_000)
    engine = OrchestrationEngine()
    try:
        report = await engine.execute_mission(directive, body.manifest)
    except ManifestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    now = utc_now_iso()
    mission = Mission(
        id=new_id("msn"),
        organization_id=principal.organization_id,
        title=sanitize_untrusted_content(body.title.strip(), max_length=255),
        directive=directive,
        status=report.status,
        assumptions_json=json.dumps(report.assumptions, ensure_ascii=False),
        warnings_json=json.dumps(report.warnings, ensure_ascii=False),
        report_json=json.dumps(report.to_dict(), ensure_ascii=False),
        created_at=now,
        updated_at=now,
    )
    session.add(mission)
    await session.flush()

    for rec in report.tasks.values():
        session.add(
            MissionTask(
                id=new_id("tsk"),
                organization_id=principal.organization_id,
                mission_id=mission.id,
                manifest_task_id=rec.task.id,
                title=rec.task.title,
                assignee=rec.task.assignee,
                status=rec.status,
                dependencies_json=json.dumps(list(rec.task.dependencies)),
                attempts=rec.attempts,
                replan_count=rec.replan_count,
                output_text=rec.output,
                review_verdict_json=(
                    json.dumps(rec.review_verdict) if rec.review_verdict else None
                ),
                created_at=now,
                updated_at=now,
            )
        )
    await session.commit()
    return {
        "id": mission.id,
        "title": mission.title,
        "directive": mission.directive,
        "status": mission.status,
        "assumptions": report.assumptions,
        "warnings": report.warnings,
        "report": report.to_dict(),
        "created_at": mission.created_at,
    }


@router.get("/api/missions")
async def list_missions(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = (
        select(Mission)
        .where(Mission.organization_id == principal.organization_id)
        .order_by(Mission.created_at.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [
        {
            "id": r.id,
            "title": r.title,
            "directive": r.directive,
            "status": r.status,
            "assumptions": json.loads(r.assumptions_json),
            "warnings": json.loads(r.warnings_json),
            "report": json.loads(r.report_json),
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/api/system/emergency-stop")
async def get_emergency_stop_state(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    _ = principal
    engaged, reason = await is_emergency_stop_engaged(session)
    return {"engaged": engaged, "reason": reason}


@router.post("/api/system/emergency-stop")
async def activate_emergency_stop(
    body: EmergencyStopBody | None = None,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    reason = sanitize_untrusted_content(
        (body.reason if body else "Owner activated emergency stop"), max_length=500
    )
    result = await engage_emergency_stop(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.user_id,
        reason=reason,
        event_service=app_state.services.event_service,
    )
    await session.commit()
    return result


@router.post("/api/system/emergency-stop/clear")
async def deactivate_emergency_stop(
    principal: Principal = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    result = await clear_emergency_stop(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.user_id,
    )
    await session.commit()
    return result

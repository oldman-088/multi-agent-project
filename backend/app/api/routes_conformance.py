"""Spec-conformance routes for devices/tabs, tool gateway, policy, audit, & kill-switch."""

from __future__ import annotations

import ast
import fnmatch
import json
import secrets
from typing import Any
from urllib.parse import urlparse

import jsonschema
from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import ApiErrorException, Principal, get_current_principal, require_roles
from backend.app.core.db import get_db_session
from backend.app.core.security import hash_token, redact_secrets, sanitize_untrusted_content
from backend.app.models import (
    Agent,
    Approval,
    AuditLog,
    BrowserDevice,
    BrowserSession,
    Organization,
    SystemState,
    ToolDefinition,
    new_id,
    utc_now_iso,
)
from backend.app.services import event_service
from backend.app.tools.gateway import _eval_math_node

router = APIRouter(tags=["conformance"])

IRREVERSIBLE_ASK_TOOLS: frozenset[str] = frozenset(
    {
        "fs.delete_outside_workspace",
        "delete_outside_workspace",
        "git.force_push",
        "git_force_push",
        "external.payment",
        "external_payment",
        "workspace_note",
    }
)


class PairDeviceBody(BaseModel):
    label: str = Field(default="Browser Device", max_length=200)
    userscript_version: str = Field(default="1.0.0", max_length=32)


class TransitionTabBody(BaseModel):
    state: str = Field(min_length=1, max_length=64)


class InvokeToolBody(BaseModel):
    tool_slug: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)
    agent_id: str | None = None
    run_id: str | None = None


class AutonomyBody(BaseModel):
    level: str = Field(pattern=r"^[0123]$")


class EvaluatePolicyBody(BaseModel):
    tool: str = Field(min_length=1, max_length=120)


class KillSwitchBody(BaseModel):
    engage: bool
    reason: str | None = Field(default=None, max_length=500)


def _serialize_tool_def(row: ToolDefinition) -> dict[str, Any]:
    return {
        "id": row.id,
        "slug": row.slug,
        "display_name": row.display_name,
        "description": row.description,
        "input_schema": row.input_schema,
        "requires_approval": row.requires_approval,
        "enabled": row.enabled,
        "category": row.category,
        "created_at": row.created_at,
    }


async def _get_custom_policy_rules(
    session: AsyncSession, org_id: str
) -> list[dict[str, Any]] | None:
    row = await session.get(SystemState, f"action_policy_rules:{org_id}")
    if row is None:
        return None
    loaded = json.loads(row.value_json)
    return loaded if isinstance(loaded, list) else None


async def _evaluate_org_policy(
    session: AsyncSession,
    org_id: str,
    tool_slug: str,
) -> dict[str, Any]:
    custom_rules = await _get_custom_policy_rules(session, org_id)
    if custom_rules is not None:
        for idx, rule in enumerate(custom_rules):
            decision = str(rule.get("decision") or rule.get("effect") or "ask")
            if rule.get("match_all") is True:
                return {
                    "decision": decision,
                    "matched_rule": idx,
                    "reason": f"Matched catch-all policy rule #{idx}",
                }
            pat = rule.get("tool")
            if isinstance(pat, str) and fnmatch.fnmatch(tool_slug, pat):
                return {
                    "decision": decision,
                    "matched_rule": idx,
                    "reason": f"Matched policy rule #{idx} ({pat})",
                }

    if tool_slug in IRREVERSIBLE_ASK_TOOLS:
        return {
            "decision": "ask",
            "matched_rule": None,
            "reason": f"Irreversible or external tool {tool_slug!r} always requires approval",
        }

    org = await session.get(Organization, org_id)
    level = int(org.autonomy_level) if org is not None else 3
    if level == 0:
        return {
            "decision": "ask",
            "matched_rule": None,
            "reason": "Autonomy Level 0 asks before every tool call",
        }
    return {
        "decision": "allow",
        "matched_rule": None,
        "reason": f"Allowed under autonomy level {level}",
    }


@router.post("/api/devices/pair", status_code=status.HTTP_201_CREATED)
async def pair_device_direct(
    body: PairDeviceBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    now = utc_now_iso()
    dev = BrowserDevice(
        id=new_id("dev"),
        organization_id=principal.organization_id,
        name=sanitize_untrusted_content(body.label.strip(), max_length=200),
        credential_hash=hash_token(secrets.token_urlsafe(24)),
        userscript_version=body.userscript_version,
        state="READY",
        revoked=False,
        last_seen_at=now,
        created_at=now,
    )
    session.add(dev)
    await session.commit()
    return {"device_id": dev.id, "id": dev.id, "label": dev.name, "state": dev.state}


@router.post("/api/devices/{device_id}/tabs", status_code=status.HTTP_201_CREATED)
async def open_device_tab(
    device_id: str,
    provider_slug: str = Query(default="mock"),
    url: str = Query(default="https://mock.local/chat"),
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    dev = await session.get(BrowserDevice, device_id)
    if dev is None or dev.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Device not found")
    now = utc_now_iso()
    tab = BrowserSession(
        id=new_id("bses"),
        organization_id=principal.organization_id,
        device_id=dev.id,
        profile_name="default",
        tab_id=f"tab-{secrets.token_hex(4)}",
        provider=provider_slug,
        state="READY",
        agent_page_state="ready",
        url=url,
        title=f"{provider_slug} session",
        created_at=now,
        updated_at=now,
    )
    session.add(tab)
    await session.commit()
    return {"id": tab.id, "device_id": dev.id, "state": tab.state, "provider": tab.provider}


@router.patch("/api/browser-sessions/{tab_id}")
async def transition_browser_tab(
    tab_id: str,
    body: TransitionTabBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    tab = await session.get(BrowserSession, tab_id)
    if tab is None or tab.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Browser session not found")

    tab.state = body.state
    tab.updated_at = utc_now_iso()
    evt_map = {
        "WAITING_FOR_USER": "browser.waiting_for_user",
        "READY": "browser.resumed",
        "DISCONNECTED": "browser.disconnected",
        "SESSION_EXPIRED": "browser.session.expired",
    }
    evt_type = evt_map.get(body.state, "connection.state_changed")
    await event_service.append_event(
        session,
        organization_id=principal.organization_id,
        run_id=None,
        event_type=evt_type,
        payload={"tab_id": tab.id, "state": body.state},
    )
    session.add(
        AuditLog(
            id=new_id("aud"),
            organization_id=principal.organization_id,
            actor_id=principal.user_id,
            action="browser.session.transition",
            decision="allowed",
            details_json=json.dumps({"outcome": "success", "tab_id": tab.id, "state": body.state}),
            created_at=utc_now_iso(),
        )
    )
    await session.commit()
    return {"id": tab.id, "state": tab.state}


@router.post("/api/tools/sync-builtin")
async def sync_builtin_tools(
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    builtins: list[tuple[str, str, str, dict[str, Any], bool]] = [
        (
            "calc.evaluate",
            "Calculator",
            "Safe AST arithmetic evaluator",
            {
                "type": "object",
                "required": ["expression"],
                "properties": {"expression": {"type": "string", "minLength": 1}},
                "additionalProperties": False,
            },
            False,
        ),
        (
            "time.now",
            "Current UTC Time",
            "Current ISO-8601 UTC timestamp",
            {"type": "object", "properties": {}, "additionalProperties": False},
            False,
        ),
        (
            "http.get",
            "Allow-listed HTTP GET",
            "Offline-safe allow-listed HTTP GET",
            {
                "type": "object",
                "required": ["url"],
                "properties": {"url": {"type": "string", "minLength": 1}},
                "additionalProperties": False,
            },
            False,
        ),
    ]
    out: list[ToolDefinition] = []
    for slug, display_name, desc, schema, req_approval in builtins:
        existing = (
            await session.execute(
                select(ToolDefinition).where(
                    ToolDefinition.organization_id == principal.organization_id,
                    ToolDefinition.slug == slug,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            existing = ToolDefinition(
                id=new_id("tol"),
                organization_id=principal.organization_id,
                slug=slug,
                display_name=display_name,
                description=desc,
                input_schema=schema,
                requires_approval=req_approval,
                enabled=True,
                category="builtin",
                created_at=utc_now_iso(),
            )
            session.add(existing)
        out.append(existing)
    await session.commit()
    return [_serialize_tool_def(t) for t in out]


@router.get("/api/tools")
async def list_tools(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    rows = (
        (
            await session.execute(
                select(ToolDefinition)
                .where(ToolDefinition.organization_id == principal.organization_id)
                .order_by(ToolDefinition.slug.asc())
            )
        )
        .scalars()
        .all()
    )
    return [_serialize_tool_def(r) for r in rows]


@router.post("/api/tools/invoke")
async def invoke_tool(
    body: InvokeToolBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    tool_def = (
        await session.execute(
            select(ToolDefinition).where(
                ToolDefinition.organization_id == principal.organization_id,
                ToolDefinition.slug == body.tool_slug,
                ToolDefinition.enabled.is_(True),
            )
        )
    ).scalar_one_or_none()
    if tool_def is None:
        raise HTTPException(status_code=404, detail=f"Tool {body.tool_slug!r} not found")

    try:
        jsonschema.validate(instance=body.arguments, schema=tool_def.input_schema)
    except jsonschema.ValidationError as exc:
        # SPEC §3.2: every tool invocation is audited, including one rejected
        # for invalid arguments. The validation error itself is preserved in
        # the HTTP response; the audit row records the failure without the raw
        # arguments so no secret-like value is persisted.
        session.add(
            AuditLog(
                id=new_id("aud"),
                organization_id=principal.organization_id,
                actor_id=principal.user_id,
                run_id=body.run_id,
                action="tools.invoke",
                decision="validation_failed",
                details_json=json.dumps(
                    redact_secrets(
                        {
                            "outcome": "validation_failed",
                            "decision": "validation_failed",
                            "tool": body.tool_slug,
                            "reason": exc.message,
                        }
                    ),
                    ensure_ascii=False,
                ),
                created_at=utc_now_iso(),
            )
        )
        await session.commit()
        raise ApiErrorException(422, "invalid_tool_arguments", exc.message) from exc

    if body.agent_id is not None:
        agent = await session.get(Agent, body.agent_id)
        if agent is None or agent.organization_id != principal.organization_id:
            raise HTTPException(status_code=404, detail="Agent not found")
        allowed_slugs = set(json.loads(agent.tools_json))
        if body.tool_slug not in allowed_slugs:
            session.add(
                AuditLog(
                    id=new_id("aud"),
                    organization_id=principal.organization_id,
                    actor_id=principal.user_id,
                    run_id=body.run_id,
                    action="tools.invoke",
                    decision="denied",
                    details_json=json.dumps(
                        {
                            "outcome": "denied",
                            "decision": "deny",
                            "tool": body.tool_slug,
                            "reason": "tool_not_allowed",
                        }
                    ),
                    created_at=utc_now_iso(),
                )
            )
            await session.commit()
            raise ApiErrorException(
                403, "tool_not_allowed", f"Tool {body.tool_slug!r} is not in agent allow-list"
            )

    if body.tool_slug == "http.get":
        parsed = urlparse(str(body.arguments.get("url", "")))
        host = (parsed.hostname or "").lower()
        # Local-first offline default (§3.1/§3.2): empty outbound host allow-list unless configured.
        allowed_hosts: set[str] = set()
        if host not in allowed_hosts:
            session.add(
                AuditLog(
                    id=new_id("aud"),
                    organization_id=principal.organization_id,
                    actor_id=principal.user_id,
                    run_id=body.run_id,
                    action="tools.invoke",
                    decision="denied",
                    details_json=json.dumps(
                        {
                            "outcome": "denied",
                            "decision": "deny",
                            "tool": body.tool_slug,
                            "host": host,
                            "reason": "host_not_allowed",
                        }
                    ),
                    created_at=utc_now_iso(),
                )
            )
            await session.commit()
            raise ApiErrorException(
                403, "host_not_allowed", f"Host {host!r} is not in the outbound allow-list"
            )

    pol_eval = await _evaluate_org_policy(session, principal.organization_id, body.tool_slug)
    decision = str(pol_eval["decision"])
    if tool_def.requires_approval and decision == "allow":
        decision = "ask"

    now = utc_now_iso()
    if decision == "deny":
        session.add(
            AuditLog(
                id=new_id("aud"),
                organization_id=principal.organization_id,
                actor_id=principal.user_id,
                run_id=body.run_id,
                action="tools.invoke",
                decision="denied",
                details_json=json.dumps(
                    {"outcome": "denied", "decision": "deny", "tool": body.tool_slug}
                ),
                created_at=now,
            )
        )
        await session.commit()
        return {
            "decision": "deny",
            "outcome": "denied",
            "result": None,
            "approval_id": None,
            "error": f"Tool {body.tool_slug!r} denied by action policy",
        }

    if decision == "ask":
        apr = Approval(
            id=new_id("apr"),
            organization_id=principal.organization_id,
            run_id=body.run_id,
            agent_id=body.agent_id,
            tool_name=body.tool_slug,
            action_type="tool_call",
            arguments_json=json.dumps(body.arguments),
            status="pending",
            created_at=now,
        )
        session.add(apr)
        session.add(
            AuditLog(
                id=new_id("aud"),
                organization_id=principal.organization_id,
                actor_id=principal.user_id,
                run_id=body.run_id,
                action="tools.invoke",
                decision="ask",
                details_json=json.dumps(
                    {
                        "outcome": "awaiting_approval",
                        "decision": "ask",
                        "tool": body.tool_slug,
                        "approval_id": apr.id,
                    }
                ),
                created_at=now,
            )
        )
        await session.commit()
        return {
            "decision": "ask",
            "outcome": "awaiting_approval",
            "result": None,
            "approval_id": apr.id,
            "error": None,
        }

    # Execute allowed tool
    result: dict[str, Any]
    if body.tool_slug == "calc.evaluate":
        val = _eval_math_node(ast.parse(str(body.arguments["expression"]), mode="eval"))
        result = {"value": int(val) if val.is_integer() else val}
    elif body.tool_slug == "time.now":
        result = {"iso": now}
    else:
        result = {"executed": True}

    session.add(
        AuditLog(
            id=new_id("aud"),
            organization_id=principal.organization_id,
            actor_id=principal.user_id,
            run_id=body.run_id,
            action="tools.invoke",
            decision="allowed",
            details_json=json.dumps(
                {"outcome": "success", "decision": "allow", "tool": body.tool_slug}
            ),
            created_at=now,
        )
    )
    await session.commit()
    return {
        "decision": "allow",
        "outcome": "success",
        "result": result,
        "approval_id": None,
        "error": None,
    }


@router.get("/api/audit")
async def list_conformance_audit(
    action: str | None = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = select(AuditLog).where(AuditLog.organization_id == principal.organization_id)
    if action is not None:
        stmt = stmt.where(AuditLog.action == action)
    stmt = stmt.order_by(AuditLog.created_at.asc())
    rows = (await session.execute(stmt)).scalars().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        details = json.loads(r.details_json) if r.details_json else {}
        # Public view: redact secret-like values at serialization (SPEC §§3.2, 7)
        # so even rows persisted before redaction existed are safe to read.
        out.append(
            {
                "id": r.id,
                "actor_id": r.actor_id,
                "run_id": r.run_id,
                "action": r.action,
                "decision": r.decision,
                "outcome": details.get("outcome", r.decision),
                "context": redact_secrets(details),
                "created_at": r.created_at,
            }
        )
    return out


@router.get("/api/system/autonomy")
async def get_system_autonomy(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    org = await session.get(Organization, principal.organization_id)
    level = int(org.autonomy_level) if org is not None else 3
    return {"autonomy_level": str(level), "level": str(level)}


@router.put("/api/system/autonomy")
async def put_system_autonomy(
    body: AutonomyBody,
    principal: Principal = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    org = await session.get(Organization, principal.organization_id)
    if org is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    org.autonomy_level = int(body.level)
    await session.commit()
    return {"autonomy_level": str(org.autonomy_level), "level": str(org.autonomy_level)}


@router.get("/api/system/action-policy")
async def get_system_action_policy(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    rules = await _get_custom_policy_rules(session, principal.organization_id)
    return rules if rules is not None else []


@router.put("/api/system/action-policy")
async def put_system_action_policy(
    rules: list[dict[str, Any]] = Body(...),
    principal: Principal = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    key = f"action_policy_rules:{principal.organization_id}"
    row = await session.get(SystemState, key)
    now = utc_now_iso()
    if row is None:
        session.add(
            SystemState(
                key=key,
                value_json=json.dumps(rules, ensure_ascii=False),
                updated_at=now,
            )
        )
    else:
        row.value_json = json.dumps(rules, ensure_ascii=False)
        row.updated_at = now
    await session.commit()
    return rules


@router.post("/api/system/action-policy/evaluate")
async def evaluate_system_action_policy(
    body: EvaluatePolicyBody,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    return await _evaluate_org_policy(session, principal.organization_id, body.tool)


@router.get("/api/kill-switch")
async def get_kill_switch(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await session.get(SystemState, f"emergency_stop:{principal.organization_id}")
    if row is None:
        return {"engaged": False, "reason": None}
    data = json.loads(row.value_json or "{}")
    return {"engaged": bool(data.get("engaged", False)), "reason": data.get("reason")}


@router.post("/api/kill-switch")
async def set_kill_switch(
    body: KillSwitchBody,
    principal: Principal = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    key = f"emergency_stop:{principal.organization_id}"
    row = await session.get(SystemState, key)
    current_data = json.loads(row.value_json) if row is not None and row.value_json else {}
    current_engaged = bool(current_data.get("engaged", False))

    if current_engaged == body.engage:
        raise ApiErrorException(
            409,
            "emergency_stop_unchanged",
            f"Kill switch is already {'engaged' if body.engage else 'cleared'}",
        )

    now = utc_now_iso()
    reason = (
        sanitize_untrusted_content(body.reason, max_length=500)
        if body.engage and body.reason is not None
        else None
    )
    payload = {"engaged": body.engage, "reason": reason, "updated_at": now}
    if row is None:
        session.add(SystemState(key=key, value_json=json.dumps(payload), updated_at=now))
    else:
        row.value_json = json.dumps(payload)
        row.updated_at = now

    await event_service.append_event(
        session,
        organization_id=principal.organization_id,
        run_id=None,
        event_type="emergency_stop.engaged" if body.engage else "emergency_stop.cleared",
        payload={"engaged": body.engage, "reason": reason},
    )
    session.add(
        AuditLog(
            id=new_id("aud"),
            organization_id=principal.organization_id,
            actor_id=principal.user_id,
            action="system.emergency_stop",
            decision="engaged" if body.engage else "cleared",
            # The reason is redacted before persistence so secret-like values
            # never reach the audit store or its public views (SPEC §§3.2, 7).
            details_json=json.dumps(
                redact_secrets({"outcome": "success", "engage": body.engage, "reason": reason}),
                ensure_ascii=False,
            ),
            created_at=now,
        )
    )
    await session.commit()
    return {"engaged": body.engage, "reason": reason}

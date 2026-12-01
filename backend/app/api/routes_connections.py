"""Connections, Local Browser Bridge pairing, capabilities, and YAML adapter routes."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api import state as app_state
from backend.app.api.deps import Principal, get_current_principal, require_roles
from backend.app.core.db import get_db_session
from backend.app.core.security import (
    SecurityViolationError,
    encrypt_secret,
    sanitize_untrusted_content,
    validate_credential_ref,
)
from backend.app.models import (
    BrowserDevice,
    BrowserSession,
    Credential,
    ProviderAdapter,
    ProviderConnection,
    SystemState,
    new_id,
    utc_now_iso,
)
from integrations.browser_bridge.adapters import AdapterValidationError
from integrations.browser_bridge.protocol import BridgeHandshakeError

router = APIRouter(tags=["connections"])

#: SystemState key holding the one-time browser-transport terms acknowledgement
#: per organization (SPEC §3.1: the notice is acknowledged once per owner, not
#: once per connection).
BROWSER_TERMS_ACK_KEY = "browser_terms_ack:{organization_id}"


class CreateConnectionBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: str = Field(pattern=r"^(browser_session|local|api|mcp|cli|custom)$")
    provider_instance: str = Field(default="mock", max_length=120)
    enabled: bool | None = None
    credential_ref: str | None = None
    api_key: str | None = None
    fallback_connection_id: str | None = None
    terms_acknowledged: bool = False
    config: dict[str, Any] = Field(default_factory=dict)


class CompletePairingBody(BaseModel):
    code: str = Field(min_length=6, max_length=16)
    device_name: str = Field(default="Browser Device", max_length=200)
    origin: str = Field(default="http://mock.local", max_length=255)
    userscript_version: str = Field(default="1.0.0", max_length=32)
    provider: str = Field(default="mock", max_length=80)
    terms_acknowledged: bool = True


class UpdateAdapterBody(BaseModel):
    yaml_content: str | None = None
    live_dom_selectors: list[str] | None = None
    rollback_to_version: int | None = None


def _serialize_connection(row: ProviderConnection) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "kind": row.kind,
        "provider_instance": row.provider_instance,
        "enabled": row.enabled,
        "fallback_connection_id": row.fallback_connection_id,
        "terms_acknowledged_at": row.terms_acknowledged_at,
        "created_at": row.created_at,
    }


def _serialize_device(
    device: BrowserDevice,
    session_row: BrowserSession | None = None,
    connection_id: str | None = None,
) -> dict[str, Any]:
    return {
        "id": device.id,
        "name": device.name,
        "userscript_version": device.userscript_version,
        "state": "DISCONNECTED" if device.revoked else device.state,
        "revoked": device.revoked,
        "session_id": session_row.id if session_row else None,
        "connection_id": connection_id,
        "last_seen_at": device.last_seen_at,
        "created_at": device.created_at,
    }


@router.get("/api/connections")
async def list_connections(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = (
        select(ProviderConnection)
        .where(ProviderConnection.organization_id == principal.organization_id)
        .order_by(ProviderConnection.created_at.asc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_connection(row) for row in rows]


@router.post("/api/connections", status_code=status.HTTP_201_CREATED)
async def create_connection(
    body: CreateConnectionBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    now = utc_now_iso()
    # SPEC §3.1: the provider terms notice is acknowledged once per owner and
    # transport, not once per connection. The first browser connection requires
    # the acknowledgement; later ones inherit it from the organization scope.
    terms_acknowledged_at: str | None = None
    terms_acknowledged_by: str | None = None
    if body.kind == "browser_session":
        ack_key = BROWSER_TERMS_ACK_KEY.format(organization_id=principal.organization_id)
        ack_row = await session.get(SystemState, ack_key)
        org_ack = (
            json.loads(ack_row.value_json) if ack_row is not None and ack_row.value_json else None
        )
        if not body.terms_acknowledged and not isinstance(org_ack, dict):
            raise HTTPException(
                status_code=422,
                detail=(
                    "Browser-session connections require one-time provider terms acknowledgement"
                ),
            )
        if isinstance(org_ack, dict):
            # Inherit the original acknowledgement instead of re-prompting.
            terms_acknowledged_at = str(org_ack.get("acknowledged_at") or now)
            terms_acknowledged_by = str(org_ack.get("acknowledged_by") or principal.user_id)
        else:
            terms_acknowledged_at = now
            terms_acknowledged_by = principal.user_id
            session.add(
                SystemState(
                    key=ack_key,
                    value_json=json.dumps(
                        {
                            "acknowledged_at": now,
                            "acknowledged_by": principal.user_id,
                            "connection_name": sanitize_untrusted_content(
                                body.name.strip(), max_length=200
                            ),
                        },
                        ensure_ascii=False,
                    ),
                    updated_at=now,
                )
            )

    cred_id: str | None = None
    cfg = dict(body.config)
    if body.credential_ref is not None or body.api_key is not None:
        ref_val: str | None = None
        if body.credential_ref is not None:
            try:
                validate_credential_ref(body.credential_ref)
            except SecurityViolationError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            ref_val = body.credential_ref.strip()
            cfg["credential_ref"] = ref_val
        enc_val = encrypt_secret(body.api_key) if body.api_key else None
        cred = Credential(
            id=new_id("crd"),
            organization_id=principal.organization_id,
            name=f"{body.name} credential",
            credential_ref=ref_val,
            encrypted_value=enc_val,
            created_at=now,
        )
        session.add(cred)
        await session.flush()
        cred_id = cred.id

    # SPEC §5.1 / §6 Phase 2.4: API connections default to disabled unless explicitly enabled.
    enabled = body.enabled if body.enabled is not None else (False if body.kind == "api" else True)
    row = ProviderConnection(
        id=new_id("conn"),
        organization_id=principal.organization_id,
        name=sanitize_untrusted_content(body.name.strip(), max_length=200),
        kind=body.kind,
        provider_instance=sanitize_untrusted_content(
            body.provider_instance.strip(), max_length=120
        ),
        enabled=enabled,
        config_json=json.dumps(cfg, ensure_ascii=False),
        credential_id=cred_id,
        fallback_connection_id=body.fallback_connection_id,
        terms_acknowledged_at=terms_acknowledged_at,
        terms_acknowledged_by=terms_acknowledged_by,
        created_at=now,
    )
    session.add(row)
    await session.commit()
    return _serialize_connection(row)


@router.get("/api/connections/{connection_id}/capabilities")
async def get_connection_capabilities(
    connection_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        conn = await app_state.services.resolve_connection(
            session, principal.organization_id, connection_id
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Connection not found") from exc
    caps = await conn.capabilities()
    health = await conn.health()
    return {
        "connection_id": connection_id,
        "kind": conn.kind,
        "capabilities": caps.to_dict(),
        "health": {
            "healthy": health.healthy,
            "state": health.state,
            "latency_ms": health.latency_ms,
            "detail": health.detail,
        },
    }


@router.get("/api/connections/browser/devices")
async def list_browser_devices(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = (
        select(BrowserDevice)
        .where(BrowserDevice.organization_id == principal.organization_id)
        .order_by(BrowserDevice.created_at.asc())
    )
    devices = (await session.execute(stmt)).scalars().all()
    results: list[dict[str, Any]] = []
    for dev in devices:
        bs_stmt = (
            select(BrowserSession)
            .where(BrowserSession.device_id == dev.id)
            .order_by(BrowserSession.created_at.desc())
            .limit(1)
        )
        bs_row = (await session.execute(bs_stmt)).scalar_one_or_none()
        if bs_row is not None:
            try:
                live_tab = app_state.services.bridge.get_tab(bs_row.id)
                bs_row.state = live_tab.state
                dev.state = live_tab.state
            except KeyError:
                pass
        results.append(_serialize_device(dev, bs_row))
    return results


@router.post("/api/connections/browser/pair/start")
async def start_browser_pairing(
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
) -> dict[str, Any]:
    challenge = app_state.services.bridge.start_pairing(principal.organization_id)
    return {"code": challenge.code, "expires_in": 300}


@router.post("/api/connections/browser/pair/complete", status_code=status.HTTP_201_CREATED)
async def complete_browser_pairing(
    body: CompletePairingBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    if not body.terms_acknowledged:
        raise HTTPException(
            status_code=422,
            detail="Terms notice acknowledgement is required for browser transport",
        )
    try:
        paired_dev, tab_ses, _raw_cred = app_state.services.bridge.complete_pairing(
            code=body.code,
            organization_id=principal.organization_id,
            device_name=sanitize_untrusted_content(body.device_name.strip(), max_length=200),
            origin=body.origin,
            userscript_version=body.userscript_version,
            provider=body.provider,
        )
    except BridgeHandshakeError as exc:
        status_code = 403 if exc.close_code == 4403 else 400
        raise HTTPException(
            status_code=status_code,
            detail=f"[{exc.close_code}] {exc}",
        ) from exc

    now = utc_now_iso()
    dev_row = BrowserDevice(
        id=paired_dev.device_id,
        organization_id=principal.organization_id,
        name=paired_dev.name,
        credential_hash=paired_dev.credential_hash,
        userscript_version=paired_dev.userscript_version,
        state="READY",
        revoked=False,
        last_seen_at=now,
        created_at=now,
    )
    bs_row = BrowserSession(
        id=tab_ses.session_id,
        organization_id=principal.organization_id,
        device_id=dev_row.id,
        profile_name=tab_ses.profile_name,
        tab_id=tab_ses.tab_id,
        provider=tab_ses.provider,
        state=tab_ses.state,
        agent_page_state=tab_ses.agent_page_state,
        url=tab_ses.url,
        title=tab_ses.title,
        created_at=now,
        updated_at=now,
    )
    conn_row = ProviderConnection(
        id=new_id("conn"),
        organization_id=principal.organization_id,
        name=f"Browser Session ({paired_dev.name})",
        kind="browser_session",
        provider_instance=tab_ses.provider,
        enabled=True,
        config_json=json.dumps({"session_id": bs_row.id, "device_id": dev_row.id}),
        terms_acknowledged_at=now,
        terms_acknowledged_by=principal.user_id,
        created_at=now,
    )
    session.add_all([dev_row, bs_row, conn_row])
    await session.commit()
    return _serialize_device(dev_row, bs_row, connection_id=conn_row.id)


@router.post("/api/connections/browser/devices/{device_id}/revoke")
async def revoke_browser_device(
    device_id: str,
    principal: Principal = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    dev_row = await session.get(BrowserDevice, device_id)
    if dev_row is None or dev_row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Device not found")
    dev_row.revoked = True
    dev_row.state = "DISCONNECTED"
    try:
        app_state.services.bridge.revoke_device(device_id)
    except KeyError:
        pass
    await session.commit()
    return _serialize_device(dev_row)


@router.get("/api/connections/browser/adapters/{provider}")
async def get_browser_adapter(
    provider: str,
    principal: Principal = Depends(get_current_principal),
) -> dict[str, Any]:
    _ = principal
    try:
        rec = app_state.services.bridge.adapters.get_active(provider)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Unknown adapter {provider!r}") from exc
    return {
        "provider": rec.provider,
        "version": rec.version,
        "yaml_content": rec.yaml_content,
        "capabilities": rec.parsed["capabilities"],
    }


@router.put("/api/connections/browser/adapters/{provider}")
async def update_browser_adapter(
    provider: str,
    body: UpdateAdapterBody,
    principal: Principal = Depends(require_roles("owner", "admin", "member")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        if body.rollback_to_version is not None:
            rec = app_state.services.bridge.adapters.rollback(
                provider, target_version=body.rollback_to_version
            )
        elif body.yaml_content is not None and body.live_dom_selectors is not None:
            rec = app_state.services.bridge.adapters.auto_repair(
                provider, body.yaml_content, set(body.live_dom_selectors)
            )
        elif body.yaml_content is not None:
            rec = app_state.services.bridge.adapters.register(provider, body.yaml_content)
        else:
            raise HTTPException(
                status_code=422, detail="Provide yaml_content or rollback_to_version"
            )
    except AdapterValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    existing_ver = (
        await session.execute(
            select(ProviderAdapter).where(
                ProviderAdapter.organization_id == principal.organization_id,
                ProviderAdapter.provider == provider,
                ProviderAdapter.version == rec.version,
            )
        )
    ).scalar_one_or_none()
    if existing_ver is None:
        session.add(
            ProviderAdapter(
                id=new_id("adp"),
                organization_id=principal.organization_id,
                provider=provider,
                version=rec.version,
                yaml_content=rec.yaml_content,
                active=True,
                created_at=utc_now_iso(),
            )
        )
        await session.commit()
    return {
        "provider": rec.provider,
        "version": rec.version,
        "yaml_content": rec.yaml_content,
        "capabilities": rec.parsed["capabilities"],
    }

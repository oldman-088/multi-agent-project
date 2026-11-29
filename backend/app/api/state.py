"""Shared application runtime state: bridge singleton, connection resolver, and ReAct engine."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.connections.base import ModelConnection
from backend.app.connections.providers import (
    BrowserSessionConnection,
    LocalOllamaConnection,
    OpenAICompatibleConnection,
)
from backend.app.core.config import get_settings
from backend.app.core.db import get_session_factory
from backend.app.core.security import decrypt_secret
from backend.app.events.bus import EventService, event_bus, reset_sequence_allocator
from backend.app.models import BrowserSession, Credential, ProviderConnection
from backend.app.runtimes.native_react import NativeReActRuntime
from backend.app.tools.gateway import ActionPolicyService, ToolGateway, default_tool_registry
from integrations.browser_bridge.service import LocalBrowserBridge


class AppServices:
    """Container holding the LocalBrowserBridge, ToolGateway, EventService, and Runtime."""

    def __init__(self) -> None:
        settings = get_settings()
        self.bridge = LocalBrowserBridge(
            allowed_origins=settings.allowed_origins,
            min_userscript_version=settings.min_userscript_version,
        )
        self.policy_service = ActionPolicyService()
        self.tool_gateway = ToolGateway(
            registry=default_tool_registry,
            policy_service=self.policy_service,
        )
        self.event_service = EventService(bus=event_bus)

    async def resolve_connection(
        self,
        session: AsyncSession,
        organization_id: str,
        connection_id: str | None,
    ) -> ModelConnection:
        if connection_id is None:
            stmt = (
                select(ProviderConnection)
                .where(
                    ProviderConnection.organization_id == organization_id,
                    ProviderConnection.enabled.is_(True),
                )
                .order_by(ProviderConnection.created_at.desc())
                .limit(1)
            )
            conn_row = (await session.execute(stmt)).scalar_one_or_none()
            if conn_row is None:
                return LocalOllamaConnection(base_url=get_settings().ollama_base_url)
        else:
            conn_row = await session.get(ProviderConnection, connection_id)
            if conn_row is None or conn_row.organization_id != organization_id:
                raise KeyError(f"Connection {connection_id!r} not found in organization")

        return await self._instantiate_connection(session, organization_id, conn_row)

    async def _instantiate_connection(
        self,
        session: AsyncSession,
        organization_id: str,
        conn_row: ProviderConnection,
        *,
        _visited: set[str] | None = None,
    ) -> ModelConnection:
        seen = set(_visited or set())
        seen.add(conn_row.id)
        cfg = json.loads(conn_row.config_json or "{}")

        fallback_conn: ModelConnection | None = None
        if conn_row.fallback_connection_id and conn_row.fallback_connection_id not in seen:
            fb_row = await session.get(ProviderConnection, conn_row.fallback_connection_id)
            if fb_row is not None and fb_row.organization_id == organization_id:
                fallback_conn = await self._instantiate_connection(
                    session, organization_id, fb_row, _visited=seen
                )

        if conn_row.kind == "browser_session":
            session_id = str(cfg.get("session_id", ""))
            if not session_id:
                bs_stmt = (
                    select(BrowserSession)
                    .where(BrowserSession.organization_id == organization_id)
                    .order_by(BrowserSession.created_at.desc())
                    .limit(1)
                )
                bs_row = (await session.execute(bs_stmt)).scalar_one_or_none()
                if bs_row is not None:
                    session_id = bs_row.id
            return BrowserSessionConnection(
                connection_id=conn_row.id,
                bridge=self.bridge,
                session_id=session_id,
                provider_instance=conn_row.provider_instance,
                fallback=fallback_conn,
            )

        if conn_row.kind == "api":
            decrypted: str | None = None
            cred_ref: str | None = cfg.get("credential_ref")
            if conn_row.credential_id:
                cred = await session.get(Credential, conn_row.credential_id)
                if cred is not None:
                    cred_ref = cred.credential_ref or cred_ref
                    if cred.encrypted_value:
                        decrypted = decrypt_secret(cred.encrypted_value)
            return OpenAICompatibleConnection(
                connection_id=conn_row.id,
                base_url=str(cfg.get("base_url", "https://api.example.invalid/v1")),
                model=conn_row.provider_instance,
                enabled=conn_row.enabled,
                credential_ref=cred_ref,
                decrypted_api_key=decrypted,
            )

        return LocalOllamaConnection(
            connection_id=conn_row.id,
            model=conn_row.provider_instance or "qwen2.5-coder:7b",
            base_url=str(cfg.get("base_url", get_settings().ollama_base_url)),
            live_http=bool(cfg.get("live_http", False)),
        )

    def build_runtime(
        self,
        session_factory: Any = None,
    ) -> NativeReActRuntime:
        return NativeReActRuntime(
            session_factory=session_factory or get_session_factory(),
            connection_resolver=self.resolve_connection,
            tool_gateway=self.tool_gateway,
            event_service=self.event_service,
        )


services = AppServices()


def reset_services() -> AppServices:
    """Reinitialize in-memory bridge/bus state for isolated tests."""
    global services
    services = AppServices()
    # Sequence high-water marks describe one database; a reset service container is
    # only built against a fresh one, so the marks must not survive it.
    reset_sequence_allocator()
    return services

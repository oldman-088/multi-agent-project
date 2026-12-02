"""Concrete ModelConnection implementations: BrowserSession, LocalOllama, and OpenAI-compatible."""

from __future__ import annotations

import secrets
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx

from backend.app.connections.base import (
    AgentCommand,
    AgentCommandResult,
    ConnectionCapabilities,
    ConnectionHealth,
    ConnectionKind,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
    ModelConnection,
)
from backend.app.connections.claude import ClaudeApiConnection, ClaudeBridgeConnection
from backend.app.core.security import resolve_credential_ref
from integrations.browser_bridge.protocol import (
    AgentPageState,
    BridgeExecutionError,
)
from integrations.browser_bridge.service import LocalBrowserBridge

__all__ = [
    "BrowserSessionConnection",
    "ClaudeApiConnection",
    "ClaudeBridgeConnection",
    "LocalOllamaConnection",
    "OpenAICompatibleConnection",
]


class BrowserSessionConnection:
    """Browser-session ModelConnection + AgentModeConnection via LocalBrowserBridge (SPEC §4.4)."""

    def __init__(
        self,
        *,
        connection_id: str,
        bridge: LocalBrowserBridge,
        session_id: str,
        provider_instance: str = "mock",
        fallback: ModelConnection | None = None,
    ) -> None:
        self.id: str = connection_id
        self.kind: ConnectionKind = "browser_session"
        self._bridge = bridge
        self.session_id = session_id
        self.provider_instance = provider_instance
        self.fallback = fallback

    async def capabilities(self) -> ConnectionCapabilities:
        return ConnectionCapabilities(
            streaming="supported",
            native_tool_calling="unsupported",
            structured_output="partial",
            multimodal_input="not_verified",
            usage_reporting="unsupported",
            agent_mode="supported",
            # SPEC §4.4: one in-flight request per tab; extra requests are
            # queued and their queue position reported — concurrency is only
            # available by adding tabs/profiles, never within one tab.
            max_concurrency="partial",
            # Enforced by the bridge: send_prompt rejects prompts above
            # MAX_PROMPT_CHARS.
            max_prompt_characters="supported",
        )

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        try:
            normalized = await self._bridge.send_prompt(
                session_id=self.session_id,
                connection_id=self.id,
                prompt=request.prompt,
                idempotency_key=request.idempotency_key,
                simulated_delay_ms=request.simulated_delay_ms,
            )
            return GenerationResult(
                request_id=normalized.request_id,
                connection_id=self.id,
                kind="browser_session",
                provider_instance=normalized.provider_instance,
                status=normalized.status,
                content=normalized.content,
                duration_ms=normalized.duration_ms,
                usage=None,
                error_code=normalized.error["code"] if normalized.error else None,
                queue_position=normalized.queue_position,
            )
        except BridgeExecutionError as exc:
            # SPEC §13.3: when a tab is WAITING_FOR_USER, RATE_LIMITED, or SESSION_EXPIRED,
            # queued work moves to the owner-configured fallback chain if one exists.
            if (
                exc.code in {"USER_ACTION_REQUIRED", "RATE_LIMITED", "SESSION_EXPIRED"}
                and self.fallback is not None
            ):
                fb_result = await self.fallback.generate(request)
                return GenerationResult(
                    request_id=fb_result.request_id,
                    connection_id=fb_result.connection_id,
                    kind=fb_result.kind,
                    provider_instance=fb_result.provider_instance,
                    status=fb_result.status,
                    content=fb_result.content,
                    duration_ms=fb_result.duration_ms,
                    usage=fb_result.usage,
                    tool_calls=fb_result.tool_calls,
                    used_fallback=True,
                )
            raise

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        result = await self.generate(request)
        words = result.content.split(" ")
        for idx, word in enumerate(words):
            suffix = " " if idx < len(words) - 1 else ""
            yield GenerationChunk(delta=f"{word}{suffix}", done=False)
        yield GenerationChunk(delta="", done=True)

    async def health(self) -> ConnectionHealth:
        try:
            tab = self._bridge.get_tab(self.session_id)
        except KeyError:
            return ConnectionHealth(healthy=False, state="DISCONNECTED", detail="Tab not found")
        healthy = tab.state in {"READY", "BUSY"}
        return ConnectionHealth(healthy=healthy, state=tab.state, latency_ms=1)

    async def command(self, cmd: AgentCommand) -> AgentCommandResult:
        raw = await self._bridge.execute_command(
            session_id=self.session_id,
            command=cmd.name,
            arguments=cmd.arguments,
        )
        state = raw.get("state", "ready")
        return AgentCommandResult(ok=bool(raw.get("ok", False)), state=state, data=raw)

    async def agent_state(self) -> AgentPageState:
        tab = self._bridge.get_tab(self.session_id)
        return tab.agent_page_state


class LocalOllamaConnection:
    """Local model connection (Ollama / loopback local responder for offline deterministic CI)."""

    def __init__(
        self,
        *,
        connection_id: str = "conn_local_ollama",
        model: str = "qwen2.5-coder:7b",
        base_url: str = "http://127.0.0.1:11434",
        live_http: bool = False,
        responder: Callable[[GenerationRequest], GenerationResult] | None = None,
    ) -> None:
        self.id: str = connection_id
        self.kind: ConnectionKind = "local"
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.live_http = live_http
        self._responder = responder

    async def capabilities(self) -> ConnectionCapabilities:
        return ConnectionCapabilities(
            streaming="supported",
            native_tool_calling="supported",
            structured_output="supported",
            multimodal_input="unsupported",
            usage_reporting="supported" if self.live_http else "unsupported",
            agent_mode="unsupported",
            max_concurrency="supported",
            # The 64k limit is declared but enforced only by the live server;
            # the deterministic local path does not truncate.
            max_prompt_characters="partial",
        )

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        started = time.perf_counter()
        if self._responder is not None:
            return self._responder(request)

        if self.live_http:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    f"{self.base_url}/api/generate",
                    json={"model": self.model, "prompt": request.prompt, "stream": False},
                )
                resp.raise_for_status()
                body: dict[str, Any] = resp.json()
                duration_ms = max(1, int((time.perf_counter() - started) * 1000))
                eval_count = body.get("eval_count")
                prompt_eval = body.get("prompt_eval_count")
                usage = (
                    {"prompt_tokens": int(prompt_eval), "completion_tokens": int(eval_count)}
                    if isinstance(eval_count, int) and isinstance(prompt_eval, int)
                    else None
                )
                return GenerationResult(
                    request_id=f"req_{secrets.token_hex(8)}",
                    connection_id=self.id,
                    kind="local",
                    provider_instance=self.model,
                    status="completed",
                    content=str(body.get("response", "")),
                    duration_ms=duration_ms,
                    usage=usage,
                )

        # Deterministic local execution path (supports native tool calling & text protocols).
        tool_calls: list[dict[str, Any]] = []
        content = f"Local model ({self.model}) response: {request.prompt.strip()[:240]}"
        if "[CALL_CALCULATOR:" in request.prompt and "OBSERVATION:" not in request.prompt:
            expr = request.prompt.split("[CALL_CALCULATOR:", 1)[1].split("]", 1)[0].strip()
            tool_calls = [{"name": "calculator", "arguments": {"expression": expr}}]
            content = "<think>Compute expression via native tool call</think>"
        elif "[CALL_APPROVAL_TOOL:" in request.prompt and "OBSERVATION:" not in request.prompt:
            note = request.prompt.split("[CALL_APPROVAL_TOOL:", 1)[1].split("]", 1)[0].strip()
            tool_calls = [{"name": "workspace_note", "arguments": {"note": note}}]
            content = ""
        elif "[INFINITE_LOOP_TOOL]" in request.prompt:
            tool_calls = [{"name": "current_time", "arguments": {}}]
            content = ""
        elif "OBSERVATION:" in request.prompt:
            obs = request.prompt.rsplit("OBSERVATION:", 1)[1].strip()
            content = f"<think>Hidden reasoning</think>Completed using tool output: {obs}"

        duration_ms = max(1, int((time.perf_counter() - started) * 1000))
        return GenerationResult(
            request_id=f"req_{secrets.token_hex(8)}",
            connection_id=self.id,
            kind="local",
            provider_instance=self.model,
            status="completed",
            content=content,
            duration_ms=duration_ms,
            usage=None,
            tool_calls=tool_calls,
        )

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        result = await self.generate(request)
        for token in result.content.split(" "):
            if token:
                yield GenerationChunk(delta=f"{token} ", done=False)
        yield GenerationChunk(delta="", done=True)

    async def health(self) -> ConnectionHealth:
        return ConnectionHealth(healthy=True, state="READY", latency_ms=2)


class OpenAICompatibleConnection:
    """Temporary deterministic OpenAI-compatible connection simulator.

    This does not call a remote API. Capabilities and token usage are therefore not
    claimed; replace the simulator with a real provider transport before production.
    """

    def __init__(
        self,
        *,
        connection_id: str = "conn_openai_compat",
        base_url: str = "https://api.example.invalid/v1",
        model: str = "gpt-4o-mini",
        enabled: bool = False,
        credential_ref: str | None = None,
        decrypted_api_key: str | None = None,
    ) -> None:
        self.id: str = connection_id
        self.kind: ConnectionKind = "api"
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.enabled = enabled
        self.credential_ref = credential_ref
        self._decrypted_api_key = decrypted_api_key

    def _resolve_key(self) -> str:
        if self._decrypted_api_key:
            return self._decrypted_api_key
        if self.credential_ref:
            resolved = resolve_credential_ref(self.credential_ref)
            if resolved:
                return resolved
        raise PermissionError("API key is not configured for OpenAI-compatible connection")

    async def capabilities(self) -> ConnectionCapabilities:
        return ConnectionCapabilities(
            streaming="unsupported",
            native_tool_calling="unsupported",
            structured_output="unsupported",
            multimodal_input="not_verified",
            usage_reporting="unsupported",
            agent_mode="unsupported",
            # Temporary simulator: it never reaches a real provider, so its
            # capacity limits are unknown, not zero (SPEC §3.3 honesty rule).
            max_concurrency="not_verified",
            max_prompt_characters="not_verified",
        )

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        if not self.enabled:
            raise PermissionError(
                "OpenAI-compatible API connection is disabled by default; enable it in Settings"
            )
        _ = self._resolve_key()
        started = time.perf_counter()
        content = f"API ({self.model}) response: {request.prompt.strip()[:240]}"
        duration_ms = max(1, int((time.perf_counter() - started) * 1000))
        return GenerationResult(
            request_id=f"req_{secrets.token_hex(8)}",
            connection_id=self.id,
            kind="api",
            provider_instance=self.model,
            status="completed",
            content=content,
            duration_ms=duration_ms,
            usage=None,
        )

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        result = await self.generate(request)
        yield GenerationChunk(delta=result.content, done=False)
        yield GenerationChunk(delta="", done=True)

    async def health(self) -> ConnectionHealth:
        if not self.enabled:
            return ConnectionHealth(
                healthy=False, state="DISABLED", detail="API connection is off by default"
            )
        return ConnectionHealth(healthy=True, state="READY", latency_ms=5)

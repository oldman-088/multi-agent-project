"""Claude provider connections.

Claude is reachable through two transports, both behind the one
:class:`~backend.app.connections.base.ModelConnection` interface of
``docs/SPEC.md`` §4.4:

* :class:`ClaudeBridgeConnection` — Claude through the **Arena Local Bridge**:
  the owner's own, manually signed-in browser tab, driven through the visible UI
  by the userscript. This is the AATM method and the transport SPEC §3.1 makes
  the default: provider traffic comes only from the owner's signed-in tab.
* :class:`ClaudeApiConnection` — the official Anthropic Messages API. SPEC §2
  lists official APIs as "optional, off by default", so this connection refuses
  to run until the owner enables it.

Neither transport solves, bypasses or works around a CAPTCHA, login wall,
verification page or terms prompt. The bridge reports the wall as
``USER_ACTION_REQUIRED`` and the router moves the queued work to the
owner-configured fallback chain (SPEC §13.3) while a human is notified.
"""

from __future__ import annotations

import json
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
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
)
from backend.app.connections.errors import ProviderError, ProviderErrorCode
from backend.app.core.security import resolve_credential_ref
from integrations.browser_bridge.protocol import (
    AgentPageState,
)
from integrations.browser_bridge.service import LocalBrowserBridge

#: The Anthropic API version this transport speaks.
ANTHROPIC_VERSION = "2023-06-01"

#: Default Anthropic base URL. Overridable for a compatible gateway.
ANTHROPIC_BASE_URL = "https://api.anthropic.com"

#: Default model id. The owner picks the model in the connection settings.
DEFAULT_CLAUDE_MODEL = "claude-sonnet-4-5"

#: Default output budget for one Messages request.
DEFAULT_MAX_TOKENS = 4096

#: A conservative character budget for one prompt. The public limit is a token
#: budget; characters are the unit the connection layer already enforces.
CLAUDE_MAX_PROMPT_CHARS = 200_000

#: Marker that separates the system instructions from the user turn in the
#: browser transport. A browser tab has no "system" field, so the instructions
#: are typed into the same visible prompt, clearly delimited.
SYSTEM_BLOCK_MARKER = "<system>"


class ClaudeBridgeConnection:
    """Claude over the Arena Local Bridge — the owner's own signed-in tab.

    The connection owns no credential and reads no cookie: it asks the bridge to
    type into the visible prompt of a paired tab and reads the rendered reply
    back (SPEC §3.1, §5.2). It raises
    :class:`~integrations.browser_bridge.protocol.BridgeExecutionError` for
    operational failures, exactly like every other browser-session connection,
    so the runtime's existing "a human is needed" path keeps working.
    """

    def __init__(
        self,
        *,
        connection_id: str,
        bridge: LocalBrowserBridge,
        session_id: str,
        provider_instance: str = "claude",
    ) -> None:
        self.id: str = connection_id
        self.kind: ConnectionKind = "browser_session"
        self._bridge = bridge
        self.session_id = session_id
        self.provider_instance = provider_instance

    async def capabilities(self) -> ConnectionCapabilities:
        """Honest capabilities for the browser transport (SPEC §3.3).

        The rendered page yields text only: no native tool calling, no token
        counts, no structured output beyond the text protocol.
        """
        return ConnectionCapabilities(
            streaming="supported",
            native_tool_calling="unsupported",
            structured_output="partial",
            multimodal_input="not_verified",
            usage_reporting="unsupported",
            agent_mode="supported",
            # Same single-in-flight-per-tab rule as any browser transport.
            max_concurrency="partial",
            # Enforced by the bridge before the prompt reaches the tab.
            max_prompt_characters="supported",
        )

    def compose_prompt(self, request: GenerationRequest) -> str:
        """Build the visible prompt for the tab.

        A browser tab has no system field, so the agent instructions are typed
        above the user turn inside an explicit, delimited block instead of
        being silently dropped.
        """
        instructions = request.system_instructions.strip()
        if not instructions:
            return request.prompt
        return f"{SYSTEM_BLOCK_MARKER}\n{instructions}\n{SYSTEM_BLOCK_MARKER}\n\n{request.prompt}"

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        """Submit the prompt to the paired tab and normalize the reply."""
        normalized = await self._bridge.send_prompt(
            session_id=self.session_id,
            connection_id=self.id,
            prompt=self.compose_prompt(request),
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

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        """Stream the normalized reply in word-sized chunks."""
        result = await self.generate(request)
        words = result.content.split(" ")
        for index, word in enumerate(words):
            suffix = " " if index < len(words) - 1 else ""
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
        """Run an agent-mode command against the Claude tab."""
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


class ClaudeApiConnection:
    """The official Anthropic Messages API — opt-in, disabled by default.

    The transport speaks the public Messages API: ``POST /v1/messages`` with
    the ``x-api-key`` and ``anthropic-version`` headers, an optional top-level
    ``system`` block, ``tool_use`` content blocks and the ``input_tokens`` /
    ``output_tokens`` usage counters. The API key is read from the credential
    store and is never logged, echoed into an error message, or returned in a
    capability or health payload.
    """

    def __init__(
        self,
        *,
        connection_id: str = "conn_claude_api",
        api_key: str | None = None,
        credential_ref: str | None = None,
        model: str = DEFAULT_CLAUDE_MODEL,
        base_url: str = ANTHROPIC_BASE_URL,
        anthropic_version: str = ANTHROPIC_VERSION,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        enabled: bool = False,
        timeout_seconds: float = 60.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.id: str = connection_id
        self.kind: ConnectionKind = "api"
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.anthropic_version = anthropic_version
        self.max_tokens = max_tokens
        self.enabled = enabled
        self.timeout_seconds = timeout_seconds
        self.credential_ref = credential_ref
        self._api_key = api_key
        self._http_client = http_client

    # -- credentials ---------------------------------------------------

    def resolve_key(self) -> str:
        """Return the API key without ever logging or echoing it."""
        if self._api_key:
            return self._api_key
        if self.credential_ref:
            resolved = resolve_credential_ref(self.credential_ref)
            if resolved:
                return resolved
        raise ProviderError(
            "AUTHENTICATION_FAILED",
            "Claude API key is not configured for this connection",
        )

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.resolve_key(),
            "anthropic-version": self.anthropic_version,
            "content-type": "application/json",
            "accept": "application/json",
        }

    # -- request shaping -----------------------------------------------

    @property
    def messages_url(self) -> str:
        return f"{self.base_url}/v1/messages"

    def build_payload(self, request: GenerationRequest, *, stream: bool = False) -> dict[str, Any]:
        """Build the Anthropic Messages request body."""
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": [{"role": "user", "content": request.prompt}],
        }
        instructions = request.system_instructions.strip()
        if instructions:
            payload["system"] = instructions
        tools = to_anthropic_tools(request.tools)
        if tools:
            payload["tools"] = tools
        if stream:
            payload["stream"] = True
        return payload

    # -- execution -----------------------------------------------------

    async def capabilities(self) -> ConnectionCapabilities:
        return ConnectionCapabilities(
            streaming="supported",
            native_tool_calling="supported",
            structured_output="partial",
            multimodal_input="supported",
            usage_reporting="supported",
            agent_mode="unsupported",
            # One in-flight Messages request per connection instance.
            max_concurrency="partial",
            # CLAUDE_MAX_PROMPT_CHARS is the declared request budget; the hard
            # rejection happens on the Messages API itself.
            max_prompt_characters="partial",
        )

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        """Run one Messages request and normalize the answer."""
        self._require_enabled()
        headers = self._headers()
        payload = self.build_payload(request)
        started = time.perf_counter()
        async with AsyncExitStack() as stack:
            client = await self._client(stack)
            response = await client.post(self.messages_url, json=payload, headers=headers)
        if response.status_code >= 400:
            raise self._error_from_response(response.status_code, _safe_json(response))
        body = _safe_json(response)
        duration_ms = max(1, int((time.perf_counter() - started) * 1000))
        content, tool_calls = _parse_message_content(body)
        return GenerationResult(
            request_id=str(body.get("id") or f"req_{secrets.token_hex(8)}"),
            connection_id=self.id,
            kind="api",
            provider_instance=str(body.get("model") or self.model),
            status="completed",
            content=content,
            duration_ms=duration_ms,
            usage=_parse_usage(body),
            tool_calls=tool_calls,
        )

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        """Stream one Messages request, yielding the text deltas as they arrive."""
        self._require_enabled()
        headers = self._headers()
        payload = self.build_payload(request, stream=True)
        async with AsyncExitStack() as stack:
            client = await self._client(stack)
            async with client.stream(
                "POST", self.messages_url, json=payload, headers=headers
            ) as response:
                if response.status_code >= 400:
                    raw = await response.aread()
                    raise self._error_from_response(response.status_code, _safe_json_bytes(raw))
                async for line in response.aiter_lines():
                    delta = _stream_delta(line)
                    if delta is None:
                        continue
                    if isinstance(delta, ProviderError):
                        raise delta
                    if delta:
                        yield GenerationChunk(delta=delta, done=False)
        yield GenerationChunk(delta="", done=True)

    async def health(self) -> ConnectionHealth:
        if not self.enabled:
            return ConnectionHealth(
                healthy=False,
                state="DISABLED",
                detail="Claude API connection is off by default",
            )
        return ConnectionHealth(healthy=True, state="READY", latency_ms=5)

    # -- helpers -------------------------------------------------------

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise ProviderError(
                "CONNECTION_DISABLED",
                "Claude API connection is disabled by default; enable it in Settings",
            )

    async def _client(self, stack: AsyncExitStack) -> httpx.AsyncClient:
        if self._http_client is not None:
            return self._http_client
        return await stack.enter_async_context(httpx.AsyncClient(timeout=self.timeout_seconds))

    def _error_from_response(self, status_code: int, body: Any) -> ProviderError:
        """Map an Anthropic error response onto the routing taxonomy."""
        detail = ""
        error_type = ""
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                detail = str(error.get("message") or "")
                error_type = str(error.get("type") or "")
        if not detail:
            detail = f"Claude API responded with HTTP {status_code}"
        return ProviderError(_code_for_error(status_code, error_type), detail)


def _code_for_error(status_code: int, error_type: str) -> ProviderErrorCode:
    """Choose the routing code for an HTTP status and Anthropic error type."""
    # A request that is too large has its own code, whatever the error type
    # says, so it is checked before the type mapping.
    if status_code == 413 or error_type == "request_too_large":
        return "CONTEXT_TOO_LONG"
    if error_type == "overloaded_error":
        return "PROVIDER_OVERLOADED"
    if error_type == "rate_limit_error":
        return "RATE_LIMITED"
    if error_type == "authentication_error":
        return "AUTHENTICATION_FAILED"
    if error_type == "permission_error":
        return "PERMISSION_DENIED"
    if error_type == "not_found_error":
        return "MODEL_NOT_FOUND"
    if error_type == "invalid_request_error":
        return "INVALID_REQUEST"
    if status_code == 400:
        return "INVALID_REQUEST"
    if status_code == 401:
        return "AUTHENTICATION_FAILED"
    if status_code == 403:
        return "PERMISSION_DENIED"
    if status_code == 404:
        return "MODEL_NOT_FOUND"
    if status_code == 429:
        return "RATE_LIMITED"
    if status_code == 529:
        return "PROVIDER_OVERLOADED"
    if status_code >= 500:
        return "PROVIDER_UNAVAILABLE"
    return "PROVIDER_ERROR"


def to_anthropic_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert the tool gateway's tool specs into Anthropic tool definitions.

    The tool gateway already speaks ``input_schema`` (the JSON Schema of the
    arguments), which is exactly Anthropic's field name. A tool that only
    carries ``parameters`` is accepted as well so a caller may use the OpenAI
    spelling without a translation step.
    """
    converted: list[dict[str, Any]] = []
    for tool in tools:
        name = str(tool.get("name") or "").strip()
        if not name:
            continue
        schema = tool.get("input_schema")
        if not isinstance(schema, dict):
            schema = tool.get("parameters")
        if not isinstance(schema, dict):
            schema = {"type": "object", "properties": {}}
        entry: dict[str, Any] = {"name": name, "input_schema": schema}
        description = tool.get("description")
        if description:
            entry["description"] = str(description)
        converted.append(entry)
    return converted


def _safe_json(response: httpx.Response) -> Any:
    """Parse a JSON body, tolerating a non-JSON error page."""
    try:
        return response.json()
    except ValueError:
        return {}


def _safe_json_bytes(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return {}


def _parse_message_content(body: Any) -> tuple[str, list[dict[str, Any]]]:
    """Split a Messages response into its text and its tool calls."""
    if not isinstance(body, dict):
        return "", []
    blocks = body.get("content")
    if not isinstance(blocks, list):
        return "", []
    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        block_type = block.get("type")
        if block_type == "text":
            text_parts.append(str(block.get("text") or ""))
        elif block_type == "tool_use":
            arguments = block.get("input")
            tool_calls.append(
                {
                    "id": str(block.get("id") or ""),
                    "name": str(block.get("name") or ""),
                    "arguments": arguments if isinstance(arguments, dict) else {},
                }
            )
    return "".join(text_parts), tool_calls


def _parse_usage(body: Any) -> dict[str, int] | None:
    """Map the Anthropic usage counters onto the connection usage shape."""
    if not isinstance(body, dict):
        return None
    usage = body.get("usage")
    if not isinstance(usage, dict):
        return None
    prompt_tokens = usage.get("input_tokens")
    completion_tokens = usage.get("output_tokens")
    if not isinstance(prompt_tokens, int) or not isinstance(completion_tokens, int):
        return None
    return {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}


def _stream_delta(line: str) -> str | ProviderError | None:
    """Interpret one server-sent-events line of a Messages stream.

    Returns the text delta to emit, a :class:`ProviderError` for an error
    event, or ``None`` for a line that carries no delta.
    """
    stripped = line.strip()
    if not stripped or not stripped.startswith("data:"):
        return None
    data = stripped[len("data:") :].strip()
    if not data or data == "[DONE]":
        return None
    try:
        event = json.loads(data)
    except ValueError:
        return None
    if not isinstance(event, dict):
        return None
    event_type = event.get("type")
    if event_type == "content_block_delta":
        delta = event.get("delta")
        if isinstance(delta, dict) and delta.get("type") == "text_delta":
            return str(delta.get("text") or "")
        return None
    if event_type == "error":
        error = event.get("error")
        detail = ""
        if isinstance(error, dict):
            detail = str(error.get("message") or "Claude stream error")
        return ProviderError("PROVIDER_ERROR", detail or "Claude stream error")
    return None


__all__ = [
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_VERSION",
    "CLAUDE_MAX_PROMPT_CHARS",
    "DEFAULT_CLAUDE_MODEL",
    "DEFAULT_MAX_TOKENS",
    "ClaudeApiConnection",
    "ClaudeBridgeConnection",
]

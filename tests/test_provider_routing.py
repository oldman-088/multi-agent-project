"""Provider routing and Claude integration tests (docs/SPEC.md §4.4, §13.3).

Coverage map
------------
* **Claude over the official API** — the request shape of the Anthropic
  Messages API (``x-api-key`` / ``anthropic-version`` headers, the top-level
  ``system`` block, ``tool_use`` content blocks and the ``input_tokens`` /
  ``output_tokens`` usage counters), the server-sent-events stream, and the
  mapping of every documented failure onto the routing taxonomy.
* **Claude through the Arena Local Bridge** — the owner's own signed-in tab:
  the prompt reaches the visible UI, the reply comes back normalized, and a
  manual-verification wall is *reported*, never solved or bypassed
  (SPEC §3.1, §5.2).
* **Provider routing** — the owner-configured fallback chain: its order, its
  cycle safety, the failures that may hand the work to the next connection,
  the failures that may not, and the guarantee that nothing switches silently
  outside the chain (SPEC §13.3).
* **Wiring** — ``AppServices`` resolves a connection together with its chain,
  keeps the chain inside the organization, and picks the Claude transport that
  matches the provider the owner configured.

Everything runs offline: the Anthropic transport is exercised against an
``httpx.MockTransport``, and the browser transport against the real
``LocalBrowserBridge`` with its built-in mock provider.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.state import AppServices
from backend.app.connections.base import (
    ConnectionCapabilities,
    ConnectionHealth,
    ConnectionKind,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
)
from backend.app.connections.claude import (
    ANTHROPIC_VERSION,
    ClaudeApiConnection,
    ClaudeBridgeConnection,
)
from backend.app.connections.errors import ProviderError
from backend.app.connections.routing import (
    ProviderRouter,
    RoutedConnection,
    RouteHop,
    build_fallback_chain,
)
from backend.app.core.db import dispose_engine, get_session_factory, init_schema
from backend.app.models import Organization, ProviderConnection
from integrations.browser_bridge.protocol import BridgeExecutionError
from integrations.browser_bridge.service import LocalBrowserBridge

REPO_ROOT = Path(__file__).resolve().parents[1]

#: A key that must never appear in an error message, a health payload or a log.
FAKE_API_KEY = "sk-ant-test-key-must-never-be-logged-0123456789"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


class StubConnection:
    """A ``ModelConnection`` that answers with a fixed value or a fixed failure."""

    def __init__(
        self,
        *,
        connection_id: str,
        kind: ConnectionKind = "api",
        content: str = "stub answer",
        error: Exception | None = None,
        capability_level: str = "supported",
    ) -> None:
        self.id = connection_id
        self.kind: ConnectionKind = kind
        self.content = content
        self.error = error
        self.calls = 0
        self._capability_level = capability_level

    async def capabilities(self) -> ConnectionCapabilities:
        return ConnectionCapabilities(
            streaming="supported",
            native_tool_calling="unsupported",
            structured_output="partial",
            multimodal_input="unsupported",
            usage_reporting="unsupported",
            agent_mode="unsupported",
            max_concurrency="partial",
            max_prompt_characters="partial",
        )

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return GenerationResult(
            request_id=f"req_{self.id}",
            connection_id=self.id,
            kind=self.kind,
            provider_instance=self.id,
            status="completed",
            content=self.content,
            duration_ms=1,
        )

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        result = await self.generate(request)
        yield GenerationChunk(delta=result.content, done=False)
        yield GenerationChunk(delta="", done=True)

    async def health(self) -> ConnectionHealth:
        return ConnectionHealth(healthy=True, state="READY", latency_ms=1)


def _mock_client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    """An HTTP client whose transport is a pure function of the request."""
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _claude_message_body() -> dict[str, Any]:
    """A Messages response with one text block, one tool call and usage."""
    return {
        "id": "msg_01TEST",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-4-5",
        "content": [
            {"type": "text", "text": "Paris is the capital. "},
            {"type": "text", "text": "The tower is 330 m tall."},
            {
                "type": "tool_use",
                "id": "toolu_01",
                "name": "calculator",
                "input": {"expression": "2+2"},
            },
        ],
        "stop_reason": "tool_use",
        "usage": {"input_tokens": 42, "output_tokens": 17},
    }


def _sse(*events: dict[str, Any]) -> bytes:
    """Serialize Anthropic stream events as a server-sent-events body."""
    lines: list[str] = []
    for event in events:
        lines.append(f"event: {event.get('type', 'message')}")
        lines.append(f"data: {json.dumps(event)}")
        lines.append("")
    return ("\n".join(lines) + "\n").encode("utf-8")


@pytest.fixture()
async def db_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """An isolated SQLite database for the wiring tests."""
    db_file = tmp_path / "routing_nexus.db"
    monkeypatch.setenv("NEXUS_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("NEXUS_JWT_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setenv("NEXUS_ENCRYPTION_KEY", base64.urlsafe_b64encode(os.urandom(32)).decode())
    await dispose_engine()
    await init_schema()
    yield
    await dispose_engine()


async def _organization(session: AsyncSession, slug: str) -> Organization:
    org = Organization(id=f"org_{slug}", name=slug.title(), slug=slug)
    session.add(org)
    await session.flush()
    return org


async def _connection(
    session: AsyncSession,
    *,
    organization_id: str,
    name: str,
    kind: str,
    provider_instance: str = "mock",
    fallback_connection_id: str | None = None,
    enabled: bool = True,
    config: dict[str, Any] | None = None,
) -> ProviderConnection:
    row = ProviderConnection(
        id=f"conn_{name}",
        organization_id=organization_id,
        name=name,
        kind=kind,
        provider_instance=provider_instance,
        enabled=enabled,
        config_json=json.dumps(config or {}),
        fallback_connection_id=fallback_connection_id,
        created_at="2026-01-01T00:00:00Z",
    )
    session.add(row)
    await session.flush()
    return row


# --------------------------------------------------------------------------- #
# Claude over the official Anthropic Messages API
# --------------------------------------------------------------------------- #


class TestClaudeApiConnection:
    """The official Messages API transport (SPEC §2: optional, off by default)."""

    async def test_claude_api_is_disabled_by_default(self) -> None:
        connection = ClaudeApiConnection(api_key=FAKE_API_KEY)
        health = await connection.health()
        assert health.healthy is False
        assert health.state == "DISABLED"

        with pytest.raises(ProviderError) as excinfo:
            await connection.generate(
                GenerationRequest(prompt="hello", idempotency_key="claude-off")
            )
        assert excinfo.value.code == "CONNECTION_DISABLED"

    async def test_claude_api_sends_the_documented_request_shape(self) -> None:
        seen: dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["url"] = str(request.url)
            seen["headers"] = dict(request.headers)
            seen["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(200, json=_claude_message_body())

        connection = ClaudeApiConnection(
            api_key=FAKE_API_KEY,
            model="claude-sonnet-4-5",
            enabled=True,
            http_client=_mock_client(handler),
        )
        await connection.generate(
            GenerationRequest(
                prompt="What is the capital of France?",
                idempotency_key="claude-shape",
                system_instructions="Answer in one sentence.",
                tools=[
                    {
                        "name": "calculator",
                        "description": "Evaluate arithmetic expressions safely.",
                        "input_schema": {"type": "object", "properties": {}},
                    }
                ],
            )
        )

        assert seen["url"] == "https://api.anthropic.com/v1/messages"
        assert seen["headers"]["x-api-key"] == FAKE_API_KEY
        assert seen["headers"]["anthropic-version"] == ANTHROPIC_VERSION
        assert seen["headers"]["content-type"] == "application/json"

        body = seen["body"]
        assert body["model"] == "claude-sonnet-4-5"
        assert body["max_tokens"] > 0
        assert body["messages"] == [{"role": "user", "content": "What is the capital of France?"}]
        assert body["system"] == "Answer in one sentence."
        assert body["tools"][0]["name"] == "calculator"
        assert body["tools"][0]["input_schema"] == {"type": "object", "properties": {}}
        assert "stream" not in body

    async def test_claude_api_parses_text_tool_calls_and_usage(self) -> None:
        connection = ClaudeApiConnection(
            api_key=FAKE_API_KEY,
            enabled=True,
            http_client=_mock_client(
                lambda request: httpx.Response(200, json=_claude_message_body())
            ),
        )
        result = await connection.generate(
            GenerationRequest(prompt="hello", idempotency_key="claude-parse")
        )

        assert result.status == "completed"
        assert result.kind == "api"
        assert result.provider_instance == "claude-sonnet-4-5"
        assert result.content == "Paris is the capital. The tower is 330 m tall."
        assert result.usage == {"prompt_tokens": 42, "completion_tokens": 17}
        assert result.tool_calls == [
            {"id": "toolu_01", "name": "calculator", "arguments": {"expression": "2+2"}}
        ]

    async def test_claude_api_streams_the_text_deltas(self) -> None:
        body = _sse(
            {
                "type": "message_start",
                "message": {"id": "msg_1", "model": "claude-sonnet-4-5"},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "Hello"},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": " world"},
            },
            {"type": "message_stop"},
        )

        def handler(request: httpx.Request) -> httpx.Response:
            assert json.loads(request.content.decode("utf-8"))["stream"] is True
            return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

        connection = ClaudeApiConnection(
            api_key=FAKE_API_KEY,
            enabled=True,
            http_client=_mock_client(handler),
        )
        chunks = [
            chunk
            async for chunk in connection.stream(
                GenerationRequest(prompt="hello", idempotency_key="claude-stream")
            )
        ]

        assert [chunk.delta for chunk in chunks] == ["Hello", " world", ""]
        assert chunks[-1].done is True

    async def test_claude_api_stream_error_event_becomes_a_provider_error(self) -> None:
        body = _sse(
            {
                "type": "error",
                "error": {"type": "overloaded_error", "message": "Overloaded"},
            }
        )
        connection = ClaudeApiConnection(
            api_key=FAKE_API_KEY,
            enabled=True,
            http_client=_mock_client(
                lambda request: httpx.Response(
                    200, content=body, headers={"content-type": "text/event-stream"}
                )
            ),
        )
        with pytest.raises(ProviderError) as excinfo:
            async for _ in connection.stream(
                GenerationRequest(prompt="hello", idempotency_key="claude-stream-error")
            ):
                pass
        assert excinfo.value.code == "PROVIDER_ERROR"
        assert "Overloaded" in str(excinfo.value)

    @pytest.mark.parametrize(
        ("status_code", "error_type", "expected_code"),
        [
            (400, "invalid_request_error", "INVALID_REQUEST"),
            (401, "authentication_error", "AUTHENTICATION_FAILED"),
            (403, "permission_error", "PERMISSION_DENIED"),
            (404, "not_found_error", "MODEL_NOT_FOUND"),
            (413, "invalid_request_error", "CONTEXT_TOO_LONG"),
            (429, "rate_limit_error", "RATE_LIMITED"),
            (500, "api_error", "PROVIDER_UNAVAILABLE"),
            (529, "overloaded_error", "PROVIDER_OVERLOADED"),
        ],
    )
    async def test_claude_api_maps_failures_onto_the_routing_taxonomy(
        self, status_code: int, error_type: str, expected_code: str
    ) -> None:
        connection = ClaudeApiConnection(
            api_key=FAKE_API_KEY,
            enabled=True,
            http_client=_mock_client(
                lambda request: httpx.Response(
                    status_code,
                    json={"type": "error", "error": {"type": error_type, "message": "nope"}},
                )
            ),
        )
        with pytest.raises(ProviderError) as excinfo:
            await connection.generate(
                GenerationRequest(prompt="hello", idempotency_key="claude-error")
            )
        assert excinfo.value.code == expected_code

    async def test_claude_api_never_leaks_the_api_key(self) -> None:
        connection = ClaudeApiConnection(
            api_key=FAKE_API_KEY,
            enabled=True,
            http_client=_mock_client(
                lambda request: httpx.Response(
                    401, json={"error": {"type": "authentication_error", "message": "bad key"}}
                )
            ),
        )
        with pytest.raises(ProviderError) as excinfo:
            await connection.generate(
                GenerationRequest(prompt="hello", idempotency_key="claude-leak")
            )
        assert FAKE_API_KEY not in str(excinfo.value)
        assert FAKE_API_KEY not in str(excinfo.value.to_dict())
        health = await connection.health()
        assert FAKE_API_KEY not in str(health)
        caps = await connection.capabilities()
        assert FAKE_API_KEY not in str(caps.to_dict())

    async def test_claude_api_resolves_the_key_from_the_credential_ref(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("NEXUS_TEST_CLAUDE_KEY", FAKE_API_KEY)
        connection = ClaudeApiConnection(
            credential_ref="env:NEXUS_TEST_CLAUDE_KEY",
            enabled=True,
            http_client=_mock_client(
                lambda request: httpx.Response(200, json=_claude_message_body())
            ),
        )
        assert connection.resolve_key() == FAKE_API_KEY

    async def test_claude_api_without_a_key_reports_authentication_failed(self) -> None:
        connection = ClaudeApiConnection(enabled=True)
        with pytest.raises(ProviderError) as excinfo:
            await connection.generate(
                GenerationRequest(prompt="hello", idempotency_key="claude-nokey")
            )
        assert excinfo.value.code == "AUTHENTICATION_FAILED"


# --------------------------------------------------------------------------- #
# Claude through the Arena Local Bridge
# --------------------------------------------------------------------------- #


class TestClaudeBridgeConnection:
    """Claude on the owner's own signed-in tab (SPEC §3.1, §5.2)."""

    @staticmethod
    def _paired_bridge() -> tuple[LocalBrowserBridge, str]:
        bridge = LocalBrowserBridge()
        challenge = bridge.start_pairing("org_claude")
        _, tab, _ = bridge.complete_pairing(code=challenge.code, organization_id="org_claude")
        return bridge, tab.session_id

    async def test_claude_bridge_connection_generates_through_the_bridge(self) -> None:
        bridge, session_id = self._paired_bridge()
        connection = ClaudeBridgeConnection(
            connection_id="conn_claude_browser",
            bridge=bridge,
            session_id=session_id,
        )
        result = await connection.generate(
            GenerationRequest(prompt="Summarise the mission", idempotency_key="claude-bridge")
        )
        assert result.status == "completed"
        assert result.kind == "browser_session"
        assert result.connection_id == "conn_claude_browser"
        assert result.content
        # The browser transport exposes no token counters, so usage stays empty.
        assert result.usage is None

    async def test_claude_bridge_connection_composes_the_system_instructions(self) -> None:
        bridge, session_id = self._paired_bridge()
        connection = ClaudeBridgeConnection(
            connection_id="conn_claude_browser",
            bridge=bridge,
            session_id=session_id,
        )
        composed = connection.compose_prompt(
            GenerationRequest(
                prompt="Summarise the mission",
                idempotency_key="claude-system",
                system_instructions="Be terse.",
            )
        )
        assert "Be terse." in composed
        assert composed.endswith("Summarise the mission")

        plain = connection.compose_prompt(
            GenerationRequest(prompt="Summarise the mission", idempotency_key="claude-system-2")
        )
        assert plain == "Summarise the mission"

    async def test_claude_bridge_connection_reports_the_wall_and_never_bypasses_it(
        self,
    ) -> None:
        bridge, session_id = self._paired_bridge()
        tab = bridge.get_tab(session_id)
        tab.failure_mode = "manual_verification"
        connection = ClaudeBridgeConnection(
            connection_id="conn_claude_wall",
            bridge=bridge,
            session_id=session_id,
        )
        with pytest.raises(BridgeExecutionError) as excinfo:
            await connection.generate(
                GenerationRequest(prompt="Anything", idempotency_key="claude-wall")
            )
        assert excinfo.value.code == "USER_ACTION_REQUIRED"
        # The wall is reported, never solved: the tab stays waiting for a human.
        assert bridge.get_tab(session_id).state == "WAITING_FOR_USER"

    async def test_claude_bridge_connection_capabilities_are_honest(self) -> None:
        bridge, session_id = self._paired_bridge()
        connection = ClaudeBridgeConnection(
            connection_id="conn_claude_caps",
            bridge=bridge,
            session_id=session_id,
        )
        caps = await connection.capabilities()
        assert caps.streaming == "supported"
        assert caps.agent_mode == "supported"
        # A rendered page yields text only: no native tools, no token counters.
        assert caps.native_tool_calling == "unsupported"
        assert caps.usage_reporting == "unsupported"
        # SPEC §4.4: one in-flight request per tab, extra work queued.
        assert caps.max_concurrency == "partial"

    async def test_claude_bridge_connection_health_follows_the_tab_state(self) -> None:
        bridge, session_id = self._paired_bridge()
        connection = ClaudeBridgeConnection(
            connection_id="conn_claude_health",
            bridge=bridge,
            session_id=session_id,
        )
        health = await connection.health()
        assert health.healthy is True
        assert health.state == "READY"

        missing = ClaudeBridgeConnection(
            connection_id="conn_claude_missing",
            bridge=bridge,
            session_id="no-such-tab",
        )
        missing_health = await missing.health()
        assert missing_health.healthy is False
        assert missing_health.state == "DISCONNECTED"


# --------------------------------------------------------------------------- #
# Provider routing
# --------------------------------------------------------------------------- #


class TestFallbackChain:
    """The chain is the owner's configuration, not a policy hidden in a provider."""

    def test_build_fallback_chain_follows_the_owner_links(self) -> None:
        rows = [
            {"id": "a", "fallback_connection_id": "b"},
            {"id": "b", "fallback_connection_id": "c"},
            {"id": "c", "fallback_connection_id": None},
        ]
        assert build_fallback_chain(rows, "a") == ("b", "c")
        assert build_fallback_chain(rows, "b") == ("c",)
        assert build_fallback_chain(rows, "c") == ()

    def test_build_fallback_chain_stops_at_a_cycle(self) -> None:
        rows = [
            {"id": "a", "fallback_connection_id": "b"},
            {"id": "b", "fallback_connection_id": "a"},
        ]
        assert build_fallback_chain(rows, "a") == ("b",)

    def test_build_fallback_chain_ignores_a_dangling_link(self) -> None:
        rows = [{"id": "a", "fallback_connection_id": "missing"}]
        assert build_fallback_chain(rows, "a") == ("missing",)


class TestProviderRouter:
    """Dispatching across the chain (SPEC §13.3)."""

    @staticmethod
    def _request() -> GenerationRequest:
        return GenerationRequest(prompt="continue the mission", idempotency_key="route-1")

    async def test_router_uses_the_next_configured_connection_on_an_eligible_failure(
        self,
    ) -> None:
        primary = StubConnection(
            connection_id="primary",
            error=ProviderError("RATE_LIMITED", "Provider is rate limited"),
        )
        fallback = StubConnection(connection_id="fallback", content="fallback answer")
        router = ProviderRouter(
            [
                RouteHop(connection_id="primary", connection=primary),
                RouteHop(connection_id="fallback", connection=fallback, is_fallback=True),
            ]
        )

        outcome = await router.dispatch(self._request())

        assert outcome.used_fallback is True
        assert outcome.hop_index == 1
        assert outcome.result.content == "fallback answer"
        assert outcome.result.used_fallback is True
        assert [attempt.outcome for attempt in outcome.attempts] == ["failed", "completed"]
        assert outcome.attempts[0].error_code == "RATE_LIMITED"
        assert primary.calls == 1
        assert fallback.calls == 1

    async def test_router_does_not_switch_outside_the_chain(self) -> None:
        """A terminal failure ends the route; the chain is never left."""
        primary = StubConnection(
            connection_id="primary",
            error=ProviderError("AUTHENTICATION_FAILED", "No credentials"),
        )
        fallback = StubConnection(connection_id="fallback", content="fallback answer")
        outsider = StubConnection(connection_id="outsider", content="should never run")
        router = ProviderRouter(
            [
                RouteHop(connection_id="primary", connection=primary),
                RouteHop(connection_id="fallback", connection=fallback, is_fallback=True),
            ]
        )

        with pytest.raises(ProviderError) as excinfo:
            await router.dispatch(self._request())

        assert excinfo.value.code == "AUTHENTICATION_FAILED"
        assert fallback.calls == 0
        assert outsider.calls == 0

    async def test_router_reports_a_wall_and_moves_the_work_to_the_chain(self) -> None:
        primary = StubConnection(
            connection_id="primary",
            kind="browser_session",
            error=BridgeExecutionError("USER_ACTION_REQUIRED", "Verification wall"),
        )
        fallback = StubConnection(connection_id="fallback", content="fallback answer")
        router = ProviderRouter(
            [
                RouteHop(connection_id="primary", connection=primary),
                RouteHop(connection_id="fallback", connection=fallback, is_fallback=True),
            ]
        )

        outcome = await router.dispatch(self._request())

        assert outcome.used_fallback is True
        assert outcome.wall is not None
        assert outcome.wall.connection_id == "primary"
        assert outcome.wall.code == "USER_ACTION_REQUIRED"
        assert "Verification wall" in outcome.wall.detail

    async def test_router_raises_the_wall_as_a_bridge_error_when_no_fallback_exists(
        self,
    ) -> None:
        """The runtime pauses the run for a human when a wall has no chain."""
        primary = StubConnection(
            connection_id="primary",
            kind="browser_session",
            error=ProviderError("USER_ACTION_REQUIRED", "Verification wall"),
        )
        router = ProviderRouter([RouteHop(connection_id="primary", connection=primary)])

        with pytest.raises(BridgeExecutionError) as excinfo:
            await router.dispatch(self._request())
        assert excinfo.value.code == "USER_ACTION_REQUIRED"

    async def test_router_never_resubmits_an_uncertain_submission(self) -> None:
        """The page may or may not have received the prompt: never again, nowhere else."""
        primary = StubConnection(
            connection_id="primary",
            kind="browser_session",
            error=BridgeExecutionError("UNCERTAIN_SUBMISSION", "Page reloaded mid-stream"),
        )
        fallback = StubConnection(connection_id="fallback", content="fallback answer")
        router = ProviderRouter(
            [
                RouteHop(connection_id="primary", connection=primary),
                RouteHop(connection_id="fallback", connection=fallback, is_fallback=True),
            ]
        )

        with pytest.raises(BridgeExecutionError) as excinfo:
            await router.dispatch(self._request())

        assert excinfo.value.code == "UNCERTAIN_SUBMISSION"
        assert fallback.calls == 0

    async def test_router_walks_the_whole_chain_in_order(self) -> None:
        first = StubConnection(
            connection_id="first", error=ProviderError("PROVIDER_UNAVAILABLE", "down")
        )
        second = StubConnection(
            connection_id="second", error=ProviderError("RATE_LIMITED", "slow down")
        )
        third = StubConnection(connection_id="third", content="third answer")
        router = ProviderRouter(
            [
                RouteHop(connection_id="first", connection=first),
                RouteHop(connection_id="second", connection=second, is_fallback=True),
                RouteHop(connection_id="third", connection=third, is_fallback=True),
            ]
        )

        outcome = await router.dispatch(self._request())

        assert outcome.hop_index == 2
        assert outcome.used_fallback is True
        assert [attempt.connection_id for attempt in outcome.attempts] == [
            "first",
            "second",
            "third",
        ]

    async def test_routed_connection_exposes_the_outcome_and_delegates_capabilities(
        self,
    ) -> None:
        primary = StubConnection(
            connection_id="primary",
            kind="browser_session",
            error=BridgeExecutionError("USER_ACTION_REQUIRED", "Verification wall"),
        )
        fallback = StubConnection(connection_id="fallback", content="fallback answer")
        router = ProviderRouter(
            [
                RouteHop(connection_id="primary", connection=primary),
                RouteHop(connection_id="fallback", connection=fallback, is_fallback=True),
            ]
        )
        connection = RoutedConnection(router)

        assert connection.id == "primary"
        assert connection.kind == "browser_session"
        assert connection.last_outcome is None

        result = await connection.generate(self._request())

        assert result.content == "fallback answer"
        assert result.used_fallback is True
        assert connection.last_outcome is not None
        assert connection.last_outcome.used_fallback is True
        assert connection.wall is not None
        assert connection.wall.code == "USER_ACTION_REQUIRED"

        caps = await connection.capabilities()
        assert caps.max_concurrency == "partial"
        health = await connection.health()
        assert health.healthy is True


# --------------------------------------------------------------------------- #
# Wiring: the application resolves the connection and its chain
# --------------------------------------------------------------------------- #


class TestConnectionResolution:
    """``AppServices`` builds the primary connection plus the owner's chain."""

    @staticmethod
    async def _session() -> AsyncIterator[AsyncSession]:
        factory = get_session_factory()
        async with factory() as session:
            yield session

    async def test_resolve_connection_builds_the_owner_fallback_chain(self, db_env: None) -> None:
        services = AppServices()
        factory = get_session_factory()
        async with factory() as session:
            org = await _organization(session, "org_route")
            await _connection(
                session,
                organization_id=org.id,
                name="primary",
                kind="api",
                provider_instance="claude-sonnet-4-5",
                enabled=False,
            )
            await _connection(
                session,
                organization_id=org.id,
                name="secondary",
                kind="api",
                provider_instance="claude-sonnet-4-5",
                enabled=False,
                fallback_connection_id="conn_primary",
            )
            await session.commit()

            resolved = await services.resolve_connection(session, org.id, "conn_primary")
            assert isinstance(resolved, RoutedConnection)
            hops = resolved.router.hops
            assert [hop.connection_id for hop in hops] == ["conn_primary"]
            # The secondary points at the primary, so the primary's own chain
            # is what is walked; the chain never contains a cycle.
            assert hops[0].is_fallback is False

            secondary = await services.resolve_connection(session, org.id, "conn_secondary")
            assert isinstance(secondary, RoutedConnection)
            assert [hop.connection_id for hop in secondary.router.hops] == [
                "conn_secondary",
                "conn_primary",
            ]
            assert secondary.router.hops[1].is_fallback is True

    async def test_resolve_connection_keeps_the_chain_inside_the_organization(
        self, db_env: None
    ) -> None:
        services = AppServices()
        factory = get_session_factory()
        async with factory() as session:
            org = await _organization(session, "org_scope")
            other = await _organization(session, "org_other")
            await _connection(
                session,
                organization_id=org.id,
                name="primary",
                kind="api",
                provider_instance="claude-sonnet-4-5",
                enabled=False,
                fallback_connection_id="conn_foreign",
            )
            await _connection(
                session,
                organization_id=other.id,
                name="foreign",
                kind="api",
                provider_instance="claude-sonnet-4-5",
                enabled=False,
            )
            await session.commit()

            resolved = await services.resolve_connection(session, org.id, "conn_primary")
            assert isinstance(resolved, RoutedConnection)
            assert [hop.connection_id for hop in resolved.router.hops] == ["conn_primary"]

    async def test_browser_session_claude_provider_uses_the_bridge_connection(
        self, db_env: None
    ) -> None:
        services = AppServices()
        factory = get_session_factory()
        async with factory() as session:
            org = await _organization(session, "org_claude_browser")
            await _connection(
                session,
                organization_id=org.id,
                name="claude",
                kind="browser_session",
                provider_instance="claude",
                config={"session_id": "tab-claude-1"},
            )
            await session.commit()

            resolved = await services.resolve_connection(session, org.id, "conn_claude")
            assert isinstance(resolved, RoutedConnection)
            hop = resolved.router.hops[0]
            assert isinstance(hop.connection, ClaudeBridgeConnection)
            assert hop.connection.session_id == "tab-claude-1"

    async def test_api_claude_provider_uses_the_messages_api_connection(self, db_env: None) -> None:
        services = AppServices()
        factory = get_session_factory()
        async with factory() as session:
            org = await _organization(session, "org_claude_api")
            await _connection(
                session,
                organization_id=org.id,
                name="claude",
                kind="api",
                provider_instance="claude-sonnet-4-5",
                enabled=False,
                config={"max_tokens": 2048},
            )
            await session.commit()

            resolved = await services.resolve_connection(session, org.id, "conn_claude")
            assert isinstance(resolved, RoutedConnection)
            hop = resolved.router.hops[0]
            assert isinstance(hop.connection, ClaudeApiConnection)
            assert hop.connection.model == "claude-sonnet-4-5"
            assert hop.connection.max_tokens == 2048
            # Official APIs stay off until the owner enables them (SPEC §2).
            assert hop.connection.enabled is False


def test_provider_routing_module_has_no_forbidden_bypass() -> None:
    """The routing layer must never solve, bypass or work around a wall."""
    forbidden = (
        "captcha_solver",
        "solve_captcha",
        "bypass_challenge",
        "stealth",
        "document.cookie",
        "chrome.cookies",
    )
    targets = [
        REPO_ROOT / "backend" / "app" / "connections" / "routing.py",
        REPO_ROOT / "backend" / "app" / "connections" / "claude.py",
        REPO_ROOT / "backend" / "app" / "connections" / "errors.py",
    ]
    for path in targets:
        content = path.read_text(encoding="utf-8").lower()
        for needle in forbidden:
            assert needle not in content, f"{needle!r} must not appear in {path.name}"


__all__ = [
    "TestClaudeApiConnection",
    "TestClaudeBridgeConnection",
    "TestConnectionResolution",
    "TestFallbackChain",
    "TestProviderRouter",
]

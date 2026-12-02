"""Protocol interfaces and typed data structures for ModelConnection (docs/SPEC.md §4.4)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

from integrations.browser_bridge.protocol import AgentCommandName, AgentPageState

ConnectionKind = Literal["browser_session", "local", "api", "mcp", "cli", "custom"]
CapabilityLevel = Literal["supported", "partial", "unsupported", "not_verified"]


@dataclass(frozen=True)
class ConnectionCapabilities:
    """Honest capability declaration per SPEC §3.3 & §4.4.

    All eight declared fields — including ``max_concurrency`` and
    ``max_prompt_characters`` — use the §3.3 status vocabulary
    (``supported`` / ``partial`` / ``unsupported`` / ``not_verified``).
    Status mapping for the two capacity fields:

    * ``max_concurrency`` — ``supported`` when the connection serves several
      requests in parallel, ``partial`` when it is single in-flight request
      (browser tabs queue extra work and report a queue position), and
      ``not_verified`` when the transport has never talked to a real provider.
    * ``max_prompt_characters`` — ``supported`` when a documented prompt limit
      is actually enforced, ``partial`` when the limit is declared but only
      enforced upstream, and ``not_verified`` when it is unknown.
    """

    streaming: CapabilityLevel
    native_tool_calling: CapabilityLevel
    structured_output: CapabilityLevel
    multimodal_input: CapabilityLevel
    usage_reporting: CapabilityLevel
    agent_mode: CapabilityLevel
    max_concurrency: CapabilityLevel
    max_prompt_characters: CapabilityLevel

    def to_dict(self) -> dict[str, Any]:
        return {
            "streaming": self.streaming,
            "native_tool_calling": self.native_tool_calling,
            "structured_output": self.structured_output,
            "multimodal_input": self.multimodal_input,
            "usage_reporting": self.usage_reporting,
            "agent_mode": self.agent_mode,
            "max_concurrency": self.max_concurrency,
            "max_prompt_characters": self.max_prompt_characters,
        }


@dataclass(frozen=True)
class ConnectionHealth:
    healthy: bool
    state: str
    latency_ms: int | None = None
    detail: str | None = None


@dataclass(frozen=True)
class GenerationRequest:
    prompt: str
    idempotency_key: str
    system_instructions: str = ""
    tools: list[dict[str, Any]] = field(default_factory=list)
    simulated_delay_ms: int = 5


@dataclass(frozen=True)
class GenerationChunk:
    delta: str
    done: bool = False


@dataclass(frozen=True)
class GenerationResult:
    request_id: str
    connection_id: str
    kind: ConnectionKind
    provider_instance: str
    status: Literal["completed", "failed", "cancelled", "uncertain"]
    content: str
    duration_ms: int
    usage: dict[str, int] | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    used_fallback: bool = False
    error_code: str | None = None
    queue_position: int = 0


@dataclass(frozen=True)
class AgentCommand:
    name: AgentCommandName
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AgentCommandResult:
    ok: bool
    state: AgentPageState
    data: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class ModelConnection(Protocol):
    """Unified connection interface required by SPEC §4.4."""

    id: str
    kind: ConnectionKind

    async def capabilities(self) -> ConnectionCapabilities: ...
    async def generate(self, request: GenerationRequest) -> GenerationResult: ...
    def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]: ...
    async def health(self) -> ConnectionHealth: ...


@runtime_checkable
class AgentModeConnection(ModelConnection, Protocol):
    """Extended interface for browser/provider connections supporting agent/coding mode."""

    async def command(self, cmd: AgentCommand) -> AgentCommandResult: ...
    async def agent_state(self) -> AgentPageState: ...

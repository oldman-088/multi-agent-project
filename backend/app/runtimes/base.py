"""AgentRuntime protocol and typed structures (docs/SPEC.md §4.5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


class UnsupportedOperation(NotImplementedError):
    """Raised when an AgentRuntime does not support an optional lifecycle operation."""


class EmergencyStopActiveError(RuntimeError):
    """Raised when an action is attempted while the global kill switch is engaged."""


@dataclass(frozen=True)
class RuntimeCapabilities:
    supports_pause: bool
    supports_resume: bool
    supports_cancel: bool
    supports_streaming: bool
    supports_checkpoints: bool


@dataclass(frozen=True)
class RunSpec:
    organization_id: str
    agent_id: str
    prompt: str
    conversation_id: str | None = None
    autonomy_level: int | None = None
    actor_id: str | None = None
    mission_id: str | None = None


@dataclass(frozen=True)
class RunHandle:
    run_id: str
    status: str
    agent_id: str
    output_text: str | None = None
    pending_approval_id: str | None = None


@dataclass(frozen=True)
class RunState:
    run_id: str
    status: str
    step: int
    tool_calls_used: int
    output_text: str | None = None
    checkpoint: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class AgentRuntime(Protocol):
    """Unified runtime protocol defined in docs/SPEC.md §4.5."""

    name: str

    async def capabilities(self) -> RuntimeCapabilities: ...
    async def start(self, run: RunSpec) -> RunHandle: ...
    async def cancel(self, run_id: str) -> None: ...
    async def pause(self, run_id: str) -> None: ...
    async def resume(self, run_id: str, input: dict[str, Any] | None = None) -> None: ...
    async def get_state(self, run_id: str) -> RunState: ...

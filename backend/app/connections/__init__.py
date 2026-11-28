"""Unified AI provider connection abstraction (docs/SPEC.md §4.4)."""

from backend.app.connections.base import (
    AgentCommand,
    AgentCommandResult,
    AgentModeConnection,
    CapabilityLevel,
    ConnectionCapabilities,
    ConnectionHealth,
    ConnectionKind,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
    ModelConnection,
)
from backend.app.connections.providers import (
    BrowserSessionConnection,
    LocalOllamaConnection,
    OpenAICompatibleConnection,
)

__all__ = [
    "AgentCommand",
    "AgentCommandResult",
    "AgentModeConnection",
    "BrowserSessionConnection",
    "CapabilityLevel",
    "ConnectionCapabilities",
    "ConnectionHealth",
    "ConnectionKind",
    "GenerationChunk",
    "GenerationRequest",
    "GenerationResult",
    "LocalOllamaConnection",
    "ModelConnection",
    "OpenAICompatibleConnection",
]

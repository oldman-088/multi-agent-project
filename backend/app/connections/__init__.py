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
from backend.app.connections.claude import ClaudeApiConnection, ClaudeBridgeConnection
from backend.app.connections.errors import (
    FALLBACK_ELIGIBLE_CODES,
    WALL_CODES,
    ProviderError,
    ProviderErrorCode,
)
from backend.app.connections.providers import (
    BrowserSessionConnection,
    LocalOllamaConnection,
    OpenAICompatibleConnection,
)
from backend.app.connections.routing import (
    ProviderRouter,
    ProviderWall,
    RouteAttempt,
    RoutedConnection,
    RouteHop,
    RouteOutcome,
    build_fallback_chain,
)

__all__ = [
    "AgentCommand",
    "AgentCommandResult",
    "AgentModeConnection",
    "BrowserSessionConnection",
    "CapabilityLevel",
    "ClaudeApiConnection",
    "ClaudeBridgeConnection",
    "ConnectionCapabilities",
    "ConnectionHealth",
    "ConnectionKind",
    "FALLBACK_ELIGIBLE_CODES",
    "GenerationChunk",
    "GenerationRequest",
    "GenerationResult",
    "LocalOllamaConnection",
    "ModelConnection",
    "OpenAICompatibleConnection",
    "ProviderError",
    "ProviderErrorCode",
    "ProviderRouter",
    "ProviderWall",
    "RouteAttempt",
    "RouteHop",
    "RouteOutcome",
    "RoutedConnection",
    "WALL_CODES",
    "build_fallback_chain",
]

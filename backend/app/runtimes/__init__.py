"""AgentRuntime protocol and built-in Native ReAct runtime (docs/SPEC.md §4.5)."""

from backend.app.runtimes.base import (
    AgentRuntime,
    EmergencyStopActiveError,
    RunHandle,
    RunSpec,
    RunState,
    RuntimeCapabilities,
    UnsupportedOperation,
)
from backend.app.runtimes.native_react import (
    NativeReActRuntime,
    clear_emergency_stop,
    engage_emergency_stop,
    is_emergency_stop_engaged,
)

__all__ = [
    "AgentRuntime",
    "EmergencyStopActiveError",
    "NativeReActRuntime",
    "RunHandle",
    "RunSpec",
    "RunState",
    "RuntimeCapabilities",
    "UnsupportedOperation",
    "clear_emergency_stop",
    "engage_emergency_stop",
    "is_emergency_stop_engaged",
]

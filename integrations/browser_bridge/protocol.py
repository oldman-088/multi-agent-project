"""Protocol constants, typed errors, and normalized payloads for the Local Browser Bridge."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

#: Wire protocol version every frame carries (docs/PROTOCOL.md §6.1).
PROTOCOL_VERSION = "1.0"

CLOSE_INVALID_FRAME = 4400
CLOSE_BAD_CREDENTIAL = 4401
CLOSE_ORIGIN_REFUSED = 4403
CLOSE_PROTOCOL_UNSUPPORTED = 4425
CLOSE_NOT_REGISTERED = 4404
CLOSE_REVOKED = 4408
CLOSE_SCRIPT_TOO_OLD = 4426

MAX_PROMPT_CHARS = 120_000
MAX_RESPONSE_CHARS = 200_000
MAX_TAB_EVENTS = 50
PAIRING_TTL_SECONDS = 300

# --- WebSocket runner limits (docs/PROTOCOL.md §8) ------------------------- #
#: Prompts held for a tab that has not acknowledged them yet.
MAX_QUEUED_PROMPTS_PER_TAB = 20
#: A queued prompt is retried at most this many times before it fails.
MAX_PENDING_DELIVERY_ATTEMPTS = 3
#: Seconds a queued prompt may stay undelivered before it expires.
PENDING_TTL_SECONDS = 300.0
#: Seconds a session credential stays valid without a heartbeat.
SESSION_TOKEN_TTL_SECONDS = 300.0
#: Longest `RESPONSE_DELTA` / `ADAPTER_BROKEN` / `LOG` string the runner keeps.
MAX_FRAME_TEXT_CHARS = 8_000
#: Longest reason the runner echoes back to the client.
MAX_REASON_CHARS = 200


# --- Frame types the standalone runner answers (docs/PROTOCOL.md §6.1) ----- #
class FrameType:
    """Frame names the bridge speaks on ``/ws/bridge``.

    Names mirror ``integrations/userscript/src/security/schema.ts`` and
    ``core/message-handler.ts`` so the shipped bundle and the runner agree.
    """

    # userscript -> bridge
    HEARTBEAT = "HEARTBEAT"
    PAIR = "PAIR"
    PAIR_START = "PAIR_START"
    VERIFICATION_REQUIRED = "VERIFICATION_REQUIRED"
    ADAPTER_BROKEN = "ADAPTER_BROKEN"
    PAGE_STATE = "PAGE_STATE"
    GET_ADAPTER = "GET_ADAPTER"
    RESPONSE = "RESPONSE"
    RESPONSE_DELTA = "RESPONSE_DELTA"
    EVENT = "EVENT"
    ACK = "ACK"
    PULL = "PULL"
    ENQUEUE = "ENQUEUE"
    AGENT_COMMAND_RESULT = "AGENT_COMMAND_RESULT"
    LOG = "LOG"
    # bridge -> userscript
    HEARTBEAT_ACK = "HEARTBEAT_ACK"
    PAIRING_RESULT = "PAIRING_RESULT"
    PAIRING_CHALLENGE = "PAIRING_CHALLENGE"
    SEND_MESSAGE = "SEND_MESSAGE"
    ADAPTER = "ADAPTER"
    PENDING = "PENDING"
    CANCEL = "CANCEL"
    AGENT_COMMAND = "AGENT_COMMAND"
    ERROR = "ERROR"


#: Client frames a socket may send before it has proven its credential.
UNAUTHENTICATED_FRAMES = frozenset({FrameType.HEARTBEAT, FrameType.PAIR, FrameType.PAIR_START})


BridgeSessionState = Literal[
    "DISCONNECTED",
    "PAIRING_REQUIRED",
    "CONNECTING",
    "CONNECTED",
    "AUTHENTICATED",
    "READY",
    "BUSY",
    "WAITING_FOR_USER",
    "RATE_LIMITED",
    "SESSION_EXPIRED",
    "PROVIDER_UNAVAILABLE",
    "ERROR",
]

AgentPageState = Literal[
    "ready",
    "generating",
    "idle",
    "keep_working_visible",
    "tool_call_limit",
    "pr_ready",
    "needs_human",
    "offline",
]

AgentCommandName = Literal[
    "new_session",
    "submit",
    "keep_working",
    "stop",
    "read_last_reply",
    "selector_test",
    "select_repo",
    "create_pr",
    "close_feedback",
]

BridgeErrorCode = Literal[
    "SELECTOR_NOT_FOUND",
    "SEND_FAILED",
    "GENERATION_TIMEOUT",
    "SESSION_EXPIRED",
    "RATE_LIMITED",
    "USER_ACTION_REQUIRED",
    "TOOL_CALL_LIMIT",
    "UNCERTAIN_SUBMISSION",
]

READ_ONLY_OR_STOP_COMMANDS: frozenset[str] = frozenset({"stop", "read_last_reply", "selector_test"})


class BridgeHandshakeError(PermissionError):
    """Raised when a WebSocket/bridge handshake fails security or version checks."""

    def __init__(self, close_code: int, message: str) -> None:
        super().__init__(message)
        self.close_code = close_code


class BridgeExecutionError(RuntimeError):
    """Typed operational error raised during browser-tab execution."""

    def __init__(self, code: BridgeErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: BridgeErrorCode = code


class BridgeQueueError(RuntimeError):
    """Raised when a tab-side queue operation cannot be honoured.

    ``close_code`` is non-``None`` when the offender is the socket itself (the
    runner closes the connection); otherwise the frame is answered with an
    ``ERROR`` frame and the connection stays open.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        request_id: str | None = None,
        close_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.request_id = request_id
        self.close_code = close_code


def validate_loopback_bind(host: str) -> str:
    """Enforce SPEC §3.2: the bridge binds exclusively to loopback."""
    normalized = host.strip()
    if normalized not in {"127.0.0.1", "::1"}:
        raise ValueError(f"Local Browser Bridge must bind to 127.0.0.1 or ::1 only, got {host!r}")
    return normalized


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse ``MAJOR.MINOR.PATCH`` for userscript version handshake checks."""
    parts = version.strip().lstrip("v").split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise ValueError(f"Invalid semantic version: {version!r}")
    return (int(parts[0]), int(parts[1]), int(parts[2]))


@dataclass(frozen=True)
class NormalizedBridgeResponse:
    """Normalized browser-session response shape defined in SPEC §6 Phase 1.5."""

    request_id: str
    idempotency_key: str
    connection_id: str
    provider_instance: str
    status: Literal["completed", "failed", "cancelled", "uncertain"]
    content: str
    duration_ms: int
    kind: Literal["browser_session"] = "browser_session"
    attachments: list[dict[str, Any]] = field(default_factory=list)
    usage: None = None
    error: dict[str, str] | None = None
    queue_position: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "idempotency_key": self.idempotency_key,
            "connection_id": self.connection_id,
            "kind": self.kind,
            "provider_instance": self.provider_instance,
            "status": self.status,
            "content": self.content,
            "attachments": list(self.attachments),
            "usage": None,
            "error": self.error,
            "duration_ms": self.duration_ms,
            "queue_position": self.queue_position,
        }

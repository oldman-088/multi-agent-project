"""Local Browser Bridge service: pairing, session state machine, and per-tab queue.

The service is transport-agnostic: :class:`LocalBrowserBridge` owns pairing, device
and session credentials, the per-tab wait queue (with replay after a reconnect), and
adapter manifests. ``integrations/browser_bridge/src/app.py`` is the WebSocket
runner that feeds it frames and delivers ``SEND_MESSAGE`` to the paired tab.
"""

from __future__ import annotations

import asyncio
import secrets
import string
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Literal, get_args

from backend.app.core.security import hash_token, redact_secrets
from integrations.browser_bridge.adapters import AdapterRegistry
from integrations.browser_bridge.protocol import (
    CLOSE_BAD_CREDENTIAL,
    CLOSE_NOT_REGISTERED,
    CLOSE_ORIGIN_REFUSED,
    CLOSE_REVOKED,
    CLOSE_SCRIPT_TOO_OLD,
    MAX_FRAME_TEXT_CHARS,
    MAX_PENDING_DELIVERY_ATTEMPTS,
    MAX_PROMPT_CHARS,
    MAX_QUEUED_PROMPTS_PER_TAB,
    MAX_REASON_CHARS,
    MAX_RESPONSE_CHARS,
    MAX_TAB_EVENTS,
    PAIRING_TTL_SECONDS,
    PENDING_TTL_SECONDS,
    READ_ONLY_OR_STOP_COMMANDS,
    SESSION_TOKEN_TTL_SECONDS,
    AgentCommandName,
    AgentPageState,
    BridgeErrorCode,
    BridgeExecutionError,
    BridgeHandshakeError,
    BridgeQueueError,
    BridgeSessionState,
    FrameType,
    NormalizedBridgeResponse,
    parse_semver,
    validate_loopback_bind,
)

#: States a queued prompt can be in (docs/PROTOCOL.md §6.1.3).
PendingStatus = Literal["QUEUED", "DELIVERED"]

#: Bridge statuses a tab may report in a `RESPONSE` frame.
_CLIENT_STATUSES = frozenset({"completed", "failed", "cancelled", "uncertain"})

#: Typed error codes the protocol allows a tab to report (§7), from the Literal.
_BRIDGE_ERROR_CODES = frozenset(get_args(BridgeErrorCode))

#: How many answered requests stay remembered for a retry (docs/PROTOCOL.md §8).
MAX_RESOLVED_PAYLOADS = 256

#: Page states a `PAGE_STATE` frame may report (§4).
_PAGE_STATES = frozenset(
    {
        "ready",
        "generating",
        "idle",
        "keep_working_visible",
        "tool_call_limit",
        "pr_ready",
        "needs_human",
        "offline",
    }
)


@dataclass
class PairingChallenge:
    code: str
    organization_id: str
    expires_at: float
    consumed: bool = False


@dataclass
class PairedDevice:
    device_id: str
    organization_id: str
    name: str
    credential_hash: str
    userscript_version: str
    origin: str
    revoked: bool = False
    session_token_hash: str | None = None
    #: Monotonic deadline of the heartbeat-renewed session credential (§2 step 4).
    session_token_expires_at: float = 0.0
    #: Monotonic time of the last frame that renewed the session credential.
    session_token_renewed_at: float = 0.0
    session_id: str | None = None


@dataclass
class PendingPrompt:
    """One prompt waiting for the paired tab to accept, answer, or lose it."""

    request_id: str
    prompt: str
    idempotency_key: str
    connection_id: str
    queue_position: int = 0
    status: PendingStatus = "QUEUED"
    attempts: int = 0
    enqueued_at: float = field(default_factory=time.monotonic)
    delivered_at: float | None = None
    acknowledged: bool = False
    delta_chars: int = 0

    def send_frame(self, selector: str) -> dict[str, Any]:
        """The `SEND_MESSAGE` frame the userscript writes into the page."""

        return {
            "protocol_version": "1.0",
            "type": FrameType.SEND_MESSAGE,
            "request_id": self.request_id,
            "prompt": self.prompt,
            "idempotency_key": self.idempotency_key,
            "selector": selector,
            "queue_position": self.queue_position,
            "queue_length": 0,
            "attempt": self.attempts,
        }

    def manifest(self, queue_length: int) -> dict[str, Any]:
        """Queue bookkeeping — identifiers, positions, and ages, never prompt text."""

        return {
            "request_id": self.request_id,
            "idempotency_key": self.idempotency_key,
            "status": self.status,
            "queue_position": self.queue_position,
            "queue_length": queue_length,
            "attempts": self.attempts,
            "acknowledged": self.acknowledged,
            "delta_chars": self.delta_chars,
            "age_seconds": round(max(0.0, time.monotonic() - self.enqueued_at), 3),
        }


@dataclass
class TabSession:
    session_id: str
    device_id: str
    organization_id: str
    profile_name: str
    tab_id: str
    provider: str
    state: BridgeSessionState = "READY"
    agent_page_state: AgentPageState = "ready"
    url: str = "http://mock.local/chat"
    title: str = "Mock AI Provider"
    selected_repo: str | None = None
    last_reply: str = ""
    dom_selectors: set[str] = field(
        default_factory=lambda: {
            "#prompt-textarea",
            "#send-button",
            "#stop-button",
            ".assistant-reply",
            ".generating-spinner",
            "#keep-working-btn",
            "#create-pr-btn",
            "#repo-select",
        }
    )
    failure_mode: str | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    waiting_count: int = 0
    in_flight: int = 0
    max_observed_in_flight: int = 0
    events: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_TAB_EVENTS))
    #: The live `/ws/bridge` socket for this tab, set by the runner on accept.
    websocket: Any | None = None
    #: Prompts awaiting delivery or answer, oldest first (docs/PROTOCOL.md §6.1.3).
    pending: list[PendingPrompt] = field(default_factory=list)
    #: Requests the runner is waiting on a `RESPONSE` frame for.
    waiters: dict[str, asyncio.Future[dict[str, Any]]] = field(default_factory=dict)
    #: Streamed `RESPONSE_DELTA` text per request, used if the final `RESPONSE` is empty.
    stream_buffers: dict[str, list[str]] = field(default_factory=dict)
    #: Whether a socket has ever been attached (used to pick replay vs. emulation).
    socket_generation: int = 0
    last_frame_at: float = 0.0
    client_logs: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_TAB_EVENTS))

    @property
    def queue_length(self) -> int:
        return len(self.pending)

    def queued_prompt(self, request_id: str) -> PendingPrompt | None:
        for item in self.pending:
            if item.request_id == request_id:
                return item
        return None

    def record(self, event: str, **fields: Any) -> None:
        """Append a redacted, identifier-only event to the tab transcript."""

        entry: dict[str, Any] = {"type": event, "ts": time.time()}
        for key, value in fields.items():
            entry[key] = redact_secrets(value) if isinstance(value, str) else value
        self.events.append(entry)


class LocalBrowserBridge:
    """Hardened Local Browser Bridge enforcing SPEC §3.1, §3.2, §4.4, and §6 Phase 1."""

    def __init__(
        self,
        *,
        bind_host: str = "127.0.0.1",
        bind_port: int = 8765,
        allowed_origins: tuple[str, ...] = (
            "http://mock.local",
            "http://127.0.0.1:3000",
            "http://localhost:3000",
            "http://127.0.0.1:8000",
            "http://localhost:8000",
        ),
        min_userscript_version: str = "1.0.0",
    ) -> None:
        self.bind_host = validate_loopback_bind(bind_host)
        self.bind_port = bind_port
        self.allowed_origins = set(allowed_origins)
        self.min_userscript_version = min_userscript_version
        self.adapters = AdapterRegistry()

        self._pairings: dict[str, PairingChallenge] = {}
        self._devices: dict[str, PairedDevice] = {}
        self._tabs: dict[str, TabSession] = {}
        self._idempotency_cache: dict[str, NormalizedBridgeResponse] = {}
        #: Answers that arrived without a waiting caller, kept for a safe retry.
        self._resolved_payloads: dict[str, dict[str, Any]] = {}
        self._operational_logs: list[dict[str, Any]] = []
        self.notifications: list[dict[str, Any]] = []

        # Hard security invariant counters (must remain 0 forever — SPEC §3.1 / §13.4).
        self.cookies_accessed: int = 0
        self.verification_interactions: int = 0
        self.identity_rotations: int = 0

    def _record_operational_log(
        self,
        *,
        event: str,
        request_id: str | None = None,
        session_id: str | None = None,
        prompt_length: int | None = None,
        response_length: int | None = None,
        duration_ms: int | None = None,
        state: str | None = None,
    ) -> None:
        """Log only IDs, lengths, durations, and states — never prompt/response text (SPEC §3.2)."""
        entry: dict[str, Any] = {"event": event, "ts": time.time()}
        if request_id is not None:
            entry["request_id"] = request_id
        if session_id is not None:
            entry["session_id"] = session_id
        if prompt_length is not None:
            entry["prompt_length"] = prompt_length
        if response_length is not None:
            entry["response_length"] = response_length
        if duration_ms is not None:
            entry["duration_ms"] = duration_ms
        if state is not None:
            entry["state"] = state
        self._operational_logs.append(entry)

    def operational_logs(self) -> list[dict[str, Any]]:
        return list(self._operational_logs)

    def record_adapter_broken(
        self, request_id: str | None = None, reason: str = "", session_id: str | None = None
    ) -> None:
        """Record an adapter failure without retaining page text or selector details.

        ``reason`` is client-supplied, so it is bounded, redacted, and kept only in the
        tab transcript; the operational log holds the identifier and nothing else.
        """

        safe_reason = str(redact_secrets(reason[:MAX_REASON_CHARS]))[:MAX_REASON_CHARS]
        self._record_operational_log(
            event="adapter.broken",
            request_id=request_id[:80] if request_id else None,
            session_id=session_id,
        )
        if session_id is None:
            return
        tab = self.get_tab(session_id)
        tab.record(
            "adapter.broken",
            request_id=request_id[:80] if request_id else None,
            reason=safe_reason,
        )
        tab.agent_page_state = "needs_human"

    def validate_origin(self, origin: str) -> None:
        if origin not in self.allowed_origins:
            raise BridgeHandshakeError(
                CLOSE_ORIGIN_REFUSED, f"Origin {origin!r} is not in bridge allow-list"
            )

    def validate_userscript_version(self, version: str) -> None:
        try:
            current = parse_semver(version)
            minimum = parse_semver(self.min_userscript_version)
        except ValueError as exc:
            raise BridgeHandshakeError(CLOSE_SCRIPT_TOO_OLD, str(exc)) from exc
        if current < minimum:
            raise BridgeHandshakeError(
                CLOSE_SCRIPT_TOO_OLD,
                f"Userscript {version} is older than required {self.min_userscript_version}",
            )

    def start_pairing(
        self,
        organization_id: str,
        *,
        ttl_seconds: int = PAIRING_TTL_SECONDS,
    ) -> PairingChallenge:
        alphabet = string.ascii_uppercase + string.digits
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        challenge = PairingChallenge(
            code=code,
            organization_id=organization_id,
            expires_at=time.time() + ttl_seconds,
        )
        self._pairings[code] = challenge
        return challenge

    def complete_pairing(
        self,
        *,
        code: str,
        organization_id: str,
        device_name: str = "Owner Browser Profile",
        origin: str = "http://mock.local",
        userscript_version: str = "1.0.0",
        provider: str = "mock",
        profile_name: str = "default",
        tab_id: str = "tab-1",
    ) -> tuple[PairedDevice, TabSession, str]:
        self.validate_origin(origin)
        self.validate_userscript_version(userscript_version)

        normalized_code = code.strip().upper()
        challenge = self._pairings.get(normalized_code)
        if challenge is None or challenge.organization_id != organization_id:
            raise BridgeHandshakeError(CLOSE_BAD_CREDENTIAL, "Invalid pairing code")
        if challenge.consumed:
            raise BridgeHandshakeError(CLOSE_BAD_CREDENTIAL, "Pairing code was already used")
        if time.time() > challenge.expires_at:
            raise BridgeHandshakeError(CLOSE_BAD_CREDENTIAL, "Pairing code has expired")

        challenge.consumed = True
        raw_credential = f"devcred_{secrets.token_urlsafe(24)}"
        device_id = f"dev_{secrets.token_hex(8)}"
        device = PairedDevice(
            device_id=device_id,
            organization_id=organization_id,
            name=device_name,
            credential_hash=hash_token(raw_credential),
            userscript_version=userscript_version,
            origin=origin,
        )
        self._devices[device_id] = device

        session_id = f"bses_{secrets.token_hex(8)}"
        tab_session = TabSession(
            session_id=session_id,
            device_id=device_id,
            organization_id=organization_id,
            profile_name=profile_name,
            tab_id=tab_id,
            provider=provider,
            state="READY",
            agent_page_state="ready",
        )
        self._tabs[session_id] = tab_session
        self._record_operational_log(event="device.paired", session_id=session_id, state="READY")
        return device, tab_session, raw_credential

    def authenticate_handshake(
        self,
        *,
        device_id: str,
        raw_credential: str,
        origin: str,
        userscript_version: str,
    ) -> str:
        """Validate WebSocket handshake and issue a short-lived heartbeat session token."""
        self.validate_origin(origin)
        self.validate_userscript_version(userscript_version)
        device = self._devices.get(device_id)
        if device is None:
            raise BridgeHandshakeError(CLOSE_NOT_REGISTERED, "Device is not registered")
        if device.revoked:
            raise BridgeHandshakeError(CLOSE_REVOKED, "Device credential has been revoked")
        if hash_token(raw_credential) != device.credential_hash:
            raise BridgeHandshakeError(CLOSE_BAD_CREDENTIAL, "Invalid device credential")
        short_token = f"bst_{secrets.token_urlsafe(18)}"
        device.session_token_hash = hash_token(short_token)
        device.origin = origin
        device.userscript_version = userscript_version
        self.touch_session(device_id)
        tab = self.tab_for_device(device_id)
        if tab is not None:
            device.session_id = tab.session_id
            if tab.state in {
                "DISCONNECTED",
                "PAIRING_REQUIRED",
                "CONNECTING",
                "CONNECTED",
                "AUTHENTICATED",
            }:
                tab.state = "READY"
                tab.agent_page_state = "ready"
            tab.record("socket.authenticated", session_id=tab.session_id, state=tab.state)
        self._record_operational_log(
            event="socket.authenticated",
            session_id=None if tab is None else tab.session_id,
            state=None if tab is None else tab.state,
        )
        return short_token

    def revoke_device(self, device_id: str) -> None:
        device = self._devices.get(device_id)
        if device is None:
            raise KeyError(f"Unknown device {device_id}")
        device.revoked = True
        device.session_token_hash = None
        for tab in self._tabs.values():
            if tab.device_id != device_id:
                continue
            tab.state = "DISCONNECTED"
            tab.agent_page_state = "offline"
            for item in list(tab.pending):
                self._drop_pending(tab, item)
                self._resolve_waiter(
                    tab,
                    item.request_id,
                    {
                        "status": "failed",
                        "content": "",
                        "error": {
                            "code": "SESSION_EXPIRED",
                            "message": "Device revoked; queued prompt dropped",
                        },
                        "duration_ms": 0,
                    },
                )
                tab.record("prompt.dropped", request_id=item.request_id, reason="device_revoked")
            self._request_socket_close(tab, CLOSE_REVOKED)
        self._record_operational_log(event="device.revoked", state="DISCONNECTED")

    def _request_socket_close(self, tab: TabSession, close_code: int) -> None:
        """Best-effort close of a live socket from synchronous code."""

        websocket = tab.websocket
        if websocket is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(websocket.close(close_code))

    def get_tab(self, session_id: str) -> TabSession:
        tab = self._tabs.get(session_id)
        if tab is None:
            raise KeyError(f"Unknown browser tab session {session_id}")
        return tab

    def list_tabs(self, organization_id: str | None = None) -> list[TabSession]:
        tabs = list(self._tabs.values())
        if organization_id is not None:
            tabs = [t for t in tabs if t.organization_id == organization_id]
        return tabs

    def set_tab_failure_mode(self, session_id: str, mode: str | None) -> None:
        tab = self.get_tab(session_id)
        tab.failure_mode = mode

    def trigger_waiting_for_user(
        self, session_id: str, reason: str = "manual_verification"
    ) -> None:
        """Transition tab to WAITING_FOR_USER without touching verification UI (SPEC §3.1)."""
        tab = self.get_tab(session_id)
        tab.state = "WAITING_FOR_USER"
        tab.agent_page_state = "needs_human"
        event_item = {"type": "waiting_for_user", "reason": reason, "ts": time.time()}
        tab.events.append(event_item)
        self.notifications.append(
            {
                "session_id": session_id,
                "organization_id": tab.organization_id,
                "banner": "This agent needs you",
                "reason": reason,
            }
        )
        self._record_operational_log(
            event="tab.waiting_for_user", session_id=session_id, state=tab.state
        )

    def resolve_waiting_for_user(self, session_id: str) -> TabSession:
        """Resume tab after the human clears verification in Live Browser panel."""
        tab = self.get_tab(session_id)
        tab.failure_mode = None
        tab.state = "READY"
        tab.agent_page_state = "ready"
        tab.events.append({"type": "resumed", "ts": time.time()})
        self._record_operational_log(event="tab.resumed", session_id=session_id, state="READY")
        return tab

    # ------------------------------------------------------------------ #
    # Session credentials and socket binding (docs/PROTOCOL.md §2, §4)
    # ------------------------------------------------------------------ #

    def tab_for_device(self, device_id: str) -> TabSession | None:
        """The tab a paired device owns, or ``None`` when it has none."""

        for tab in self._tabs.values():
            if tab.device_id == device_id:
                return tab
        return None

    def pairing_organization(self, code: str) -> str | None:
        """The organization a not-yet-consumed pairing code belongs to."""

        challenge = self._pairings.get(code.strip().upper())
        return None if challenge is None else challenge.organization_id

    def touch_session(
        self, device_id: str, *, ttl_seconds: float = SESSION_TOKEN_TTL_SECONDS
    ) -> None:
        """Renew the heartbeat-bound expiry of a device session credential."""

        device = self._devices.get(device_id)
        if device is None:
            return
        now = time.monotonic()
        device.session_token_renewed_at = now
        device.session_token_expires_at = now + ttl_seconds

    def validate_session(self, *, device_id: str, credential: str) -> TabSession:
        """Re-validate a credential presented on any post-handshake frame.

        A socket that survives its handshake keeps proving itself: the accepted
        credential is either the device credential (a freshly reconnected
        userscript) or the heartbeat-renewed session token. Expiry is checked on
        every frame, so a revoked or idle device cannot keep driving a tab.
        """

        device = self._devices.get(device_id)
        if device is None:
            raise BridgeHandshakeError(CLOSE_NOT_REGISTERED, "Device is not registered")
        if device.revoked:
            raise BridgeHandshakeError(CLOSE_REVOKED, "Device credential has been revoked")
        presented = hash_token(credential) if credential else None
        accepted = {device.credential_hash, device.session_token_hash} - {None}
        if presented is None or presented not in accepted:
            raise BridgeHandshakeError(CLOSE_BAD_CREDENTIAL, "Invalid session credential")
        if device.session_token_expires_at and time.monotonic() > device.session_token_expires_at:
            raise BridgeHandshakeError(
                CLOSE_BAD_CREDENTIAL, "Session credential expired; a heartbeat is required"
            )
        tab = self.tab_for_device(device_id)
        if tab is None:
            raise BridgeHandshakeError(CLOSE_NOT_REGISTERED, "Device has no browser tab session")
        self.touch_session(device_id)
        return tab

    def pair_over_socket(
        self,
        *,
        code: str,
        origin: str,
        userscript_version: str,
    ) -> dict[str, Any]:
        """Complete a pairing from the WebSocket and return the socket credentials.

        The organization comes from the pairing code itself, never from the frame,
        so a local socket cannot claim somebody else's tenant.
        """

        organization_id = self.pairing_organization(code)
        if organization_id is None:
            raise BridgeHandshakeError(CLOSE_BAD_CREDENTIAL, "Invalid pairing code")
        device, tab, raw_credential = self.complete_pairing(
            code=code,
            organization_id=organization_id,
            origin=origin,
            userscript_version=userscript_version,
        )
        session_token = self.authenticate_handshake(
            device_id=device.device_id,
            raw_credential=raw_credential,
            origin=origin,
            userscript_version=userscript_version,
        )
        return {
            "type": FrameType.PAIRING_RESULT,
            "ok": True,
            "device_id": device.device_id,
            "device_token": raw_credential,
            "session_id": tab.session_id,
            "session_token": session_token,
            "protocol_version": "1.0",
            "provider": tab.provider,
        }

    def attach_socket(self, session_id: str, websocket: Any) -> TabSession:
        """Bind the live `/ws/bridge` socket to a tab session."""

        tab = self.get_tab(session_id)
        tab.websocket = websocket
        tab.socket_generation += 1
        if tab.state in {
            "DISCONNECTED",
            "PAIRING_REQUIRED",
            "CONNECTING",
            "CONNECTED",
            "AUTHENTICATED",
        }:
            tab.state = "READY"
            tab.agent_page_state = "ready"
        tab.record("socket.attached", session_id=session_id, state=tab.state)
        self._record_operational_log(
            event="socket.attached", session_id=session_id, state=tab.state
        )
        return tab

    def detach_socket(self, session_id: str, websocket: Any) -> TabSession | None:
        """Drop a socket binding, but only when it is still the current socket."""

        tab = self._tabs.get(session_id)
        if tab is None:
            return None
        if tab.websocket is not websocket:
            return tab
        tab.websocket = None
        if tab.state not in {"DISCONNECTED", "WAITING_FOR_USER"}:
            tab.state = "CONNECTED"
            tab.agent_page_state = "offline"
        tab.record("socket.detached", session_id=session_id, state=tab.state)
        self._record_operational_log(
            event="socket.detached", session_id=session_id, state=tab.state
        )
        return tab

    # ------------------------------------------------------------------ #
    # Per-tab wait queue, replay, and retry (docs/PROTOCOL.md §6.1.3)
    # ------------------------------------------------------------------ #

    def queue_prompt(
        self,
        *,
        session_id: str,
        prompt: str,
        connection_id: str,
        idempotency_key: str,
        request_id: str | None = None,
    ) -> tuple[PendingPrompt, bool]:
        """Append a prompt to the tab queue; returns ``(item, reused)``."""

        if len(prompt) > MAX_PROMPT_CHARS:
            raise ValueError(f"Prompt exceeds maximum {MAX_PROMPT_CHARS} characters")
        tab = self.get_tab(session_id)
        for item in tab.pending:
            if item.idempotency_key == idempotency_key:
                return item, True
        if len(tab.pending) >= MAX_QUEUED_PROMPTS_PER_TAB:
            raise BridgeQueueError(
                "QUEUE_FULL",
                f"Tab queue is full ({MAX_QUEUED_PROMPTS_PER_TAB} prompts); retry later",
                request_id=request_id,
            )
        item = PendingPrompt(
            request_id=request_id or f"req_{secrets.token_hex(8)}",
            prompt=prompt,
            idempotency_key=idempotency_key,
            connection_id=connection_id,
            queue_position=len(tab.pending),
        )
        tab.pending.append(item)
        for position, queued in enumerate(tab.pending):
            queued.queue_position = position
        tab.record(
            "prompt.queued",
            request_id=item.request_id,
            prompt_length=len(prompt),
            queue_position=item.queue_position,
        )
        self._record_operational_log(
            event="prompt.queued",
            request_id=item.request_id,
            session_id=session_id,
            prompt_length=len(prompt),
            state=tab.state,
        )
        return item, False

    def pending_manifest(self, session_id: str) -> dict[str, Any]:
        """The `PENDING` frame: what the tab still owes, without any prompt text."""

        tab = self.get_tab(session_id)
        return {
            "protocol_version": "1.0",
            "type": FrameType.PENDING,
            "session_id": session_id,
            "queue_length": len(tab.pending),
            "prompts": [item.manifest(len(tab.pending)) for item in tab.pending],
        }

    def expire_pending(self, session_id: str, *, reason: str = "generation_timeout") -> None:
        """Fail every queued prompt that ran out of attempts or time."""

        tab = self.get_tab(session_id)
        if not tab.pending:
            return
        now = time.monotonic()
        stale = [
            item
            for item in list(tab.pending)
            if item.attempts >= MAX_PENDING_DELIVERY_ATTEMPTS
            or (now - item.enqueued_at) > PENDING_TTL_SECONDS
        ]
        for item in stale:
            self._drop_pending(tab, item)
            self._resolve_waiter(
                tab,
                item.request_id,
                {
                    "status": "failed",
                    "error": {
                        "code": "GENERATION_TIMEOUT",
                        "message": f"Queued prompt was never answered ({reason})",
                    },
                    "content": "",
                    "duration_ms": int((now - item.enqueued_at) * 1000),
                },
            )
            tab.record(
                "prompt.expired",
                request_id=item.request_id,
                attempts=item.attempts,
                reason=redact_secrets(reason)[:MAX_REASON_CHARS],
            )
            self._record_operational_log(
                event="prompt.expired",
                request_id=item.request_id,
                session_id=session_id,
                state=tab.state,
            )

    def pull_next_prompt(self, session_id: str) -> dict[str, Any] | None:
        """Hand the tab the next prompt it has not acknowledged yet.

        Returns the ready-to-send `SEND_MESSAGE` frame, or ``None`` when the queue
        holds nothing the tab is allowed to take right now.
        """

        tab = self.get_tab(session_id)
        self.expire_pending(session_id)
        head = self._next_eligible(tab)
        if head is None or head.status != "QUEUED":
            # A prompt the tab already holds belongs to `replay_pending`, never to a
            # pull: exactly one request is in flight per tab (docs/PROTOCOL.md §8).
            return None
        return self._mark_delivered(tab, head)

    def replay_pending(self, session_id: str) -> list[dict[str, Any]]:
        """Frames to re-send to a tab that just reconnected.

        Only prompts the tab never acknowledged are replayed — an acknowledged
        prompt is in the provider's hands and resending it would double-submit
        (SPEC §6 Phase 1.5, docs/PROTOCOL.md §9).
        """

        tab = self.get_tab(session_id)
        self.expire_pending(session_id, reason="reconnect")
        frames: list[dict[str, Any]] = []
        item = self._next_eligible(tab)
        if item is not None:
            # An acknowledged prompt is already in the provider page: replaying it would
            # double-submit, so only the un-acknowledged head is offered again.
            frame = self._mark_delivered(tab, item)
            frame["replayed"] = True
            frame["attempt"] = item.attempts
            tab.record(
                "prompt.replayed",
                request_id=item.request_id,
                attempt=item.attempts,
                queue_position=item.queue_position,
            )
            frames.append(frame)
        if frames:
            self._record_operational_log(
                event="queue.replayed",
                session_id=session_id,
                prompt_length=sum(len(f["prompt"]) for f in frames),
                state=tab.state,
            )
        return frames

    def acknowledge_prompt(self, session_id: str, request_id: str) -> bool:
        """Record that the tab accepted a prompt, so it is never replayed again."""

        tab = self.get_tab(session_id)
        item = tab.queued_prompt(request_id)
        if item is None:
            return False
        item.acknowledged = True
        tab.record("prompt.acknowledged", request_id=request_id, attempt=item.attempts)
        self._record_operational_log(
            event="prompt.acknowledged", request_id=request_id, session_id=session_id
        )
        return True

    def note_response_delta(self, session_id: str, request_id: str, delta: str) -> int:
        """Buffer one streamed chunk; returns the characters held for the request.

        Deltas are never queued as prompts of their own — a stray or unsolicited
        chunk must not be able to block the head of a tab's queue.
        """

        tab = self.get_tab(session_id)
        text = str(redact_secrets(delta[:MAX_FRAME_TEXT_CHARS]))
        buffer = tab.stream_buffers.setdefault(request_id, [])
        if sum(len(chunk) for chunk in buffer) + len(text) > MAX_RESPONSE_CHARS:
            return sum(len(chunk) for chunk in buffer)
        buffer.append(text)
        item = tab.queued_prompt(request_id)
        if item is not None:
            item.delta_chars = sum(len(chunk) for chunk in buffer)
        return item.delta_chars if item is not None else sum(len(chunk) for chunk in buffer)

    def note_client_event(
        self,
        session_id: str,
        request_id: str | None,
        code: str,
        detail: str,
    ) -> None:
        """Fold a typed client error into the tab state and any waiting request."""

        tab = self.get_tab(session_id)
        safe_code = code if code in _BRIDGE_ERROR_CODES else "SEND_FAILED"
        reason = redact_secrets(detail[:MAX_REASON_CHARS])
        if safe_code in {"USER_ACTION_REQUIRED", "RATE_LIMITED", "SESSION_EXPIRED"}:
            tab.state = (
                "WAITING_FOR_USER"
                if safe_code == "USER_ACTION_REQUIRED"
                else "RATE_LIMITED"
                if safe_code == "RATE_LIMITED"
                else "SESSION_EXPIRED"
            )
            tab.agent_page_state = (
                "needs_human" if safe_code == "USER_ACTION_REQUIRED" else "offline"
            )
            tab.record("client.event", request_id=request_id, code=safe_code, reason=reason)
        if request_id is not None:
            self._resolve_waiter(
                tab,
                request_id,
                {
                    "status": "failed",
                    "content": "",
                    "error": {"code": safe_code, "message": str(reason)},
                    "duration_ms": 0,
                },
            )
            item = tab.queued_prompt(request_id)
            if item is not None:
                self._drop_pending(tab, item)
        self._record_operational_log(
            event="client.event",
            request_id=request_id[:80] if request_id else None,
            session_id=session_id,
            state=tab.state,
        )

    def note_page_state(
        self,
        session_id: str,
        *,
        state: str,
        generating: bool = False,
        stop_selectors_present: int = 0,
        title: str = "",
        url: str = "",
    ) -> TabSession:
        """Store a `PAGE_STATE` report; a human wall parks the tab, never auto-solved."""

        tab = self.get_tab(session_id)
        reported = state if state in _PAGE_STATES else "ready"
        if generating:
            reported = "generating"
        if stop_selectors_present > 0 and reported not in {"needs_human", "tool_call_limit"}:
            reported = "needs_human"
        tab.agent_page_state = reported  # type: ignore[assignment]
        if title:
            tab.title = str(redact_secrets(title[:200]))
        if url:
            tab.url = str(redact_secrets(url[:2_000]))
        if reported in {"needs_human", "tool_call_limit"}:
            if tab.state != "WAITING_FOR_USER":
                self.trigger_waiting_for_user(session_id, reason="page_state_wall")
        elif tab.state == "WAITING_FOR_USER":
            self.resolve_waiting_for_user(session_id)
        elif tab.state not in {"DISCONNECTED", "WAITING_FOR_USER"}:
            tab.state = "BUSY" if reported == "generating" else "READY"
        tab.record("page.state", state=reported, generating=generating)
        return tab

    def note_client_log(self, session_id: str, level: str, message: str) -> None:
        """Keep a bounded, redacted copy of the client's own log line."""

        tab = self.get_tab(session_id)
        safe_level = level if level in {"debug", "info", "warn", "error"} else "info"
        text = str(redact_secrets(message[:MAX_FRAME_TEXT_CHARS]))
        tab.client_logs.append(
            {"level": safe_level, "message": text, "ts": time.time(), "length": len(text)}
        )
        self._record_operational_log(
            event=f"client.{safe_level}", session_id=session_id, response_length=len(text)
        )

    def adapter_manifest(self, provider: str) -> dict[str, Any]:
        """The `ADAPTER` frame: the active guide document for a provider."""

        name = (provider or "").strip().lower() or "mock"
        try:
            record = self.adapters.get_active(name)
        except KeyError as exc:
            raise BridgeQueueError("ADAPTER_NOT_FOUND", str(exc)) from exc
        return {
            "protocol_version": "1.0",
            "type": FrameType.ADAPTER,
            "provider": record.provider,
            "version": record.version,
            "yaml": record.yaml_content,
            "selector_schema": record.parsed.get("selectors", {}),
            "completion_rules": record.parsed.get("completion", {}),
            "capabilities": record.parsed.get("capabilities", {}),
        }

    def renew_session(self, device_id: str) -> TabSession:
        """Re-prove a bound socket on every frame, then renew its heartbeat window."""

        device = self._devices.get(device_id)
        if device is None:
            raise BridgeHandshakeError(CLOSE_NOT_REGISTERED, "Device is not registered")
        if device.revoked:
            raise BridgeHandshakeError(CLOSE_REVOKED, "Device credential has been revoked")
        if device.session_token_expires_at and time.monotonic() > device.session_token_expires_at:
            raise BridgeHandshakeError(
                CLOSE_BAD_CREDENTIAL, "Session credential expired; a heartbeat is required"
            )
        self.touch_session(device_id)
        tab = self.tab_for_device(device_id)
        if tab is None:
            raise BridgeHandshakeError(CLOSE_NOT_REGISTERED, "Device has no browser tab session")
        tab.last_frame_at = time.time()
        return tab

    def note_command_result(
        self,
        session_id: str,
        *,
        command_id: str,
        command: str,
        ok: bool,
        state: str = "",
        error: dict[str, Any] | None = None,
    ) -> TabSession:
        """Fold an `AGENT_COMMAND_RESULT` frame into the tab transcript."""

        tab = self.get_tab(session_id)
        entry: dict[str, Any] = {
            "type": "agent.command_result",
            "command_id": command_id[:128],
            "command": command[:60],
            "ok": ok,
            "ts": time.time(),
        }
        if isinstance(error, dict):
            entry["error_code"] = str(error.get("code") or "SEND_FAILED")[:60]
            entry["error_message"] = str(
                redact_secrets(str(error.get("message") or "")[:MAX_REASON_CHARS])
            )[:MAX_REASON_CHARS]
        if ok and state in _PAGE_STATES:
            tab.agent_page_state = state  # type: ignore[assignment]
        tab.events.append(entry)
        self._record_operational_log(
            event=f"agent.command.{entry['command']}",
            session_id=session_id,
            state=tab.agent_page_state,
        )
        return tab

    def _input_selector(self, tab: TabSession) -> str:
        try:
            record = self.adapters.get_active(tab.provider)
        except KeyError:
            return "#prompt-textarea"
        selectors: dict[str, Any] = record.parsed.get("selectors", {})
        input_selector = selectors.get("input")
        return str(input_selector) if isinstance(input_selector, str) else "#prompt-textarea"

    def _drop_pending(self, tab: TabSession, item: PendingPrompt) -> None:
        if item in tab.pending:
            tab.pending.remove(item)
        for position, queued in enumerate(tab.pending):
            queued.queue_position = position

    def _resolve_waiter(self, tab: TabSession, request_id: str, payload: dict[str, Any]) -> bool:
        waiter = tab.waiters.pop(request_id, None)
        if waiter is None or waiter.done():
            return False
        waiter.set_result(payload)
        return True

    def resolve_client_response(
        self,
        session_id: str,
        response: dict[str, Any],
    ) -> dict[str, Any]:
        """Fold a tab `RESPONSE` frame into the queue and any waiting caller."""

        tab = self.get_tab(session_id)
        request_id = str(response.get("request_id") or "").strip()[:128]
        if not request_id:
            raise BridgeQueueError("FRAME_INVALID", "RESPONSE requires a request_id")
        status = str(response.get("status") or "completed")
        if status not in _CLIENT_STATUSES:
            status = "completed"
        item = tab.queued_prompt(request_id)
        content = response.get("content")
        content_text = content if isinstance(content, str) else ""
        buffered = "".join(tab.stream_buffers.pop(request_id, []))
        if not content_text and buffered:
            # The page streamed the answer instead of returning it: the buffered deltas
            # are the response (`RESPONSE_DELTA` is the streaming path in §6.1.1).
            content_text = buffered
        content_text = content_text[:MAX_RESPONSE_CHARS]
        raw_error = response.get("error")
        error: dict[str, str] | None = None
        if isinstance(raw_error, dict):
            code = str(raw_error.get("code") or "SEND_FAILED")
            error = {
                "code": code if code in _BRIDGE_ERROR_CODES else "SEND_FAILED",
                "message": str(
                    redact_secrets(str(raw_error.get("message") or ""))[:MAX_REASON_CHARS]
                ),
            }
        duration_raw = response.get("duration_ms")
        duration_ms = (
            duration_raw
            if isinstance(duration_raw, int)
            and not isinstance(duration_raw, bool)
            and duration_raw >= 0
            else (int((time.monotonic() - item.enqueued_at) * 1000) if item is not None else 0)
        )
        payload: dict[str, Any] = {
            "request_id": request_id,
            "idempotency_key": str(response.get("idempotency_key") or "")[:256],
            "status": status if error is None else "failed",
            "content": content_text,
            "error": error,
            "duration_ms": duration_ms,
        }
        if payload["status"] == "completed":
            tab.last_reply = content_text
        if item is not None:
            payload.setdefault("idempotency_key", item.idempotency_key)
            if not payload["idempotency_key"]:
                payload["idempotency_key"] = item.idempotency_key
            payload["queue_position"] = item.queue_position
            self._drop_pending(tab, item)
        resolved = self._resolve_waiter(tab, request_id, payload)
        if not resolved:
            self._remember_payload(str(payload["idempotency_key"]), payload)
        tab.record(
            "response.received",
            request_id=request_id,
            status=payload["status"],
            response_length=len(content_text),
        )
        self._record_operational_log(
            event="response.received",
            request_id=request_id,
            session_id=session_id,
            response_length=len(content_text),
            duration_ms=duration_ms,
            state=tab.state,
        )
        return {"resolved": resolved, "request_id": request_id, "status": payload["status"]}

    def register_waiter(self, tab: TabSession, request_id: str) -> asyncio.Future[dict[str, Any]]:
        """Future resolved by a `RESPONSE`/`EVENT` frame for ``request_id``."""

        loop = asyncio.get_running_loop()
        waiter = tab.waiters.get(request_id)
        if waiter is None or waiter.done():
            waiter = loop.create_future()
            tab.waiters[request_id] = waiter
        return waiter

    async def send_prompt(
        self,
        *,
        session_id: str,
        connection_id: str,
        prompt: str,
        idempotency_key: str,
        simulated_delay_ms: int = 5,
        response_timeout_s: float = 30.0,
    ) -> NormalizedBridgeResponse:
        """Submit a prompt through a paired browser tab with concurrency=1 and duplicate safety.

        The prompt is queued on the tab *before* the per-tab lock is taken, so a busy
        or offline tab can see it and re-pull it after a reconnect
        (docs/PROTOCOL.md §6.1.3). With a live `/ws/bridge` socket the prompt is
        delivered as a `SEND_MESSAGE` frame and answered by the tab's `RESPONSE`
        frame; without one (in-process use by the backend, unit tests, the mock
        provider) the deterministic reply is synthesized locally instead.
        """

        if len(prompt) > MAX_PROMPT_CHARS:
            raise ValueError(f"Prompt exceeds maximum {MAX_PROMPT_CHARS} characters")

        if idempotency_key in self._idempotency_cache:
            return self._idempotency_cache[idempotency_key]

        tab = self.get_tab(session_id)
        device = self._devices.get(tab.device_id)
        if device is None or device.revoked:
            raise BridgeHandshakeError(CLOSE_REVOKED, "Device is revoked")

        if tab.state == "WAITING_FOR_USER":
            raise BridgeExecutionError(
                "USER_ACTION_REQUIRED",
                "Tab is WAITING_FOR_USER; human resolution required in Live Browser panel",
            )

        queued, _reused = self.queue_prompt(
            session_id=session_id,
            prompt=prompt,
            connection_id=connection_id,
            idempotency_key=idempotency_key,
        )
        request_id = queued.request_id
        assigned_queue_pos = queued.queue_position
        #: An unacknowledged timeout keeps the prompt queued for the next reconnect.
        keep_queued = False
        started = time.perf_counter()

        tab.waiting_count += 1
        try:
            async with tab.lock:
                tab.in_flight += 1
                tab.max_observed_in_flight = max(tab.max_observed_in_flight, tab.in_flight)
                try:
                    cached = self._idempotency_cache.get(idempotency_key)
                    if cached is not None:
                        return cached
                    # The tab answered while this caller was waiting for the lock (or
                    # before this call even started): never submit it a second time.
                    settled = self._resolved_payloads.get(idempotency_key)
                    if settled is not None:
                        return self._finish_prompt(
                            tab,
                            request_id=str(settled.get("request_id") or request_id),
                            idempotency_key=idempotency_key,
                            connection_id=connection_id,
                            payload=settled,
                            queue_position=queued.queue_position,
                            prompt=prompt,
                        )

                    current_state: BridgeSessionState = tab.state
                    if (
                        current_state == "WAITING_FOR_USER"
                        or tab.failure_mode == "manual_verification"
                        or "[VERIFY_REQUIRED]" in prompt
                    ):
                        self.trigger_waiting_for_user(
                            session_id, reason="captcha_or_verification_wall"
                        )
                        raise BridgeExecutionError(
                            "USER_ACTION_REQUIRED",
                            "Manual verification detected; never bypassed automatically",
                        )

                    if tab.failure_mode == "rate_limited":
                        tab.state = "RATE_LIMITED"
                        raise BridgeExecutionError(
                            "RATE_LIMITED", "Provider tab reported rate limit"
                        )

                    if tab.failure_mode == "session_expired":
                        tab.state = "SESSION_EXPIRED"
                        raise BridgeExecutionError("SESSION_EXPIRED", "Browser session expired")

                    if tab.failure_mode == "page_reload_mid_stream":
                        tab.state = "READY"
                        duration_ms = int((time.perf_counter() - started) * 1000)
                        uncertain = NormalizedBridgeResponse(
                            request_id=request_id,
                            idempotency_key=idempotency_key,
                            connection_id=connection_id,
                            provider_instance=tab.provider,
                            status="uncertain",
                            content="",
                            duration_ms=duration_ms,
                            error={
                                "code": "UNCERTAIN_SUBMISSION",
                                "message": (
                                    "Page reloaded during generation; automatic resubmit blocked"
                                ),
                            },
                            queue_position=assigned_queue_pos,
                        )
                        self._idempotency_cache[idempotency_key] = uncertain
                        return uncertain

                    adapter = self.adapters.get_active(tab.provider)
                    selector_check = self.adapters.run_selector_test(
                        tab.provider, tab.dom_selectors
                    )
                    for req_sel in ("input", "send", "reply_container"):
                        if not selector_check.get(req_sel, False):
                            raise BridgeExecutionError(
                                "SELECTOR_NOT_FOUND",
                                (
                                    f"Required selector {req_sel!r} missing in "
                                    f"{adapter.provider} v{adapter.version}"
                                ),
                            )

                    tab.state = "BUSY"
                    tab.agent_page_state = "generating"

                    if tab.websocket is not None:
                        try:
                            payload = await self._await_tab_response(
                                tab, queued, timeout_s=response_timeout_s
                            )
                        except BridgeExecutionError:
                            keep_queued = not queued.acknowledged
                            raise
                        return self._finish_prompt(
                            tab,
                            request_id=request_id,
                            idempotency_key=idempotency_key,
                            connection_id=connection_id,
                            payload=payload,
                            queue_position=assigned_queue_pos,
                            prompt=prompt,
                        )

                    if simulated_delay_ms > 0:
                        await asyncio.sleep(simulated_delay_ms / 1000.0)

                    reply = self._synthesize_mock_reply(prompt)[:MAX_RESPONSE_CHARS]
                    return self._finish_prompt(
                        tab,
                        request_id=request_id,
                        idempotency_key=idempotency_key,
                        connection_id=connection_id,
                        payload={
                            "request_id": request_id,
                            "idempotency_key": idempotency_key,
                            "status": "completed",
                            "content": reply,
                            "error": None,
                            "duration_ms": max(1, int((time.perf_counter() - started) * 1000)),
                        },
                        queue_position=assigned_queue_pos,
                        prompt=prompt,
                    )
                finally:
                    tab.in_flight -= 1
        finally:
            tab.waiting_count -= 1
            if not keep_queued:
                self._drop_pending(tab, queued)

    def _next_eligible(self, tab: TabSession) -> PendingPrompt | None:
        """The only prompt the tab may be handed right now: the un-acknowledged head."""

        if not tab.pending:
            return None
        head = tab.pending[0]
        if head.acknowledged or head.attempts >= MAX_PENDING_DELIVERY_ATTEMPTS:
            return None
        return head

    def _mark_delivered(self, tab: TabSession, item: PendingPrompt) -> dict[str, Any]:
        """Count one delivery attempt and build the `SEND_MESSAGE` frame for the tab."""

        item.attempts += 1
        item.status = "DELIVERED"
        item.delivered_at = time.monotonic()
        frame = item.send_frame(self._input_selector(tab))
        frame["queue_length"] = len(tab.pending)
        tab.record(
            "prompt.delivered",
            request_id=item.request_id,
            attempt=item.attempts,
            queue_position=item.queue_position,
        )
        self._record_operational_log(
            event="prompt.delivered",
            request_id=item.request_id,
            session_id=tab.session_id,
            prompt_length=len(item.prompt),
            state=tab.state,
        )
        return frame

    async def _send_frame(self, tab: TabSession, frame: dict[str, Any]) -> None:
        """Write one frame to the tab socket, detaching a socket that has gone away."""

        websocket = tab.websocket
        if websocket is None:
            raise BridgeQueueError(
                "SOCKET_DETACHED",
                "Tab has no live WebSocket",
                request_id=str(frame.get("request_id") or ""),
            )
        try:
            await websocket.send_json(frame)
        except Exception as exc:  # noqa: BLE001 - any transport failure detaches the tab
            self.detach_socket(tab.session_id, websocket)
            raise BridgeExecutionError(
                "SESSION_EXPIRED", "Browser socket is no longer writable"
            ) from exc

    async def _await_tab_response(
        self, tab: TabSession, item: PendingPrompt, *, timeout_s: float
    ) -> dict[str, Any]:
        """Deliver one queued prompt and wait for the tab's `RESPONSE` frame."""

        waiter = self.register_waiter(tab, item.request_id)
        settled = self._resolved_payloads.get(item.idempotency_key)
        if settled is not None:
            # The tab answered a prompt it pulled itself; reuse that answer instead of
            # submitting the same request a second time (docs/PROTOCOL.md §9).
            tab.waiters.pop(item.request_id, None)
            return dict(settled)
        if item.status != "DELIVERED":
            frame = self._mark_delivered(tab, item)
            await self._send_frame(tab, frame)
        try:
            return await asyncio.wait_for(waiter, timeout_s)
        except TimeoutError:
            tab.waiters.pop(item.request_id, None)
            item.status = "QUEUED"
            tab.record(
                "prompt.timeout",
                request_id=item.request_id,
                attempt=item.attempts,
                timeout_ms=int(timeout_s * 1000),
            )
            self._record_operational_log(
                event="prompt.timeout",
                request_id=item.request_id,
                session_id=tab.session_id,
                state=tab.state,
            )
            raise BridgeExecutionError(
                "GENERATION_TIMEOUT",
                "Paired tab did not answer within the response window; the prompt stays "
                "queued for the next reconnect",
            ) from None

    def _finish_prompt(
        self,
        tab: TabSession,
        *,
        request_id: str,
        idempotency_key: str,
        connection_id: str,
        payload: dict[str, Any],
        queue_position: int,
        prompt: str,
    ) -> NormalizedBridgeResponse:
        """Turn a tab (or synthesized) payload into the normalized bridge response."""

        duration_ms = payload.get("duration_ms")
        if not isinstance(duration_ms, int) or isinstance(duration_ms, bool) or duration_ms < 0:
            duration_ms = 0
        content = str(payload.get("content") or "")[:MAX_RESPONSE_CHARS]
        status = payload.get("status")
        if status not in _CLIENT_STATUSES:
            status = "completed"
        error = payload.get("error")
        tab.state = "READY" if tab.state == "BUSY" else tab.state
        tab.agent_page_state = (
            "ready" if tab.agent_page_state in {"generating", "busy"} else tab.agent_page_state
        )
        if isinstance(error, dict):
            code = str(error.get("code") or "SEND_FAILED")
            safe_code: BridgeErrorCode = (
                code if code in _BRIDGE_ERROR_CODES else "SEND_FAILED"  # type: ignore[assignment]
            )
            raise BridgeExecutionError(
                safe_code, str(redact_secrets(str(error.get("message") or ""))[:MAX_REASON_CHARS])
            )
        tab.last_reply = content
        response = NormalizedBridgeResponse(
            request_id=request_id,
            idempotency_key=idempotency_key,
            connection_id=connection_id,
            provider_instance=tab.provider,
            status=status,  # type: ignore[arg-type]
            content=content,
            duration_ms=int(duration_ms),
            queue_position=queue_position,
        )
        self._idempotency_cache[idempotency_key] = response
        self._remember_payload(idempotency_key, payload)
        tab.record("completed", request_id=request_id, duration_ms=int(duration_ms))
        self._record_operational_log(
            event="prompt.completed",
            request_id=request_id,
            session_id=tab.session_id,
            prompt_length=len(prompt),
            response_length=len(content),
            duration_ms=int(duration_ms),
            state=tab.state,
        )
        return response

    def _remember_payload(self, idempotency_key: str, payload: dict[str, Any]) -> None:
        """Keep a bounded, redaction-checked map of answered requests for retries."""

        if not idempotency_key:
            return
        self._resolved_payloads[idempotency_key] = dict(payload)
        while len(self._resolved_payloads) > MAX_RESOLVED_PAYLOADS:
            self._resolved_payloads.pop(next(iter(self._resolved_payloads)))

    def _synthesize_mock_reply(self, prompt: str) -> str:
        """Deterministic mock reply supporting chat, tool triggers, and CoT stripping."""
        if "[CALL_CALCULATOR:" in prompt and "OBSERVATION:" not in prompt:
            expr = prompt.split("[CALL_CALCULATOR:", 1)[1].split("]", 1)[0].strip()
            return (
                "<think>Internal step calculation plan</think>\n"
                f'ACTION: {{"tool": "calculator", "arguments": {{"expression": "{expr}"}}}}'
            )
        if "[CALL_APPROVAL_TOOL:" in prompt and "OBSERVATION:" not in prompt:
            note = prompt.split("[CALL_APPROVAL_TOOL:", 1)[1].split("]", 1)[0].strip()
            return f'ACTION: {{"tool": "workspace_note", "arguments": {{"note": "{note}"}}}}'
        if "[INFINITE_LOOP_TOOL]" in prompt:
            return 'ACTION: {"tool": "current_time", "arguments": {}}'
        if "OBSERVATION:" in prompt:
            obs = prompt.rsplit("OBSERVATION:", 1)[1].strip()
            return f"<think>Hidden reasoning</think>Verified result from tool: {obs}"
        return f"Assistant response via browser session: {prompt.strip()[:240]}"

    async def execute_command(
        self,
        *,
        session_id: str,
        command: AgentCommandName,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run an AgentModeConnection command on a browser tab (SPEC §4.4 & §6 Phase 1.4)."""
        args = arguments or {}
        tab = self.get_tab(session_id)

        if tab.state == "WAITING_FOR_USER" and command not in READ_ONLY_OR_STOP_COMMANDS:
            raise BridgeExecutionError(
                "USER_ACTION_REQUIRED",
                f"Command {command!r} is blocked while tab is WAITING_FOR_USER",
            )

        if command == "selector_test":
            results = self.adapters.run_selector_test(tab.provider, tab.dom_selectors)
            return {
                "ok": all(results.values()),
                "selectors": results,
                "state": tab.agent_page_state,
            }
        if command == "read_last_reply":
            return {"ok": True, "reply": tab.last_reply, "state": tab.agent_page_state}
        if command == "stop":
            if tab.state != "WAITING_FOR_USER":
                tab.state = "READY"
                tab.agent_page_state = "idle"
            return {"ok": True, "state": tab.agent_page_state}
        if command == "new_session":
            tab.last_reply = ""
            tab.agent_page_state = "ready"
            return {"ok": True, "state": tab.agent_page_state}
        if command == "select_repo":
            repo = str(args.get("repo", "oldman-088/multi-agent-project"))
            tab.selected_repo = repo
            return {"ok": True, "selected_repo": repo, "state": tab.agent_page_state}
        if command == "submit":
            prompt = str(args.get("prompt", "Implement task"))
            res = await self.send_prompt(
                session_id=session_id,
                connection_id=str(args.get("connection_id", "conn_bridge")),
                prompt=prompt,
                idempotency_key=str(args.get("idempotency_key", f"idem_{secrets.token_hex(8)}")),
            )
            tab.agent_page_state = "keep_working_visible"
            return {
                "ok": res.status == "completed",
                "reply": res.content,
                "state": tab.agent_page_state,
            }
        if command == "keep_working":
            tab.agent_page_state = "pr_ready"
            return {"ok": True, "state": tab.agent_page_state}
        if command == "create_pr":
            tab.agent_page_state = "idle"
            pr_url = f"https://github.com/{tab.selected_repo or 'local/repo'}/pull/1"
            return {"ok": True, "pr_url": pr_url, "state": tab.agent_page_state}
        if command == "close_feedback":
            return {"ok": True, "state": tab.agent_page_state}
        raise ValueError(f"Unsupported command: {command}")

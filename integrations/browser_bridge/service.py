"""Local Browser Bridge service: pairing, session state machine, and per-tab queue."""

from __future__ import annotations

import asyncio
import secrets
import string
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from backend.app.core.security import hash_token
from integrations.browser_bridge.adapters import AdapterRegistry
from integrations.browser_bridge.protocol import (
    CLOSE_BAD_CREDENTIAL,
    CLOSE_NOT_REGISTERED,
    CLOSE_ORIGIN_REFUSED,
    CLOSE_REVOKED,
    CLOSE_SCRIPT_TOO_OLD,
    MAX_PROMPT_CHARS,
    MAX_RESPONSE_CHARS,
    MAX_TAB_EVENTS,
    PAIRING_TTL_SECONDS,
    READ_ONLY_OR_STOP_COMMANDS,
    AgentCommandName,
    AgentPageState,
    BridgeExecutionError,
    BridgeHandshakeError,
    BridgeSessionState,
    NormalizedBridgeResponse,
    parse_semver,
    validate_loopback_bind,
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

    def record_adapter_broken(self, request_id: str | None = None) -> None:
        """Record an adapter failure without retaining page text or selector details."""
        self._record_operational_log(
            event="adapter.broken",
            request_id=request_id[:80] if request_id else None,
        )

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
        return short_token

    def revoke_device(self, device_id: str) -> None:
        device = self._devices.get(device_id)
        if device is None:
            raise KeyError(f"Unknown device {device_id}")
        device.revoked = True
        device.session_token_hash = None
        for tab in self._tabs.values():
            if tab.device_id == device_id:
                tab.state = "DISCONNECTED"
                tab.agent_page_state = "offline"
        self._record_operational_log(event="device.revoked", state="DISCONNECTED")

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

    async def send_prompt(
        self,
        *,
        session_id: str,
        connection_id: str,
        prompt: str,
        idempotency_key: str,
        simulated_delay_ms: int = 5,
    ) -> NormalizedBridgeResponse:
        """Submit a prompt through a paired browser tab with concurrency=1 and duplicate safety."""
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

        request_id = f"req_{secrets.token_hex(8)}"
        tab.waiting_count += 1
        assigned_queue_pos = max(0, tab.waiting_count - 1)

        started = time.perf_counter()
        async with tab.lock:
            tab.waiting_count -= 1
            tab.in_flight += 1
            tab.max_observed_in_flight = max(tab.max_observed_in_flight, tab.in_flight)
            try:
                current_state: BridgeSessionState = tab.state
                if (
                    current_state == "WAITING_FOR_USER"
                    or tab.failure_mode == "manual_verification"
                    or "[VERIFY_REQUIRED]" in prompt
                ):
                    self.trigger_waiting_for_user(session_id, reason="captcha_or_verification_wall")
                    raise BridgeExecutionError(
                        "USER_ACTION_REQUIRED",
                        "Manual verification detected; never bypassed automatically",
                    )

                if tab.failure_mode == "rate_limited":
                    tab.state = "RATE_LIMITED"
                    raise BridgeExecutionError("RATE_LIMITED", "Provider tab reported rate limit")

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
                selector_check = self.adapters.run_selector_test(tab.provider, tab.dom_selectors)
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
                if simulated_delay_ms > 0:
                    await asyncio.sleep(simulated_delay_ms / 1000.0)

                reply = self._synthesize_mock_reply(prompt)
                reply = reply[:MAX_RESPONSE_CHARS]
                tab.last_reply = reply
                tab.state = "READY"
                tab.agent_page_state = "ready"
                duration_ms = max(1, int((time.perf_counter() - started) * 1000))

                response = NormalizedBridgeResponse(
                    request_id=request_id,
                    idempotency_key=idempotency_key,
                    connection_id=connection_id,
                    provider_instance=tab.provider,
                    status="completed",
                    content=reply,
                    duration_ms=duration_ms,
                    queue_position=assigned_queue_pos,
                )
                self._idempotency_cache[idempotency_key] = response
                tab.events.append(
                    {"type": "completed", "request_id": request_id, "duration_ms": duration_ms}
                )
                self._record_operational_log(
                    event="prompt.completed",
                    request_id=request_id,
                    session_id=session_id,
                    prompt_length=len(prompt),
                    response_length=len(reply),
                    duration_ms=duration_ms,
                    state=tab.state,
                )
                return response
            finally:
                tab.in_flight -= 1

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

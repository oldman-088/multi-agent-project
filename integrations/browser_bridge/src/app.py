"""Standalone loopback-only WebSocket runner for the Local Browser Bridge.

Run with ``python -m integrations.browser_bridge.src.app``. The runner is the only
place where the bridge protocol is spoken; every security-relevant decision (which
Origin may connect, which credential a frame needs, what may be logged) lives in
:class:`~integrations.browser_bridge.service.LocalBrowserBridge` so the REST surface
and the socket cannot drift apart.

Responsibilities (docs/PROTOCOL.md §1, §6.1, §6.1.3):

* reject a handshake whose ``Origin`` header is missing or unlisted *before* accepting;
* bind one socket to exactly one tab session, authenticated by the pairing code or by
  ``device_id`` + ``device_token``, and re-check revocation/session expiry on every frame;
* answer ``GET_ADAPTER`` with the active guide document, so the userscript stops
  relying on the guide baked into its bundle;
* own the per-tab wait queue: ``ENQUEUE`` adds a prompt, ``SEND_MESSAGE`` delivers it,
  ``ACK`` stops it from ever being replayed, ``RESPONSE``/``EVENT`` settle it;
* re-pull: prompts a tab never acknowledged are re-sent when the tab reconnects, up to
  ``MAX_PENDING_DELIVERY_ATTEMPTS`` times, and never while the request is in flight;
* never log or echo prompt, reply, or page text — identifiers, lengths, and states only.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from integrations.browser_bridge.protocol import (
    CLOSE_BAD_CREDENTIAL,
    CLOSE_INVALID_FRAME,
    CLOSE_ORIGIN_REFUSED,
    CLOSE_PROTOCOL_UNSUPPORTED,
    MAX_QUEUED_PROMPTS_PER_TAB,
    MAX_REASON_CHARS,
    PROTOCOL_VERSION,
    UNAUTHENTICATED_FRAMES,
    BridgeHandshakeError,
    BridgeQueueError,
    FrameType,
)
from integrations.browser_bridge.service import LocalBrowserBridge, TabSession

#: Origins the standalone runner accepts out of the box (docs/PROTOCOL.md §1).
DEFAULT_ALLOWED_ORIGINS = "http://mock.local"
#: The tenant a socket pairing belongs to when the runner is used standalone. The
#: organization is never taken from the frame, so a local socket cannot claim a
#: somebody-else tenant.
DEFAULT_PAIRING_ORGANIZATION = "org_local"
#: How many log lines ``GET /diagnostics/logs`` hands back.
MAX_DIAGNOSTIC_LOG_ROWS = 200


def _env_port(default: int = 8765) -> int:
    raw = os.environ.get("NEXUS_BRIDGE_PORT", str(default)).strip()
    try:
        port = int(raw)
    except ValueError as exc:
        raise ValueError(f"NEXUS_BRIDGE_PORT must be an integer, got {raw!r}") from exc
    if not 1 <= port <= 65_535:
        raise ValueError(f"NEXUS_BRIDGE_PORT must be a valid TCP port, got {port}")
    return port


def _env_origins(default: str = DEFAULT_ALLOWED_ORIGINS) -> tuple[str, ...]:
    return tuple(
        origin.strip()
        for origin in os.environ.get("NEXUS_BRIDGE_ALLOWED_ORIGINS", default).split(",")
        if origin.strip()
    )


def _text(value: Any, limit: int) -> str:
    """Coerce an untrusted frame field to a bounded string."""

    return value[:limit] if isinstance(value, str) else ""


def _count(value: Any) -> int:
    """A non-negative integer, or ``0`` — used for the page-state selector tally."""

    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


class _BridgeConnection:
    """One accepted `/ws/bridge` socket, bound to at most one tab session."""

    def __init__(
        self,
        socket: WebSocket,
        service: LocalBrowserBridge,
        origin: str,
        pairing_organization: str,
    ) -> None:
        self.socket = socket
        self.service = service
        self.origin = origin
        self.pairing_organization = pairing_organization
        self.tab: TabSession | None = None

    # -- framing ---------------------------------------------------------- #

    async def receive_frame(self) -> Any:
        try:
            return await self.socket.receive_json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise BridgeHandshakeError(CLOSE_INVALID_FRAME, "Malformed JSON frame") from exc

    async def send(self, frame: dict[str, Any]) -> None:
        await self.socket.send_json(frame)

    async def reply_error(self, code: str, request_id: str | None = None) -> None:
        await self.send(
            {
                "protocol_version": PROTOCOL_VERSION,
                "type": FrameType.ERROR,
                "code": code[:MAX_REASON_CHARS],
                "request_id": request_id,
            }
        )

    async def heartbeat_ack(self, tab: TabSession, session_token: str) -> None:
        await self.send(
            {
                "protocol_version": PROTOCOL_VERSION,
                "type": FrameType.HEARTBEAT_ACK,
                "session_token": session_token,
                "session_id": tab.session_id,
                "state": tab.state,
                "page_state": tab.agent_page_state,
                "queue_length": tab.queue_length,
                "server_time": asyncio.get_running_loop().time(),
            }
        )

    # -- session lifecycle ------------------------------------------------- #

    async def replay(self, tab: TabSession) -> None:
        """Re-pull: hand a reconnecting tab everything it never acknowledged."""

        for frame in self.service.replay_pending(tab.session_id):
            await self.send(frame)

    async def deliver(self, tab: TabSession) -> None:
        """Push the head of the queue now, when the tab is free to take it."""

        if tab.state in {"WAITING_FOR_USER", "DISCONNECTED"}:
            return
        frame = self.service.pull_next_prompt(tab.session_id)
        if frame is not None:
            await self.send(frame)

    async def authenticate(self, frame: dict[str, Any]) -> TabSession:
        """Prove the socket's credential and bind it to exactly one tab."""

        if frame.get("protocol_version") not in (None, PROTOCOL_VERSION):
            raise BridgeHandshakeError(CLOSE_PROTOCOL_UNSUPPORTED, "Unsupported protocol version")
        if _text(frame.get("origin"), 2_000) not in ("", self.origin):
            raise BridgeHandshakeError(
                CLOSE_ORIGIN_REFUSED, "Frame Origin does not match handshake Origin"
            )
        device_id = _text(frame.get("device_id"), 200)
        token = _text(frame.get("device_token"), 400)
        version = _text(frame.get("userscript_version"), 40)
        if not all((device_id, token, version)):
            raise BridgeHandshakeError(CLOSE_BAD_CREDENTIAL, "Missing device credentials")
        session_token = self.service.authenticate_handshake(
            device_id=device_id,
            raw_credential=token,
            origin=self.origin,
            userscript_version=version,
        )
        tab = self.service.tab_for_device(device_id)
        if tab is None:
            raise BridgeHandshakeError(CLOSE_BAD_CREDENTIAL, "Device has no tab session")
        self.service.attach_socket(tab.session_id, self.socket)
        await self.heartbeat_ack(tab, session_token)
        await self.replay(tab)
        return self.service.get_tab(tab.session_id)

    async def pair(self, frame: dict[str, Any]) -> TabSession:
        """Complete a pairing over the socket, then bind it like a handshake."""

        if frame.get("terms_acknowledged") is not True:
            await self.reply_error("TERMS_NOT_ACKNOWLEDGED")
            raise BridgeHandshakeError(
                CLOSE_BAD_CREDENTIAL, "Pairing requires terms_acknowledged=true"
            )
        code = _text(frame.get("code"), 32)
        if not code:
            await self.reply_error("PAIRING_CODE_REQUIRED")
            raise BridgeHandshakeError(CLOSE_BAD_CREDENTIAL, "Missing pairing code")
        result = self.service.pair_over_socket(
            code=code,
            origin=self.origin,
            userscript_version=_text(frame.get("userscript_version"), 40) or "1.0.0",
        )
        await self.send(result)
        tab = self.service.get_tab(str(result["session_id"]))
        self.service.attach_socket(tab.session_id, self.socket)
        await self.replay(tab)
        return tab

    # -- frame handling ----------------------------------------------------- #

    async def start_pairing(self) -> None:
        """Mint a single-use pairing code for this socket (standalone installs)."""

        challenge = self.service.start_pairing(self.pairing_organization)
        await self.send(
            {
                "protocol_version": PROTOCOL_VERSION,
                "type": FrameType.PAIRING_CHALLENGE,
                "ok": True,
                "code": challenge.code,
                "expires_in_seconds": max(1, int(challenge.expires_at - time.time())),
            }
        )

    async def enqueue(self, frame: dict[str, Any], tab: TabSession) -> None:
        """Queue a prompt for this tab — the local stand-in for `send_prompt`."""

        prompt = frame.get("prompt")
        if not isinstance(prompt, str) or not prompt:
            await self.reply_error("ENQUEUE_REQUIRES_PROMPT")
            return
        key = _text(frame.get("idempotency_key"), 256) or f"ws_{secrets.token_hex(8)}"
        try:
            self.service.queue_prompt(
                session_id=tab.session_id,
                prompt=prompt,
                connection_id=_text(frame.get("connection_id"), 128) or "conn_bridge",
                idempotency_key=key,
            )
        except BridgeQueueError as exc:
            await self.reply_error(exc.code, exc.request_id)
            return
        await self.send(self.service.pending_manifest(tab.session_id))
        await self.deliver(tab)

    async def dispatch(self, ftype: str, frame: dict[str, Any]) -> None:
        if self.tab is None:
            if ftype == FrameType.HEARTBEAT:
                self.tab = await self.authenticate(frame)
            elif ftype == FrameType.PAIR:
                self.tab = await self.pair(frame)
            elif ftype == FrameType.PAIR_START:
                await self.start_pairing()
            return

        # Every frame re-proves the session: a revoked device or an expired session
        # credential stops working immediately, not on the next reconnect.
        tab = self.service.renew_session(self.tab.device_id)
        self.tab = tab
        request_id = _text(frame.get("request_id"), 128) or None

        if ftype == FrameType.HEARTBEAT:
            token = _text(frame.get("device_token"), 400)
            if token:
                self.service.validate_session(device_id=tab.device_id, credential=token)
                tab = self.service.tab_for_device(tab.device_id) or tab
                self.tab = tab
            await self.heartbeat_ack(tab, "")
            return
        if ftype == FrameType.PAGE_STATE:
            self.service.note_page_state(
                tab.session_id,
                state=_text(frame.get("state"), 40),
                generating=frame.get("generating") is True,
                stop_selectors_present=_count(frame.get("stop_selectors_present")),
                title=_text(frame.get("title"), 200),
                url=_text(frame.get("url"), 2_000),
            )
            await self.deliver(tab)
            return
        if ftype == FrameType.VERIFICATION_REQUIRED:
            self.service.trigger_waiting_for_user(
                tab.session_id,
                _text(frame.get("reason"), MAX_REASON_CHARS) or "user_action_required",
            )
            return
        if ftype == FrameType.ADAPTER_BROKEN:
            self.service.record_adapter_broken(
                request_id=request_id,
                reason=_text(frame.get("reason"), MAX_REASON_CHARS),
                session_id=tab.session_id,
            )
            return
        if ftype == FrameType.GET_ADAPTER:
            provider = _text(frame.get("provider"), 60) or tab.provider
            await self.send(self.service.adapter_manifest(provider))
            return
        if ftype == FrameType.RESPONSE_DELTA:
            delta = frame.get("delta")
            if request_id is None or not isinstance(delta, str):
                await self.reply_error("RESPONSE_DELTA_REQUIRES_TEXT", request_id)
                return
            self.service.note_response_delta(tab.session_id, request_id, delta)
            return
        if ftype == FrameType.RESPONSE:
            payload = frame.get("response")
            if not isinstance(payload, dict):
                await self.reply_error("RESPONSE_REQUIRES_OBJECT", request_id)
                return
            self.service.resolve_client_response(tab.session_id, payload)
            await self.deliver(tab)
            return
        if ftype == FrameType.EVENT:
            self.service.note_client_event(
                tab.session_id,
                request_id,
                _text(frame.get("code"), 60) or "SEND_FAILED",
                _text(frame.get("detail"), MAX_REASON_CHARS),
            )
            await self.deliver(tab)
            return
        if ftype == FrameType.AGENT_COMMAND_RESULT:
            self.service.note_command_result(
                tab.session_id,
                command_id=_text(frame.get("command_id"), 128),
                command=_text(frame.get("command"), 60),
                ok=frame.get("ok") is True,
                state=_text(frame.get("state"), 40),
                error=frame.get("error") if isinstance(frame.get("error"), dict) else None,
            )
            return
        if ftype == FrameType.ACK:
            acknowledged = request_id is not None and self.service.acknowledge_prompt(
                tab.session_id, request_id
            )
            if not acknowledged:
                await self.reply_error("UNKNOWN_REQUEST_ID", request_id)
                return
            self.service.note_page_state(tab.session_id, state="generating", generating=True)
            return
        if ftype == FrameType.PULL:
            pulled = self.service.pull_next_prompt(tab.session_id)
            await self.send(
                pulled if pulled is not None else self.service.pending_manifest(tab.session_id)
            )
            return
        if ftype == FrameType.ENQUEUE:
            await self.enqueue(frame, tab)
            return
        if ftype == FrameType.LOG:
            self.service.note_client_log(
                tab.session_id,
                _text(frame.get("level"), 10) or "info",
                _text(frame.get("message"), 1_000),
            )
            return
        await self.reply_error("UNSUPPORTED_FRAME", request_id)

    async def serve(self) -> None:
        """Read frames until the tab disconnects or breaks the protocol."""

        try:
            while True:
                frame = await self.receive_frame()
                if not isinstance(frame, dict):
                    raise BridgeHandshakeError(CLOSE_INVALID_FRAME, "Frame must be an object")
                declared = frame.get("protocol_version")
                if declared is not None and declared != PROTOCOL_VERSION:
                    raise BridgeHandshakeError(
                        CLOSE_PROTOCOL_UNSUPPORTED, "Unsupported protocol version"
                    )
                declared_origin = frame.get("origin")
                if (
                    isinstance(declared_origin, str)
                    and declared_origin
                    and declared_origin != self.origin
                ):
                    # A frame may never claim an Origin other than the one the socket was
                    # accepted for, before or after authentication (§1, §6.1).
                    raise BridgeHandshakeError(
                        CLOSE_ORIGIN_REFUSED, "Frame Origin does not match handshake Origin"
                    )
                ftype = str(frame.get("type") or "").upper()
                if self.tab is None and ftype not in UNAUTHENTICATED_FRAMES:
                    raise BridgeHandshakeError(
                        CLOSE_BAD_CREDENTIAL, "Authenticate before sending other frames"
                    )
                try:
                    await self.dispatch(ftype, frame)
                except BridgeQueueError as exc:
                    if exc.close_code is not None:
                        raise BridgeHandshakeError(exc.close_code, exc.message) from exc
                    await self.reply_error(exc.code, exc.request_id)
        except BridgeHandshakeError as exc:
            await self.socket.close(code=exc.close_code, reason=str(exc)[:120])
        except WebSocketDisconnect:
            return
        finally:
            if self.tab is not None:
                self.service.detach_socket(self.tab.session_id, self.socket)


def create_app(
    bridge: LocalBrowserBridge | None = None,
    *,
    pairing_organization: str = DEFAULT_PAIRING_ORGANIZATION,
) -> FastAPI:
    """Build an app around a bridge instance (injectable for tests and embedding)."""
    service = bridge or LocalBrowserBridge(
        bind_host="127.0.0.1",
        bind_port=_env_port(),
        allowed_origins=_env_origins(),
        min_userscript_version=os.environ.get("NEXUS_MIN_USERSCRIPT_VERSION", "1.0.0"),
    )
    app = FastAPI(title="NEXUS Local Browser Bridge", docs_url=None, redoc_url=None)
    app.state.bridge = service
    app.state.pairing_organization = pairing_organization

    @app.get("/health")
    async def health() -> JSONResponse:
        """Loopback liveness probe: counts and states only, never session content."""

        tabs = service.list_tabs()
        return JSONResponse(
            {
                "status": "ok",
                "protocol_version": PROTOCOL_VERSION,
                "bind": f"{service.bind_host}:{service.bind_port}",
                "tabs": len(tabs),
                "connected": sum(1 for tab in tabs if tab.websocket is not None),
                "queue_depth": sum(tab.queue_length for tab in tabs),
                "queue_capacity": MAX_QUEUED_PROMPTS_PER_TAB,
                "allowed_origins": len(service.allowed_origins),
                "min_userscript_version": service.min_userscript_version,
            }
        )

    @app.get("/diagnostics/logs")
    async def diagnostics_logs() -> JSONResponse:
        """Operational log tail for the Runbook (ids, lengths, durations, states)."""

        return JSONResponse({"logs": service.operational_logs()[-MAX_DIAGNOSTIC_LOG_ROWS:]})

    @app.websocket("/ws/bridge")
    async def websocket_bridge(socket: WebSocket) -> None:
        origin = socket.headers.get("origin")
        try:
            # The Origin is verified *before* the socket is accepted: an unlisted page
            # never learns whether the credential would have worked (docs/PROTOCOL.md §1).
            if not origin:
                raise BridgeHandshakeError(CLOSE_ORIGIN_REFUSED, "Origin header is required")
            service.validate_origin(origin)
        except BridgeHandshakeError as exc:
            await socket.close(code=exc.close_code, reason=str(exc)[:120])
            return
        await socket.accept()
        connection = _BridgeConnection(
            socket, service, str(origin), str(app.state.pairing_organization)
        )
        await connection.serve()

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "integrations.browser_bridge.src.app:app",
        host="127.0.0.1",
        port=_env_port(),
        reload=False,
        ws_max_size=2_000_000,
    )

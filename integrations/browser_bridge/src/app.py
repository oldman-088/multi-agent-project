"""Standalone loopback-only ASGI entry point for the browser bridge.

Run with ``python -m integrations.browser_bridge.src.app``. The bridge rejects
WebSocket handshakes without an explicitly allowed Origin before accepting them.
"""

from __future__ import annotations

import json
import os
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from integrations.browser_bridge.protocol import (
    CLOSE_BAD_CREDENTIAL,
    CLOSE_INVALID_FRAME,
    CLOSE_ORIGIN_REFUSED,
    CLOSE_PROTOCOL_UNSUPPORTED,
    BridgeHandshakeError,
)
from integrations.browser_bridge.service import LocalBrowserBridge


def create_app(bridge: LocalBrowserBridge | None = None) -> FastAPI:
    """Build an app around a bridge instance (injectable for tests and embedding)."""
    service = bridge or LocalBrowserBridge(
        bind_host="127.0.0.1",
        bind_port=int(os.environ.get("NEXUS_BRIDGE_PORT", "8765")),
        allowed_origins=tuple(
            origin.strip()
            for origin in os.environ.get("NEXUS_BRIDGE_ALLOWED_ORIGINS", "http://mock.local").split(
                ","
            )
            if origin.strip()
        ),
        min_userscript_version=os.environ.get("NEXUS_MIN_USERSCRIPT_VERSION", "1.0.0"),
    )
    app = FastAPI(title="NEXUS Local Browser Bridge", docs_url=None, redoc_url=None)
    app.state.bridge = service

    @app.websocket("/ws/bridge")
    async def websocket_bridge(socket: WebSocket) -> None:
        origin = socket.headers.get("origin")
        try:
            if not origin:
                raise BridgeHandshakeError(CLOSE_ORIGIN_REFUSED, "Origin header is required")
            service.validate_origin(origin)
        except BridgeHandshakeError as exc:
            await socket.close(code=exc.close_code, reason=str(exc)[:120])
            return

        await socket.accept()

        async def receive_frame() -> Any:
            try:
                return await socket.receive_json()
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise BridgeHandshakeError(CLOSE_INVALID_FRAME, "Malformed JSON frame") from exc

        try:
            first = await receive_frame()
            if not isinstance(first, dict) or first.get("type") != "HEARTBEAT":
                raise BridgeHandshakeError(CLOSE_BAD_CREDENTIAL, "First frame must be HEARTBEAT")
            if first.get("origin") != origin:
                raise BridgeHandshakeError(
                    CLOSE_ORIGIN_REFUSED, "Frame Origin does not match handshake Origin"
                )
            device_id = first.get("device_id")
            token = first.get("device_token")
            version = first.get("userscript_version", "")
            if first.get("protocol_version") != "1.0":
                raise BridgeHandshakeError(
                    CLOSE_PROTOCOL_UNSUPPORTED, "Unsupported protocol version"
                )
            if not all(isinstance(value, str) and value for value in (device_id, token, version)):
                raise BridgeHandshakeError(CLOSE_BAD_CREDENTIAL, "Missing device credentials")
            device_id = str(device_id)
            token = str(token)
            version = str(version)
            session_token = service.authenticate_handshake(
                device_id=device_id,
                raw_credential=token,
                origin=origin,
                userscript_version=version,
            )
            await socket.send_json(
                {
                    "protocol_version": "1.0",
                    "type": "HEARTBEAT_ACK",
                    "session_token": session_token,
                }
            )
            while True:
                frame: Any = await receive_frame()
                if not isinstance(frame, dict) or frame.get("protocol_version") != "1.0":
                    await socket.close(
                        code=CLOSE_PROTOCOL_UNSUPPORTED, reason="Invalid protocol frame"
                    )
                    return
                if frame.get("type") == "HEARTBEAT":
                    await socket.send_json({"protocol_version": "1.0", "type": "HEARTBEAT_ACK"})
                elif frame.get("type") == "VERIFICATION_REQUIRED":
                    for tab in service.list_tabs():
                        if tab.device_id == device_id:
                            reason = str(frame.get("reason", "user_action_required"))[:160]
                            service.trigger_waiting_for_user(tab.session_id, reason)
                elif frame.get("type") == "ADAPTER_BROKEN":
                    # Persist only a bounded request ID; never retain page or selector text.
                    request_id = frame.get("request_id")
                    service.record_adapter_broken(
                        request_id=request_id if isinstance(request_id, str) else None
                    )
                else:
                    await socket.send_json(
                        {
                            "protocol_version": "1.0",
                            "type": "ERROR",
                            "code": "UNSUPPORTED_FRAME",
                        }
                    )
        except BridgeHandshakeError as exc:
            await socket.close(code=exc.close_code, reason=str(exc)[:120])
        except WebSocketDisconnect:
            return

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("NEXUS_BRIDGE_PORT", "8765"))
    uvicorn.run(
        "integrations.browser_bridge.src.app:app",
        host="127.0.0.1",
        port=port,
        reload=False,
    )

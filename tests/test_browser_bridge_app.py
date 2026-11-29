from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, TypeVar

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from integrations.browser_bridge.protocol import (
    CLOSE_INVALID_FRAME,
    CLOSE_ORIGIN_REFUSED,
    CLOSE_PROTOCOL_UNSUPPORTED,
)
from integrations.browser_bridge.service import LocalBrowserBridge
from integrations.browser_bridge.src.app import create_app

ORIGIN = "https://chatgpt.com"

T = TypeVar("T")

# The TestClient portal executes the server coroutine on another thread, so a frame
# sent by the test may not have been processed yet when the test looks at the bridge.
# Polling the server-side state removes that race from every test that asserts on a
# frame's effect (it used to fail roughly once in forty runs on a fresh process).
STATE_TIMEOUT_SECONDS = 2.0


def wait_for_state(probe: Callable[[], T], predicate: Callable[[T], bool]) -> T:
    """Poll ``probe`` until ``predicate`` holds, or fail with the last value."""
    deadline = time.monotonic() + STATE_TIMEOUT_SECONDS
    last: T = probe()
    while not predicate(last) and time.monotonic() < deadline:
        time.sleep(0.01)
        last = probe()
    return last


def paired_bridge() -> tuple[LocalBrowserBridge, str, str]:
    bridge = LocalBrowserBridge(allowed_origins=(ORIGIN,))
    challenge = bridge.start_pairing("org-test")
    _, _, credential = bridge.complete_pairing(
        code=challenge.code,
        organization_id="org-test",
        origin=ORIGIN,
        provider="chatgpt",
    )
    device = next(iter(bridge._devices.values()))
    return bridge, device.device_id, credential


def authenticate(socket: Any, device_id: str, credential: str, origin: str = ORIGIN) -> None:
    socket.send_json(
        {
            "protocol_version": "1.0",
            "type": "HEARTBEAT",
            "device_id": device_id,
            "device_token": credential,
            "userscript_version": "1.0.0",
            "origin": origin,
            "state": "READY",
        }
    )
    assert socket.receive_json()["type"] == "HEARTBEAT_ACK"


def test_websocket_requires_an_allowed_origin_before_accept() -> None:
    bridge = LocalBrowserBridge(allowed_origins=(ORIGIN,))
    client = TestClient(create_app(bridge))
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws/bridge", headers={"Origin": "https://evil.example"}):
            pass
    assert exc.value.code == CLOSE_ORIGIN_REFUSED


def test_websocket_authenticates_heartbeat_and_checks_origin_again() -> None:
    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))
    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "HEARTBEAT",
                "device_id": device_id,
                "device_token": credential,
                "userscript_version": "1.0.0",
                "origin": ORIGIN,
                "state": "READY",
            }
        )
        ack = socket.receive_json()
        assert ack["type"] == "HEARTBEAT_ACK"
        assert ack["session_token"]
        socket.send_json({"protocol_version": "1.0", "type": "HEARTBEAT"})
        assert socket.receive_json()["type"] == "HEARTBEAT_ACK"


def test_websocket_rejects_a_frame_with_mismatched_origin() -> None:
    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))
    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "HEARTBEAT",
                "device_id": device_id,
                "device_token": credential,
                "userscript_version": "1.0.0",
                "origin": "https://evil.example",
            }
        )
        with pytest.raises(WebSocketDisconnect) as exc:
            socket.receive_json()
    assert exc.value.code == CLOSE_ORIGIN_REFUSED


def test_invalid_json_closes_with_documented_code_on_initial_frame() -> None:
    client = TestClient(create_app(LocalBrowserBridge(allowed_origins=(ORIGIN,))))
    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        socket.send_text("not valid json")
        with pytest.raises(WebSocketDisconnect) as exc:
            socket.receive_json()
    assert exc.value.code == CLOSE_INVALID_FRAME


def test_verification_required_moves_device_tab_to_waiting_for_user() -> None:
    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))
    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        authenticate(socket, device_id, credential)
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "VERIFICATION_REQUIRED",
                "reason": "human action required",
            }
        )
        tab = wait_for_state(
            lambda: next(tab for tab in bridge.list_tabs() if tab.device_id == device_id),
            lambda tab: tab.state == "WAITING_FOR_USER",
        )
        assert tab.state == "WAITING_FOR_USER"
        assert tab.agent_page_state == "needs_human"


def test_adapter_broken_records_only_request_id_not_untrusted_text() -> None:
    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))
    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        authenticate(socket, device_id, credential)
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "ADAPTER_BROKEN",
                "request_id": "req-safe",
                "reason": "secret-page-text-must-not-be-stored",
            }
        )
    logs = wait_for_state(
        bridge.operational_logs,
        lambda entries: bool(entries) and entries[-1]["event"] == "adapter.broken",
    )
    assert logs[-1]["event"] == "adapter.broken"
    assert logs[-1]["request_id"] == "req-safe"
    assert "secret-page-text-must-not-be-stored" not in repr(logs)


def test_unsupported_protocol_version_closes_with_documented_code() -> None:
    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))
    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        socket.send_json(
            {
                "protocol_version": "9.9",
                "type": "HEARTBEAT",
                "device_id": device_id,
                "device_token": credential,
                "userscript_version": "1.0.0",
                "origin": ORIGIN,
            }
        )
        with pytest.raises(WebSocketDisconnect) as exc:
            socket.receive_json()
    assert exc.value.code == CLOSE_PROTOCOL_UNSUPPORTED

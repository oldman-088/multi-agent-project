from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from integrations.browser_bridge.protocol import CLOSE_ORIGIN_REFUSED
from integrations.browser_bridge.service import LocalBrowserBridge
from integrations.browser_bridge.src.app import create_app

ORIGIN = "https://chatgpt.com"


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


def test_websocket_requires_an_allowed_origin_before_accept() -> None:
    bridge = LocalBrowserBridge(allowed_origins=(ORIGIN,))
    client = TestClient(create_app(bridge))
    with pytest.raises(Exception) as exc:
        with client.websocket_connect("/ws/bridge", headers={"Origin": "https://evil.example"}):
            pass
    assert getattr(exc.value, "code", None) == CLOSE_ORIGIN_REFUSED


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
        with pytest.raises(Exception):
            socket.receive_json()

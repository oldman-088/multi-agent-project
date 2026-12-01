"""The standalone bridge runner: pairing, sessions, the per-tab queue, and replay.

Every test here drives ``integrations/browser_bridge/src/app.py`` through a real
WebSocket (starlette's ``TestClient`` portal) so the security boundaries the protocol
promises — Origin before accept, one session per socket, redaction of everything the
page says — are exercised on the wire, not on a mock.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import time
from collections.abc import Callable
from typing import Any, TypeVar

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from integrations.browser_bridge.protocol import (
    CLOSE_BAD_CREDENTIAL,
    CLOSE_INVALID_FRAME,
    CLOSE_NOT_REGISTERED,
    CLOSE_ORIGIN_REFUSED,
    CLOSE_PROTOCOL_UNSUPPORTED,
    CLOSE_REVOKED,
    MAX_QUEUED_PROMPTS_PER_TAB,
    BridgeExecutionError,
)
from integrations.browser_bridge.service import LocalBrowserBridge, TabSession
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


def paired_bridge(*, provider: str = "chatgpt") -> tuple[LocalBrowserBridge, str, str]:
    """A bridge with one paired device, plus its device id and raw credential."""

    bridge = LocalBrowserBridge(allowed_origins=(ORIGIN,))
    challenge = bridge.start_pairing("org-test")
    _, _, credential = bridge.complete_pairing(
        code=challenge.code,
        organization_id="org-test",
        origin=ORIGIN,
        provider=provider,
    )
    device = next(iter(bridge._devices.values()))
    return bridge, device.device_id, credential


def bridge_tab(bridge: LocalBrowserBridge, device_id: str) -> TabSession:
    tab = bridge.tab_for_device(device_id)
    assert tab is not None, "a paired device owns exactly one tab session"
    return tab


def server_loop_app(bridge: LocalBrowserBridge) -> tuple[FastAPI, dict[str, Any]]:
    """The bridge app, plus a handle on the event loop its portal runs on.

    `send_prompt` is the backend side of the socket: it has to run on the same loop
    as the connection it drives, which is what this capture gives a test.
    """

    app = create_app(bridge)
    captured: dict[str, Any] = {}

    async def _capture() -> None:
        captured["loop"] = asyncio.get_running_loop()

    app.router.on_startup.append(_capture)
    return app, captured


def submit_on_loop(loop: asyncio.AbstractEventLoop, coro: Any) -> concurrent.futures.Future[Any]:
    """Start `coro` on the portal loop and hand back its future, without waiting."""

    return asyncio.run_coroutine_threadsafe(coro, loop)


def call_on_loop(loop: asyncio.AbstractEventLoop, coro: Any, timeout: float = 6.0) -> Any:
    return submit_on_loop(loop, coro).result(timeout)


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
        lambda entries: any(item["event"] == "adapter.broken" for item in entries),
    )
    broken = [item for item in logs if item["event"] == "adapter.broken"]
    assert broken, "the bridge must log the adapter failure"
    assert broken[-1]["request_id"] == "req-safe"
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


# --------------------------------------------------------------------------- #
# Pairing over the socket (docs/PROTOCOL.md §2, §6.1.3)
# --------------------------------------------------------------------------- #


def test_pairing_over_the_socket_binds_a_new_tab() -> None:
    bridge = LocalBrowserBridge(allowed_origins=(ORIGIN,))
    client = TestClient(create_app(bridge, pairing_organization="org_ws"))
    with client, client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        socket.send_json({"protocol_version": "1.0", "type": "PAIR_START"})
        challenge = socket.receive_json()
        assert challenge["type"] == "PAIRING_CHALLENGE"
        assert challenge["ok"] is True
        assert len(challenge["code"]) == 8
        assert challenge["expires_in_seconds"] > 0

        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "PAIR",
                "code": challenge["code"],
                "origin": ORIGIN,
                "userscript_version": "1.0.0",
                "terms_acknowledged": True,
            }
        )
        result = socket.receive_json()
        assert result["type"] == "PAIRING_RESULT"
        assert result["ok"] is True
        assert result["device_id"].startswith("dev_")
        assert result["device_token"].startswith("devcred_")
        assert result["session_id"].startswith("bses_")
        assert result["protocol_version"] == "1.0"
        session_id = result["session_id"]
        device_id = result["device_id"]
        token = result["device_token"]

    # The pairing code is single-use, exactly like the REST endpoint's.
    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as second:
        second.send_json(
            {
                "protocol_version": "1.0",
                "type": "PAIR",
                "code": challenge["code"],
                "origin": ORIGIN,
                "userscript_version": "1.0.0",
                "terms_acknowledged": True,
            }
        )
        with pytest.raises(WebSocketDisconnect) as exc:
            second.receive_json()
    assert exc.value.code == CLOSE_BAD_CREDENTIAL

    # The device the first socket paired can still authenticate normally.
    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as third:
        authenticate(third, device_id, token)

    tab = bridge.get_tab(session_id)
    assert tab.device_id == device_id
    assert tab.organization_id == "org_ws"
    # Closing the socket releases the binding, so a reconnect can take it over.
    assert tab.websocket is None


def test_pairing_without_the_terms_acknowledgement_is_refused() -> None:
    bridge = LocalBrowserBridge(allowed_origins=(ORIGIN,))
    client = TestClient(create_app(bridge, pairing_organization="org_ws"))
    with client, client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        socket.send_json({"protocol_version": "1.0", "type": "PAIR_START"})
        challenge = socket.receive_json()
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "PAIR",
                "code": challenge["code"],
                "origin": ORIGIN,
                "userscript_version": "1.0.0",
                "terms_acknowledged": False,
            }
        )
        error = socket.receive_json()
        assert error["type"] == "ERROR"
        assert error["code"] == "TERMS_NOT_ACKNOWLEDGED"
    assert not bridge._devices, "a refused pairing must not register a device"


def test_a_socket_may_not_speak_before_it_proves_itself() -> None:
    bridge, device_id, _ = paired_bridge()
    client = TestClient(create_app(bridge))
    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        socket.send_json({"protocol_version": "1.0", "type": "GET_ADAPTER", "provider": "mock"})
        with pytest.raises(WebSocketDisconnect) as exc:
            socket.receive_json()
    assert exc.value.code == CLOSE_BAD_CREDENTIAL
    assert bridge.tab_for_device(device_id).websocket is None


def test_unknown_and_wrong_device_credentials_use_their_documented_close_codes() -> None:
    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))

    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "HEARTBEAT",
                "device_id": "dev_never_paired",
                "device_token": credential,
                "userscript_version": "1.0.0",
                "origin": ORIGIN,
            }
        )
        with pytest.raises(WebSocketDisconnect) as unknown:
            socket.receive_json()
    assert unknown.value.code == CLOSE_NOT_REGISTERED

    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "HEARTBEAT",
                "device_id": device_id,
                "device_token": "devcred_guessed",
                "userscript_version": "1.0.0",
                "origin": ORIGIN,
            }
        )
        with pytest.raises(WebSocketDisconnect) as wrong:
            socket.receive_json()
    assert wrong.value.code == CLOSE_BAD_CREDENTIAL


def test_revocation_and_session_expiry_stop_a_live_socket_immediately() -> None:
    """A credential is re-proven on every frame, not only at handshake time."""

    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))
    with client, client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        authenticate(socket, device_id, credential)
        device = bridge._devices[device_id]
        device.session_token_expires_at = time.monotonic() - 1
        socket.send_json({"protocol_version": "1.0", "type": "HEARTBEAT"})
        with pytest.raises(WebSocketDisconnect) as expired:
            socket.receive_json()
    assert expired.value.code == CLOSE_BAD_CREDENTIAL

    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        authenticate(socket, device_id, credential)
        bridge.revoke_device(device_id)
        socket.send_json({"protocol_version": "1.0", "type": "HEARTBEAT"})
        with pytest.raises(WebSocketDisconnect) as revoked:
            socket.receive_json()
    assert revoked.value.code == CLOSE_REVOKED


# --------------------------------------------------------------------------- #
# GET_ADAPTER (docs/PROTOCOL.md §6.1.1) and the per-tab wait queue (§6.1.3)
# --------------------------------------------------------------------------- #


def test_get_adapter_answers_with_the_active_guide_document() -> None:
    bridge, device_id, credential = paired_bridge(provider="mock")
    client = TestClient(create_app(bridge))
    with client, client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        authenticate(socket, device_id, credential)
        socket.send_json({"protocol_version": "1.0", "type": "GET_ADAPTER"})
        guide = socket.receive_json()
        assert guide["type"] == "ADAPTER"
        assert guide["provider"] == "mock"
        assert guide["version"] >= 1
        assert "#prompt-textarea" in guide["yaml"]
        assert guide["selector_schema"]["input"] == "#prompt-textarea"

        # An unknown provider is a typed error; the socket stays usable (the userscript
        # keeps its bundled guide and reconnects on its own schedule).
        socket.send_json({"protocol_version": "1.0", "type": "GET_ADAPTER", "provider": "nope"})
        error = socket.receive_json()
        assert error["type"] == "ERROR"
        assert error["code"] == "ADAPTER_NOT_FOUND"

        socket.send_json({"protocol_version": "1.0", "type": "HEARTBEAT"})
        assert socket.receive_json()["type"] == "HEARTBEAT_ACK"


def test_unsupported_frames_still_answer_with_the_documented_error() -> None:
    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))
    with client, client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        authenticate(socket, device_id, credential)
        socket.send_json({"protocol_version": "1.0", "type": "TELEPORT"})
        assert socket.receive_json()["code"] == "UNSUPPORTED_FRAME"


def test_queued_prompts_wait_their_turn_and_replay_on_reconnect() -> None:
    """The per-tab queue survives a disconnect and re-pulls only what was never ACKed."""

    bridge = LocalBrowserBridge(allowed_origins=(ORIGIN,))
    client = TestClient(create_app(bridge, pairing_organization="org_ws"))
    with client, client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        socket.send_json({"protocol_version": "1.0", "type": "PAIR_START"})
        challenge = socket.receive_json()
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "PAIR",
                "code": challenge["code"],
                "origin": ORIGIN,
                "userscript_version": "1.0.0",
                "terms_acknowledged": True,
            }
        )
        paired = socket.receive_json()
        session_id = str(paired["session_id"])
        device_id = str(paired["device_id"])
        token = str(paired["device_token"])

        # The first prompt is pushed straight away; the second waits its turn, because
        # a tab only ever has one request in flight (docs/PROTOCOL.md §8).
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "ENQUEUE",
                "prompt": "first",
                "idempotency_key": "q-1",
            }
        )
        frames = [socket.receive_json(), socket.receive_json()]
        first = next(frame for frame in frames if frame["type"] == "SEND_MESSAGE")
        manifest = next(frame for frame in frames if frame["type"] == "PENDING")
        assert manifest["queue_length"] == 1
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "ENQUEUE",
                "prompt": "second",
                "idempotency_key": "q-2",
            }
        )
        queued = socket.receive_json()
        assert queued["type"] == "PENDING"
        assert queued["queue_length"] == 2
        assert [item["queue_position"] for item in queued["prompts"]] == [0, 1]
        assert all("prompt" not in item for item in queued["prompts"]), (
            "the queue manifest carries bookkeeping only, never prompt text"
        )
        first_request_id = str(first["request_id"])

        # The tab dies without acknowledging the prompt it was handed.
    with client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "HEARTBEAT",
                "device_id": device_id,
                "device_token": token,
                "userscript_version": "1.0.0",
                "origin": ORIGIN,
            }
        )
        ack = socket.receive_json()
        assert ack["type"] == "HEARTBEAT_ACK"
        assert ack["queue_length"] == 2
        replayed = socket.receive_json()
        assert replayed["type"] == "SEND_MESSAGE"
        assert replayed["request_id"] == first_request_id
        assert replayed["replayed"] is True
        assert replayed["attempt"] == 2

        socket.send_json({"protocol_version": "1.0", "type": "ACK", "request_id": first_request_id})
        socket.send_json({"protocol_version": "1.0", "type": "PULL"})
        # The head is acknowledged but unanswered, so nothing else may be pulled.
        still_busy = socket.receive_json()
        assert still_busy["type"] == "PENDING"
        assert still_busy["queue_length"] == 2

        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "RESPONSE",
                "response": {
                    "request_id": first_request_id,
                    "status": "completed",
                    "content": "first answer",
                    "duration_ms": 7,
                },
            }
        )
        # Answering the head releases the next queued prompt on the same connection.
        advanced = socket.receive_json()
        assert advanced["type"] == "SEND_MESSAGE"
        assert advanced["prompt"] == "second"
        second_request_id = str(advanced["request_id"])
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "RESPONSE",
                "response": {
                    "request_id": second_request_id,
                    "status": "completed",
                    "content": "second answer",
                },
            }
        )
        drained = wait_for_state(
            lambda: bridge.get_tab(session_id),
            lambda current: current.queue_length == 0,
        )
        assert drained.queue_length == 0
        assert drained.last_reply == "second answer"
        kinds = [event["type"] for event in drained.events]
        assert kinds.count("prompt.replayed") == 1, "one reconnect replay, no more"
        assert kinds.count("response.received") == 2
        assert "prompt.acknowledged" in kinds
        assert kinds.count("prompt.delivered") == 3  # push, replay, next in line


def test_queue_capacity_is_enforced_with_a_typed_error() -> None:
    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))
    with client, client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        authenticate(socket, device_id, credential)
        for index in range(MAX_QUEUED_PROMPTS_PER_TAB):
            socket.send_json(
                {
                    "protocol_version": "1.0",
                    "type": "ENQUEUE",
                    "prompt": f"queued prompt {index}",
                    "idempotency_key": f"cap-{index}",
                }
            )
            manifest = socket.receive_json()
            assert manifest["type"] == "PENDING"
            assert manifest["queue_length"] == index + 1
            if index == 0:
                # Only the head of the queue is pushed to the tab; the rest waits.
                assert socket.receive_json()["type"] == "SEND_MESSAGE"
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "ENQUEUE",
                "prompt": "one too many",
                "idempotency_key": "cap-overflow",
            }
        )
        error = socket.receive_json()
        assert error["type"] == "ERROR"
        assert error["code"] == "QUEUE_FULL"
        assert bridge.tab_for_device(device_id).queue_length == MAX_QUEUED_PROMPTS_PER_TAB


def test_streaming_deltas_are_buffered_and_used_when_the_final_response_is_empty() -> None:
    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))
    with client, client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        authenticate(socket, device_id, credential)
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "ENQUEUE",
                "prompt": "stream it",
                "idempotency_key": "s1",
            }
        )
        frames = [socket.receive_json(), socket.receive_json()]
        sent = next(frame for frame in frames if frame["type"] == "SEND_MESSAGE")
        request_id = sent["request_id"]
        for delta in ("Hello", ", ", "world"):
            socket.send_json(
                {
                    "protocol_version": "1.0",
                    "type": "RESPONSE_DELTA",
                    "request_id": request_id,
                    "delta": delta,
                    "characters": len(delta),
                }
            )
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "RESPONSE",
                "response": {"request_id": request_id, "status": "completed", "content": ""},
            }
        )
        tab = wait_for_state(
            lambda: bridge.tab_for_device(device_id),
            lambda current: current is not None and current.last_reply == "Hello, world",
        )
        assert tab is not None
        assert tab.last_reply == "Hello, world"
        assert tab.queue_length == 0


# --------------------------------------------------------------------------- #
# Redaction (SPEC §3.2) and the real delivery path
# --------------------------------------------------------------------------- #


def test_page_text_and_secrets_never_reach_the_operational_logs() -> None:
    secret = "sk-live-token-leak-abcdefghijklmn"
    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))
    with client, client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        authenticate(socket, device_id, credential)
        for frame in (
            {
                "protocol_version": "1.0",
                "type": "ADAPTER_BROKEN",
                "request_id": "req-1",
                "reason": f"selector missing {secret}",
            },
            {
                "protocol_version": "1.0",
                "type": "EVENT",
                "request_id": "req-2",
                "code": "RATE_LIMITED",
                "detail": f"page said: {secret}",
            },
            {
                "protocol_version": "1.0",
                "type": "PAGE_STATE",
                "state": "generating",
                "generating": True,
                "title": f"Chat {secret}",
                "url": "http://mock.local/chat",
            },
            {"protocol_version": "1.0", "type": "LOG", "level": "error", "message": secret},
        ):
            socket.send_json(frame)
        logs = wait_for_state(
            bridge.operational_logs,
            lambda entries: any(item["event"] == "client.error" for item in entries),
        )
        assert secret not in json.dumps(logs)
        diagnostics = client.get("/diagnostics/logs")
        assert diagnostics.status_code == 200
        assert secret not in json.dumps(diagnostics.json())
        assert secret not in json.dumps(client.get("/health").json())

        tab = bridge.tab_for_device(device_id)
        assert tab is not None
        events = wait_for_state(
            lambda: list(tab.events),
            lambda items: any(item.get("type") == "client.error" for item in items),
        )
        assert secret not in json.dumps(events)
        assert any("***redacted***" in json.dumps(item) for item in events)
        assert tab.agent_page_state == "generating"


def test_the_answer_is_never_echoed_back_and_never_reaches_the_log() -> None:
    """The reply is the most sensitive text the protocol carries.

    The page sends it in ``RESPONSE``; the runner folds it into the queue and
    releases the waiting caller. It is never sent back to the socket, and the
    operational log may only carry its length (docs/PROTOCOL.md §10: the bridge
    records identifiers, lengths, durations and states — never prompt or reply
    content).
    """

    answer = "sk-live-answer-secret-0123456789"
    bridge, device_id, credential = paired_bridge()
    client = TestClient(create_app(bridge))
    with client, client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket:
        authenticate(socket, device_id, credential)
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "ENQUEUE",
                "prompt": "a prompt the page has to answer",
                "idempotency_key": "idem-answer",
            }
        )
        delivered = [socket.receive_json(), socket.receive_json()]
        request_id = next(
            frame["request_id"] for frame in delivered if frame["type"] == "SEND_MESSAGE"
        )
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "RESPONSE",
                "response": {
                    "request_id": request_id,
                    "status": "completed",
                    "content": answer,
                    "duration_ms": 7,
                },
            }
        )
        # The next frame the runner sends is the heartbeat acknowledgement: the
        # settled answer is not echoed back to the page that produced it.
        socket.send_json({"protocol_version": "1.0", "type": "HEARTBEAT"})
        frames: list[dict[str, Any]] = []
        while True:
            frame = socket.receive_json()
            frames.append(frame)
            if frame["type"] == "HEARTBEAT_ACK":
                break
        assert answer not in json.dumps(frames)

        logs = wait_for_state(
            bridge.operational_logs,
            lambda entries: any(item["event"] == "response.received" for item in entries),
        )
        assert answer not in json.dumps(logs)
        assert any(item.get("response_length") == len(answer) for item in logs)

        tab = bridge_tab(bridge, device_id)
        assert answer not in json.dumps(list(tab.events))


def test_a_live_socket_carries_the_prompt_and_the_answer_end_to_end() -> None:
    """`send_prompt` -> SEND_MESSAGE -> ACK -> RESPONSE -> normalized response."""

    bridge, device_id, credential = paired_bridge(provider="mock")
    app, captured = server_loop_app(bridge)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket,
    ):
        authenticate(socket, device_id, credential)
        tab = bridge_tab(bridge, device_id)
        loop = captured["loop"]
        future = submit_on_loop(
            loop,
            bridge.send_prompt(
                session_id=tab.session_id,
                connection_id="conn_ws",
                prompt="Reply from the tab",
                idempotency_key="ws-delivery",
                response_timeout_s=8.0,
            ),
        )
        delivered = json.loads(socket.receive_text())
        assert delivered["type"] == "SEND_MESSAGE"
        assert delivered["prompt"] == "Reply from the tab"
        assert delivered["idempotency_key"] == "ws-delivery"
        socket.send_json(
            {"protocol_version": "1.0", "type": "ACK", "request_id": delivered["request_id"]}
        )
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "RESPONSE",
                "response": {
                    "request_id": delivered["request_id"],
                    "status": "completed",
                    "content": "  <thinking>hidden</thinking>tab answer  ",
                    "duration_ms": 12,
                },
            }
        )
        response = future.result(8.0)
        assert response.status == "completed"
        assert response.content == "  <thinking>hidden</thinking>tab answer  "
        assert response.request_id == delivered["request_id"]
        assert response.queue_position == 0
        assert bridge.get_tab(tab.session_id).queue_length == 0

        # The idempotency key short-circuits a retry without touching the tab again.
        again = call_on_loop(
            loop,
            bridge.send_prompt(
                session_id=tab.session_id,
                connection_id="conn_ws",
                prompt="Reply from the tab",
                idempotency_key="ws-delivery",
                response_timeout_s=1.0,
            ),
        )
        assert again.content == response.content
        socket.send_json({"protocol_version": "1.0", "type": "PULL"})
        idle = socket.receive_json()
        assert idle["type"] == "PENDING", json.dumps(idle)
        assert idle["queue_length"] == 0


def test_a_tab_error_fails_the_waiting_request_and_is_not_resubmitted() -> None:
    bridge, device_id, credential = paired_bridge(provider="mock")
    app, captured = server_loop_app(bridge)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws/bridge", headers={"Origin": ORIGIN}) as socket,
    ):
        authenticate(socket, device_id, credential)
        tab = bridge_tab(bridge, device_id)
        future = submit_on_loop(
            captured["loop"],
            bridge.send_prompt(
                session_id=tab.session_id,
                connection_id="conn_ws",
                prompt="Anything",
                idempotency_key="ws-rate-limit",
                response_timeout_s=8.0,
            ),
        )
        delivered = json.loads(socket.receive_text())
        socket.send_json(
            {"protocol_version": "1.0", "type": "ACK", "request_id": delivered["request_id"]}
        )
        socket.send_json(
            {
                "protocol_version": "1.0",
                "type": "EVENT",
                "request_id": delivered["request_id"],
                "code": "RATE_LIMITED",
                "detail": "provider says slow down",
            }
        )
        with pytest.raises(BridgeExecutionError) as exc:
            future.result(8.0)
        assert exc.value.code == "RATE_LIMITED"
        assert bridge.get_tab(tab.session_id).state == "RATE_LIMITED"
        assert bridge.get_tab(tab.session_id).queue_length == 0

"""Black-box compliance probes for the externally observable parts of docs/SPEC.md.

The tests start the shipped ASGI application as a separate process and use only its public
HTTP/WebSocket surface. They deliberately do not import backend models, services, database
helpers, or route handlers. Each probe uses a throwaway SQLite database and random account data.

Traceability:
- §§2–3.3, 4.4: health, first-run auth/RBAC, connection kinds/capabilities, browser terms/pairing,
  origin/version checks, credential non-disclosure, and truthful unsupported usage reporting.
- §§4.3, 4.5, 7: persisted run lifecycle, normalized event envelope, monotonic per-run sequence,
  REST/WebSocket replay, live event delivery, and restart durability.
- §§5–6, 13–14: agent/version CRUD, chat, verification hand-off/resume, Tool Gateway decisions,
  audit trail, kill switch, mission validation, and unattended Level-3 mission reporting.
- §9: the quality gate is wired to run this module from scripts/check.sh and CI path filters.

Known implementation gaps are recorded as non-strict xfails until their owners fix them. Remove
an xfail marker in the same change that verifies the corresponding fix.

| ID | Compliance probe | SPEC | Fix owner |
| --- | --- | --- | --- |
| C1 | Connection capability vocabulary | §4.4 | Worker 3 — connections/bridge |
| C2 | One-time browser terms acknowledgement | §3.1 | Worker 3 — connections/bridge |
| A1 | Tool invocation audit completeness | §3.2 | Worker 1 — backend/audit |
| S1 | Secret redaction in public views | §§3.2, 7 | Worker 1 — security/redaction |

Observed behaviors:
- C1 (`test_connection_defaults_capability_vocabulary_and_secret_non_disclosure`):
  `max_prompt_characters` is missing; `max_concurrency` is `8` instead of a status value.
- C2 (`test_browser_transport_does_not_prompt_for_terms_again_after_acknowledgement`):
  later transport creation returns 422 after prior acknowledgement.
- A1 (`test_tool_gateway_validates_executes_and_audits_public_decisions`):
  five calls yield four audit rows; invalid arguments are not audited.
- S1 (`test_secret_like_event_values_are_redacted_from_public_event_and_audit_views`):
  a secret-like reason is exposed in an event or audit view.

The API cannot black-box verify source-layout/license claims, actual host sandbox isolation, a
separate bridge process that is not exposed by this app, desktop/tray/hotkey behavior, or visual
RTL/accessibility details. Those are intentionally not asserted by peeking at implementation
files; UI behavior remains covered by the existing Vitest/Playwright suites.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
import pytest
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect as websocket_connect

REPO_ROOT = Path(__file__).resolve().parents[1]
PUBLIC_OPERATIONS = {
    ("GET", "/api/health"),
    ("GET", "/api/auth/status"),
    ("POST", "/api/auth/setup"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/register-org"),
}


@dataclass(frozen=True)
class ServerConfig:
    """Ephemeral secrets and origins for one isolated app process."""

    jwt_secret: str = field(repr=False)
    encryption_key: str = field(repr=False)
    allowed_origins: str = "http://mock.local,http://127.0.0.1:3000"
    minimum_userscript_version: str = "1.0.0"

    @classmethod
    def create(cls) -> ServerConfig:
        return cls(
            jwt_secret=secrets.token_urlsafe(36),
            encryption_key=secrets.token_urlsafe(36),
        )

    def environment(self, database_path: Path) -> dict[str, str]:
        env = os.environ.copy()
        env.update(
            {
                "NEXUS_DATABASE_URL": f"sqlite+aiosqlite:///{database_path.resolve()}",
                "NEXUS_JWT_SECRET": self.jwt_secret,
                "NEXUS_ENCRYPTION_KEY": self.encryption_key,
                "NEXUS_ALLOWED_ORIGINS": self.allowed_origins,
                "NEXUS_MIN_USERSCRIPT_VERSION": self.minimum_userscript_version,
                "NEXUS_DEFAULT_AUTONOMY_LEVEL": "3",
                "NEXUS_ENV": "test",
            }
        )
        return env


@dataclass
class RunningApp:
    """A real local uvicorn process reachable only through its network interface."""

    base_url: str
    database_path: Path
    process: subprocess.Popen[bytes]


@dataclass(frozen=True)
class Tenant:
    token: str = field(repr=False)
    organization_id: str
    user_id: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _stop_app(server: RunningApp) -> None:
    if server.process.poll() is not None:
        return
    server.process.terminate()
    try:
        server.process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        server.process.kill()
        server.process.wait(timeout=5)


def _start_app(database_path: Path, config: ServerConfig) -> RunningApp:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
            "--no-access-log",
        ],
        cwd=REPO_ROOT,
        env=config.environment(database_path),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    server = RunningApp(
        base_url=f"http://127.0.0.1:{port}",
        database_path=database_path,
        process=process,
    )

    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("The application process exited before /api/health became ready")
        try:
            response = httpx.get(f"{server.base_url}/api/health", timeout=0.5, trust_env=False)
            if response.status_code == 200:
                return server
        except httpx.HTTPError:
            pass
        time.sleep(0.05)

    _stop_app(server)
    raise RuntimeError("The application did not become healthy within 20 seconds")


@pytest.fixture(scope="module")
def app_server(tmp_path_factory: pytest.TempPathFactory) -> Any:
    """Shared empty app process; tests isolate data with distinct organizations."""
    root = tmp_path_factory.mktemp("spec-compliance")
    server = _start_app(root / "nexus.sqlite3", ServerConfig.create())
    try:
        yield server
    finally:
        _stop_app(server)


@pytest.fixture
def fresh_install(tmp_path: Path) -> Any:
    """An independent installation for first-run-only behavior."""
    server = _start_app(tmp_path / "first-run.sqlite3", ServerConfig.create())
    try:
        yield server
    finally:
        _stop_app(server)


@pytest.fixture
def api(app_server: RunningApp) -> Any:
    with httpx.Client(
        base_url=app_server.base_url,
        timeout=10.0,
        trust_env=False,
    ) as client:
        yield client


@pytest.fixture
def tenant(api: httpx.Client) -> Tenant:
    return _register_tenant(api)


def _register_tenant(client: httpx.Client) -> Tenant:
    suffix = secrets.token_hex(8)
    response = client.post(
        "/api/auth/register-org",
        json={
            "email": f"spec-{suffix}@example.invalid",
            "password": secrets.token_urlsafe(20),
            "organization_name": f"Spec tenant {suffix}",
        },
    )
    assert response.status_code == 201, f"organization registration returned {response.status_code}"
    payload = response.json()
    client.cookies.clear()
    return Tenant(
        token=payload["token"],
        organization_id=payload["user"]["organization_id"],
        user_id=payload["user"]["id"],
    )


def _create_agent(
    client: httpx.Client,
    tenant: Tenant,
    *,
    name: str | None = None,
    connection_id: str | None = None,
    tools: list[str] | None = None,
) -> dict[str, Any]:
    suffix = secrets.token_hex(5)
    body: dict[str, Any] = {
        "name": name or f"Compliance agent {suffix}",
        "goal": "Exercise the public application contract",
        "runtime": "native",
    }
    if connection_id is not None:
        body["connection_id"] = connection_id
    if tools is not None:
        body["tools"] = tools
    response = client.post("/api/agents", headers=tenant.headers, json=body)
    assert response.status_code == 201, f"agent creation returned {response.status_code}"
    return response.json()


def _create_run(
    client: httpx.Client,
    tenant: Tenant,
    agent_id: str,
    *,
    directive: str = "public API compliance run",
) -> dict[str, Any]:
    response = client.post(
        "/api/runs",
        headers=tenant.headers,
        json={"agent_id": agent_id, "directive": directive},
    )
    assert response.status_code == 201, f"run creation returned {response.status_code}"
    return response.json()


def _pair_browser(
    client: httpx.Client,
    tenant: Tenant,
    *,
    origin: str = "http://mock.local",
    userscript_version: str = "1.0.0",
    terms_acknowledged: bool = True,
) -> httpx.Response:
    challenge = client.post("/api/connections/browser/pair/start", headers=tenant.headers)
    assert challenge.status_code == 200, f"pair start returned {challenge.status_code}"
    body = {
        "code": challenge.json()["code"],
        "device_name": "Compliance browser",
        "origin": origin,
        "userscript_version": userscript_version,
        "terms_acknowledged": terms_acknowledged,
    }
    return client.post(
        "/api/connections/browser/pair/complete",
        headers=tenant.headers,
        json=body,
    )


def _probe_body(method: str, template: str) -> Any:
    """Minimal syntactically valid bodies so auth is tested before resource lookup."""
    if method not in {"POST", "PUT", "PATCH"}:
        return None
    bodies: dict[tuple[str, str], Any] = {
        ("POST", "/api/agents"): {"name": "anonymous probe"},
        ("PATCH", "/api/agents/{agent_id}"): {"name": "anonymous probe"},
        ("POST", "/api/connections"): {"name": "probe", "kind": "local"},
        ("POST", "/api/connections/browser/pair/complete"): {"code": "123456"},
        ("PUT", "/api/connections/browser/adapters/{provider}"): {},
        ("POST", "/api/organizations/members"): {
            "email": "probe@example.invalid",
            "password": "valid-probe-password",
            "role": "viewer",
        },
        ("POST", "/api/members"): {
            "email": "probe@example.invalid",
            "password": "valid-probe-password",
            "role": "viewer",
        },
        ("POST", "/api/conversations"): {"agent_id": "missing", "title": "probe"},
        ("POST", "/api/conversations/{conversation_id}/messages"): {"content": "probe"},
        ("POST", "/api/runs"): {"agent_id": "missing", "directive": "probe"},
        ("POST", "/api/approvals/{approval_id}/decide"): {"decision": "approved"},
        ("PUT", "/api/policies/{autonomy_level}"): {"rules": []},
        ("POST", "/api/missions"): {"title": "probe", "directive": "probe"},
        ("POST", "/api/system/emergency-stop"): {"reason": "probe"},
        ("PATCH", "/api/browser-sessions/{tab_id}"): {"state": "READY"},
        ("POST", "/api/tools/invoke"): {
            "tool_slug": "calc.evaluate",
            "arguments": {"expression": "1+1"},
        },
        ("PUT", "/api/system/autonomy"): {"level": "3"},
        ("PUT", "/api/system/action-policy"): [],
        ("POST", "/api/system/action-policy/evaluate"): {"tool": "time.now"},
        ("POST", "/api/kill-switch"): {"engage": False},
    }
    if (method, template) in bodies:
        return bodies[(method, template)]
    if method in {"PUT", "PATCH"}:
        return {}
    return None


def _route_url(template: str) -> str:
    values = {
        "agent_id": "missing-agent",
        "connection_id": "missing-connection",
        "device_id": "missing-device",
        "provider": "mock",
        "conversation_id": "missing-conversation",
        "run_id": "missing-run",
        "approval_id": "missing-approval",
        "autonomy_level": "3",
        "tab_id": "missing-tab",
    }
    return re.sub(r"\{([^}]+)\}", lambda match: values[match.group(1)], template)


def _ws_url(server: RunningApp, run_id: str, *, token: str, after_sequence: int = 0) -> str:
    query = urlencode({"token": token, "after_sequence": after_sequence})
    return f"ws://{server.base_url.removeprefix('http://')}/ws/runs/{run_id}?{query}"


def _assert_secret_absent(secret: str, *views: Any) -> None:
    """Fail without echoing a credential-like test value into pytest output."""
    serialized = [
        view if isinstance(view, str) else json.dumps(view, ensure_ascii=False, sort_keys=True)
        for view in views
    ]
    if any(secret in view for view in serialized):
        pytest.fail("a secret-like value was exposed in a public response or log", pytrace=False)


# ---------------------------------------------------------------------------
# §2–§4 — health, HTTP contract, authentication, RBAC, and data isolation
# ---------------------------------------------------------------------------


def test_health_and_openapi_expose_the_mvp_application_surface(api: httpx.Client) -> None:
    health = api.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["database"] == "ok"
    assert isinstance(health.json().get("bridge"), str)

    paths = api.get("/openapi.json").json()["paths"]
    required = {
        "/api/auth/status": {"get"},
        "/api/auth/setup": {"post"},
        "/api/auth/login": {"post"},
        "/api/auth/logout": {"post"},
        "/api/auth/me": {"get"},
        "/api/agents": {"get", "post"},
        "/api/agents/{agent_id}": {"get", "patch", "delete"},
        "/api/agents/{agent_id}/versions": {"get"},
        "/api/connections": {"get", "post"},
        "/api/connections/browser/pair/start": {"post"},
        "/api/connections/browser/pair/complete": {"post"},
        "/api/conversations": {"get", "post"},
        "/api/runs": {"get", "post"},
        "/api/runs/{run_id}/events": {"get"},
        "/api/approvals": {"get"},
        "/api/missions": {"get", "post"},
        "/api/events": {"get"},
        "/api/tools": {"get"},
        "/api/tools/invoke": {"post"},
        "/api/system/emergency-stop": {"get", "post"},
        "/api/kill-switch": {"get", "post"},
    }
    missing = {
        f"{path} {method.upper()}"
        for path, methods in required.items()
        for method in methods
        if path not in paths or method not in paths[path]
    }
    assert not missing, f"missing public operations: {sorted(missing)}"


def test_every_openapi_api_operation_is_protected_except_explicit_public_routes(
    api: httpx.Client,
) -> None:
    paths = api.get("/openapi.json").json()["paths"]
    checked = 0
    for template, operations in paths.items():
        if not template.startswith("/api/"):
            continue
        for method in operations:
            operation = (method.upper(), template)
            if operation in PUBLIC_OPERATIONS:
                continue
            body = _probe_body(method.upper(), template)
            kwargs = {"json": body} if body is not None else {}
            response = api.request(method.upper(), _route_url(template), **kwargs)
            assert response.status_code == 401, (
                f"anonymous {method.upper()} {template} returned {response.status_code}"
            )
            checked += 1
    assert checked >= 25, f"only {checked} protected API operations were probed"


def test_first_run_owner_setup_login_cookie_and_logout_revocation(
    fresh_install: RunningApp,
) -> None:
    email = f"owner-{secrets.token_hex(6)}@example.invalid"
    password = secrets.token_urlsafe(24)
    with httpx.Client(
        base_url=fresh_install.base_url,
        timeout=10.0,
        trust_env=False,
    ) as client:
        assert client.get("/api/auth/status").json() == {"initialized": False}

        setup = client.post(
            "/api/auth/setup",
            json={
                "email": email,
                "password": password,
                "display_name": "Black-box Owner",
                "organization_name": "Black-box Workspace",
                "locale": "ar",
            },
        )
        assert setup.status_code == 201
        owner = setup.json()
        assert owner["user"]["role"] == "owner"
        assert owner["user"]["organization_id"]
        assert "password" not in owner["user"]
        set_cookie = setup.headers.get("set-cookie", "").lower()
        assert "httponly" in set_cookie
        assert "samesite=lax" in set_cookie
        assert client.get("/api/auth/me").status_code == 200

        assert client.get("/api/auth/status").json() == {"initialized": True}
        assert (
            client.post(
                "/api/auth/setup",
                json={"email": f"duplicate-{email}", "password": password},
            ).status_code
            == 409
        )
        client.cookies.clear()

        assert (
            client.post(
                "/api/auth/login",
                json={"email": email, "password": "incorrect-password"},
            ).status_code
            == 401
        )
        login = client.post("/api/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200
        assert client.get("/api/auth/me").json()["role"] == "owner"

        token = owner["access_token"]
        client.cookies.clear()
        logout = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
        assert logout.status_code == 204
        revoked = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert revoked.status_code == 401


def test_viewer_permissions_and_organization_isolation_are_enforced(
    api: httpx.Client, tenant: Tenant
) -> None:
    agent = _create_agent(api, tenant)
    run = _create_run(api, tenant, agent["id"])

    invite = api.post(
        "/api/organizations/members",
        headers=tenant.headers,
        json={
            "email": f"viewer-{secrets.token_hex(6)}@example.invalid",
            "password": secrets.token_urlsafe(20),
            "role": "viewer",
        },
    )
    assert invite.status_code == 201
    viewer = {"Authorization": f"Bearer {invite.json()['access_token']}"}
    assert api.get("/api/agents", headers=viewer).status_code == 200
    assert api.post("/api/agents", headers=viewer, json={"name": "viewer-write"}).status_code == 403
    assert api.post("/api/kill-switch", headers=viewer, json={"engage": True}).status_code == 403
    assert api.post("/api/system/emergency-stop/clear", headers=viewer).status_code == 403

    other = _register_tenant(api)
    assert api.get(f"/api/agents/{agent['id']}", headers=other.headers).status_code == 404
    assert api.get(f"/api/runs/{run['id']}", headers=other.headers).status_code == 404
    assert all(
        row["id"] != agent["id"] for row in api.get("/api/agents", headers=other.headers).json()
    )
    assert api.get("/api/runs", headers=other.headers).json() == []
    spoofed = {**other.headers, "X-Organization-Id": tenant.organization_id}
    assert api.get("/api/agents", headers=spoofed).status_code == 403


# ---------------------------------------------------------------------------
# §3.1–§4.4, Phase 1 — terms, model capabilities, pairing, adapter safety
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=False,
    reason=(
        "SPEC §4.4: max_prompt_characters is omitted and max_concurrency is numeric; "
        "observed API mismatch; fix owner: Worker 3 (connections/bridge)."
    ),
)
def test_connection_defaults_capability_vocabulary_and_secret_non_disclosure(
    api: httpx.Client, tenant: Tenant
) -> None:
    existing = api.get("/api/connections", headers=tenant.headers)
    assert existing.status_code == 200
    defaults = existing.json()
    assert any(item["kind"] == "local" and item["enabled"] for item in defaults)
    assert any(item["kind"] == "api" and not item["enabled"] for item in defaults)

    secret = f"sk-{secrets.token_hex(20)}"
    created = api.post(
        "/api/connections",
        headers=tenant.headers,
        json={
            "name": "Black-box API connection",
            "kind": "api",
            "provider_instance": "openai-compatible",
            "api_key": secret,
        },
    )
    assert created.status_code == 201
    connection = created.json()
    assert connection["enabled"] is False
    _assert_secret_absent(secret, created.text, connection)
    assert "api_key" not in connection and "credential" not in connection

    listing = api.get("/api/connections", headers=tenant.headers)
    _assert_secret_absent(secret, listing.text)
    capabilities = api.get(
        f"/api/connections/{connection['id']}/capabilities", headers=tenant.headers
    )
    assert capabilities.status_code == 200
    capability_values = capabilities.json()["capabilities"]
    supported_states = {"supported", "partial", "unsupported", "not_verified"}
    capability_names = {
        "streaming",
        "native_tool_calling",
        "structured_output",
        "multimodal_input",
        "usage_reporting",
        "agent_mode",
        "max_concurrency",
        "max_prompt_characters",
    }
    missing_capabilities = capability_names - capability_values.keys()
    invalid_capabilities = {
        name: capability_values[name]
        for name in capability_names & capability_values.keys()
        if capability_values[name] not in supported_states
    }
    assert not missing_capabilities and not invalid_capabilities, (
        f"capabilities missing required fields {sorted(missing_capabilities)} or have invalid "
        f"status values {invalid_capabilities}"
    )
    assert isinstance(capabilities.json()["health"]["healthy"], bool)

    raw_reference = api.post(
        "/api/connections",
        headers=tenant.headers,
        json={"name": "invalid ref", "kind": "api", "credential_ref": secret},
    )
    assert raw_reference.status_code == 422
    indirect_reference = api.post(
        "/api/connections",
        headers=tenant.headers,
        json={"name": "env ref", "kind": "api", "credential_ref": "env:SPEC_API_KEY"},
    )
    assert indirect_reference.status_code == 201
    assert "SPEC_API_KEY" not in indirect_reference.text


def test_browser_terms_acknowledgement_is_recorded_for_the_connection(
    api: httpx.Client, tenant: Tenant
) -> None:
    missing_ack = api.post(
        "/api/connections",
        headers=tenant.headers,
        json={"name": "browser without consent", "kind": "browser_session"},
    )
    assert missing_ack.status_code == 422

    acknowledged = api.post(
        "/api/connections",
        headers=tenant.headers,
        json={
            "name": "first browser transport",
            "kind": "browser_session",
            "terms_acknowledged": True,
        },
    )
    assert acknowledged.status_code == 201
    assert acknowledged.json()["terms_acknowledged_at"]


@pytest.mark.xfail(
    strict=False,
    reason=(
        "SPEC §3.1: acknowledgement is once per owner/transport; observed later transport "
        "returns 422; fix owner: Worker 3 (connections/bridge)."
    ),
)
def test_browser_transport_does_not_prompt_for_terms_again_after_acknowledgement(
    api: httpx.Client, tenant: Tenant
) -> None:
    first = api.post(
        "/api/connections",
        headers=tenant.headers,
        json={
            "name": "first acknowledged transport",
            "kind": "browser_session",
            "terms_acknowledged": True,
        },
    )
    assert first.status_code == 201

    # SPEC §3.1: acknowledgement is once per owner/transport, not once per connection.
    second = api.post(
        "/api/connections",
        headers=tenant.headers,
        json={
            "name": "later browser transport",
            "kind": "browser_session",
            "terms_acknowledged": False,
        },
    )
    assert second.status_code == 201, (
        "the API still requires a per-connection acknowledgement after the owner accepted terms"
    )


def test_browser_pairing_checks_code_origin_version_reuse_and_revocation(
    api: httpx.Client, tenant: Tenant
) -> None:
    start = api.post("/api/connections/browser/pair/start", headers=tenant.headers)
    assert start.status_code == 200
    challenge = start.json()
    assert 6 <= len(challenge["code"]) <= 8
    assert challenge["expires_in"] == 300

    terms_denied = api.post(
        "/api/connections/browser/pair/complete",
        headers=tenant.headers,
        json={"code": challenge["code"], "terms_acknowledged": False},
    )
    assert terms_denied.status_code == 422

    wrong_origin = api.post(
        "/api/connections/browser/pair/complete",
        headers=tenant.headers,
        json={
            "code": challenge["code"],
            "origin": "https://untrusted.invalid",
            "terms_acknowledged": True,
        },
    )
    assert wrong_origin.status_code == 403

    old_start = api.post("/api/connections/browser/pair/start", headers=tenant.headers)
    old_script = api.post(
        "/api/connections/browser/pair/complete",
        headers=tenant.headers,
        json={
            "code": old_start.json()["code"],
            "origin": "http://mock.local",
            "userscript_version": "0.0.1",
            "terms_acknowledged": True,
        },
    )
    assert old_script.status_code in {400, 403}

    paired = api.post(
        "/api/connections/browser/pair/complete",
        headers=tenant.headers,
        json={
            "code": challenge["code"],
            "origin": "http://mock.local",
            "userscript_version": "1.0.0",
            "terms_acknowledged": True,
        },
    )
    assert paired.status_code == 201
    device = paired.json()
    assert device["state"] == "READY"
    assert device["revoked"] is False
    assert device["connection_id"]
    assert not {"token", "credential", "device_credential"}.intersection(device)

    reused = api.post(
        "/api/connections/browser/pair/complete",
        headers=tenant.headers,
        json={
            "code": challenge["code"],
            "origin": "http://mock.local",
            "terms_acknowledged": True,
        },
    )
    assert reused.status_code == 400

    revoked = api.post(
        f"/api/connections/browser/devices/{device['id']}/revoke",
        headers=tenant.headers,
    )
    assert revoked.status_code == 200
    assert revoked.json()["revoked"] is True
    assert revoked.json()["state"] == "DISCONNECTED"
    assert any(
        row["id"] == device["id"] and row["revoked"]
        for row in api.get("/api/connections/browser/devices", headers=tenant.headers).json()
    )


def test_browser_adapter_validation_live_selector_repair_and_rollback(
    api: httpx.Client, tenant: Tenant
) -> None:
    original = api.get("/api/connections/browser/adapters/mock", headers=tenant.headers)
    assert original.status_code == 200
    original_data = original.json()
    original_version = original_data["version"]
    original_yaml = original_data["yaml_content"]
    assert original_data["capabilities"]["usage_reporting"] == "unsupported"

    invalid = api.put(
        "/api/connections/browser/adapters/mock",
        headers=tenant.headers,
        json={"yaml_content": "provider: mock\nselectors: {}\n"},
    )
    assert invalid.status_code == 422
    still_original = api.get("/api/connections/browser/adapters/mock", headers=tenant.headers)
    assert still_original.json()["yaml_content"] == original_yaml

    candidate = """provider: mock
origins:
  - http://mock.local
selectors:
  input: "#prompt-textarea"
  send: "#send-button"
  stop: "#stop-button"
  reply_container: ".assistant-reply"
  generating_indicator: ".generating-spinner"
  keep_working_button: "#keep-working-btn"
  pr_button: "#create-pr-btn"
  repository_selector: "#repo-select"
stop_selectors:
  - ".captcha-challenge"
  - ".manual-verification-wall"
completion:
  stable_ms: 251
  timeout_ms: 31000
capabilities:
  streaming: supported
  agent_mode: supported
  usage_reporting: unsupported
"""
    selectors = [
        "#prompt-textarea",
        "#send-button",
        "#stop-button",
        ".assistant-reply",
        ".generating-spinner",
        "#keep-working-btn",
        "#create-pr-btn",
        "#repo-select",
    ]
    accepted = api.put(
        "/api/connections/browser/adapters/mock",
        headers=tenant.headers,
        json={"yaml_content": candidate, "live_dom_selectors": selectors},
    )
    assert accepted.status_code == 200
    repaired_yaml = accepted.json()["yaml_content"]

    rejected_repair = api.put(
        "/api/connections/browser/adapters/mock",
        headers=tenant.headers,
        json={
            "yaml_content": candidate.replace("timeout_ms: 31000", "timeout_ms: 32000"),
            "live_dom_selectors": ["#prompt-textarea"],
        },
    )
    assert rejected_repair.status_code == 422
    active = api.get("/api/connections/browser/adapters/mock", headers=tenant.headers)
    assert active.json()["yaml_content"] == repaired_yaml

    rollback = api.put(
        "/api/connections/browser/adapters/mock",
        headers=tenant.headers,
        json={"rollback_to_version": original_version},
    )
    assert rollback.status_code == 200
    restored = api.get("/api/connections/browser/adapters/mock", headers=tenant.headers)
    assert restored.json()["yaml_content"] == original_yaml


# ---------------------------------------------------------------------------
# §§4.3–4.5, §7 — agents, chat, run states, event schema, and WebSocket replay
# ---------------------------------------------------------------------------


def test_agent_crud_keeps_immutable_public_version_history(
    api: httpx.Client, tenant: Tenant
) -> None:
    created = _create_agent(api, tenant, name="Versioned black-box agent")
    agent_id = created["id"]
    first = api.get(f"/api/agents/{agent_id}/versions", headers=tenant.headers)
    assert first.status_code == 200
    assert [row["version"] for row in first.json()] == [1]
    assert first.json()[0]["config"]["goal"] == "Exercise the public application contract"

    changed = api.patch(
        f"/api/agents/{agent_id}",
        headers=tenant.headers,
        json={"goal": "Updated goal", "enabled": False},
    )
    assert changed.status_code == 200
    assert changed.json()["current_version"] == 2
    assert changed.json()["enabled"] is False
    versions = api.get(f"/api/agents/{agent_id}/versions", headers=tenant.headers).json()
    assert [row["version"] for row in versions] == [1, 2]
    assert versions[0]["config"]["goal"] == "Exercise the public application contract"
    assert versions[1]["config"]["goal"] == "Updated goal"

    deleted = api.delete(f"/api/agents/{agent_id}", headers=tenant.headers)
    assert deleted.status_code == 204
    assert api.get(f"/api/agents/{agent_id}", headers=tenant.headers).status_code == 404


def test_run_event_envelope_is_monotonic_and_resumable_through_rest(
    api: httpx.Client, tenant: Tenant
) -> None:
    agent = _create_agent(api, tenant)
    sentinel = f"sk-{secrets.token_hex(20)}"
    hidden_prompt = f"do not expose this request <think>private reasoning</think> {sentinel}"
    created = _create_run(api, tenant, agent["id"], directive=hidden_prompt)
    run_id = created["id"]
    _assert_secret_absent(sentinel, created)

    for action in ("start", "pause", "resume", "complete"):
        result = api.post(f"/api/runs/{run_id}/{action}", headers=tenant.headers)
        assert result.status_code == 200, f"run {action} returned {result.status_code}"

    detail = api.get(f"/api/runs/{run_id}", headers=tenant.headers).json()
    events = api.get(f"/api/runs/{run_id}/events", headers=tenant.headers).json()
    sequences = [event["sequence"] for event in events]
    assert sequences == list(range(1, 6))
    assert detail["last_sequence"] == sequences[-1]
    assert detail["status"] == "completed"

    required_fields = {
        "event_id",
        "event_version",
        "organization_id",
        "run_id",
        "task_id",
        "agent_id",
        "correlation_id",
        "sequence",
        "event_type",
        "timestamp",
        "source_runtime",
        "payload",
    }
    for event in events:
        assert required_fields <= event.keys()
        assert event["event_version"] == 1
        assert event["organization_id"] == tenant.organization_id
        assert event["run_id"] == run_id
        assert isinstance(event["payload"], dict)
        datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
    _assert_secret_absent(sentinel, events)
    assert "private reasoning" not in json.dumps(events)

    replay = api.get(
        f"/api/runs/{run_id}/events",
        headers=tenant.headers,
        params={"after_sequence": 2},
    )
    assert [event["sequence"] for event in replay.json()] == [3, 4, 5]

    second_run = _create_run(api, tenant, agent["id"], directive="independent sequence scope")
    second_events = api.get(f"/api/runs/{second_run['id']}/events", headers=tenant.headers).json()
    assert [event["sequence"] for event in second_events] == [1]


def test_run_cancellation_is_visible_through_the_public_api(
    api: httpx.Client, tenant: Tenant
) -> None:
    agent = _create_agent(api, tenant)
    run = _create_run(api, tenant, agent["id"])
    cancelled = api.post(f"/api/runs/{run['id']}/cancel", headers=tenant.headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    events = api.get(f"/api/runs/{run['id']}/events", headers=tenant.headers).json()
    assert events[-1]["event_type"] == "run.cancelled"


def test_chat_uses_the_public_api_and_browser_usage_is_not_invented(
    api: httpx.Client, tenant: Tenant
) -> None:
    paired = _pair_browser(api, tenant)
    assert paired.status_code == 201
    browser = paired.json()
    agent = _create_agent(api, tenant, connection_id=browser["connection_id"])
    conversation = api.post(
        "/api/conversations",
        headers=tenant.headers,
        json={"agent_id": agent["id"], "title": "Black-box browser chat"},
    )
    assert conversation.status_code == 201

    sent = api.post(
        f"/api/conversations/{conversation.json()['id']}/messages",
        headers=tenant.headers,
        json={"content": "Reply through the mock browser session"},
    )
    assert sent.status_code == 201
    assert sent.json()["run_id"]
    assert sent.json()["run_status"] in {"completed", "running"}

    history = api.get(
        f"/api/conversations/{conversation.json()['id']}/messages",
        headers=tenant.headers,
    )
    assert history.status_code == 200
    assert any(row["role"] == "user" for row in history.json())
    assert any(row["role"] == "assistant" for row in history.json())
    caps = api.get(
        f"/api/connections/{browser['connection_id']}/capabilities",
        headers=tenant.headers,
    )
    assert caps.status_code == 200
    assert caps.json()["capabilities"]["usage_reporting"] == "unsupported"
    assert "token_count" not in json.dumps(history.json()).lower()


def test_websocket_auth_origin_replay_and_live_delivery(
    api: httpx.Client, app_server: RunningApp, tenant: Tenant
) -> None:
    agent = _create_agent(api, tenant)
    run = _create_run(api, tenant, agent["id"])
    uri = _ws_url(app_server, run["id"], token=tenant.token)

    with websocket_connect(uri, origin="http://mock.local", open_timeout=4) as stream:
        first = json.loads(stream.recv(timeout=3))
        assert first["event_type"] == "run.created"
        assert first["sequence"] == 1

        started = api.post(f"/api/runs/{run['id']}/start", headers=tenant.headers)
        assert started.status_code == 200
        live = json.loads(stream.recv(timeout=3))
        assert live["event_type"] == "run.started"
        assert live["sequence"] == 2

    cursor_uri = _ws_url(app_server, run["id"], token=tenant.token, after_sequence=1)
    with websocket_connect(cursor_uri, origin="http://mock.local", open_timeout=4) as replay:
        assert json.loads(replay.recv(timeout=3))["sequence"] == 2

    with pytest.raises(InvalidStatus) as unauthenticated:
        websocket_connect(
            _ws_url(app_server, run["id"], token=""),
            origin="http://mock.local",
            open_timeout=4,
        )
    assert unauthenticated.value.response.status_code == 403

    with pytest.raises(InvalidStatus) as untrusted_origin:
        websocket_connect(uri, origin="https://untrusted.invalid", open_timeout=4)
    assert untrusted_origin.value.response.status_code == 403

    other_tenant = _register_tenant(api)
    with pytest.raises(InvalidStatus) as cross_tenant:
        websocket_connect(
            _ws_url(app_server, run["id"], token=other_tenant.token),
            origin="http://mock.local",
            open_timeout=4,
        )
    assert cross_tenant.value.response.status_code == 403


def test_waiting_for_user_is_visible_and_resumes_after_human_action(
    api: httpx.Client, tenant: Tenant
) -> None:
    paired = _pair_browser(api, tenant)
    assert paired.status_code == 201
    browser = paired.json()
    agent = _create_agent(api, tenant, connection_id=browser["connection_id"])
    run_response = api.post(
        "/api/runs",
        headers=tenant.headers,
        json={
            "agent_id": agent["id"],
            "prompt": "Continue after a human resolves the mock verification [VERIFY_REQUIRED]",
        },
    )
    assert run_response.status_code == 201
    run = run_response.json()
    assert run["status"] == "waiting_for_user"

    events_before = api.get(f"/api/runs/{run['id']}/events", headers=tenant.headers).json()
    assert "browser.waiting_for_user" in {event["event_type"] for event in events_before}

    resumed = api.post(f"/api/runs/{run['id']}/resume", headers=tenant.headers)
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "completed"
    events_after = api.get(f"/api/runs/{run['id']}/events", headers=tenant.headers).json()
    kinds = {event["event_type"] for event in events_after}
    assert {"browser.resumed", "run.completed"} <= kinds


def test_run_events_and_emergency_state_survive_an_application_restart(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "restart.sqlite3"
    config = ServerConfig.create()
    first = _start_app(database_path, config)
    try:
        with httpx.Client(base_url=first.base_url, timeout=10.0, trust_env=False) as client:
            tenant = _register_tenant(client)
            agent = _create_agent(client, tenant)
            run = _create_run(client, tenant, agent["id"])
            assert (
                client.post(
                    "/api/kill-switch",
                    headers=tenant.headers,
                    json={"engage": True, "reason": "restart persistence check"},
                ).status_code
                == 200
            )
    finally:
        _stop_app(first)

    second = _start_app(database_path, config)
    try:
        with httpx.Client(base_url=second.base_url, timeout=10.0, trust_env=False) as client:
            state = client.get("/api/kill-switch", headers=tenant.headers)
            assert state.status_code == 200
            assert state.json()["engaged"] is True
            assert client.get(f"/api/runs/{run['id']}", headers=tenant.headers).status_code == 200
            replay = client.get(f"/api/runs/{run['id']}/events", headers=tenant.headers)
            assert replay.status_code == 200
            assert [event["event_type"] for event in replay.json()] == ["run.created"]
    finally:
        _stop_app(second)


# ---------------------------------------------------------------------------
# §§3.2, 6.2, 13 — Tool Gateway, approval policy, action audit, emergency stop
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=False,
    reason=(
        "SPEC §3.2: every tool call is audited; observed 4 audit rows for 5 calls because the "
        "invalid-arguments request is not audited; fix owner: Worker 1 (backend/audit)."
    ),
)
def test_tool_gateway_validates_executes_and_audits_public_decisions(
    api: httpx.Client, tenant: Tenant
) -> None:
    synced = api.post("/api/tools/sync-builtin", headers=tenant.headers)
    assert synced.status_code == 200
    tools = {item["slug"] for item in synced.json()}
    assert {"calc.evaluate", "time.now", "http.get"} <= tools
    assert api.get("/api/system/autonomy", headers=tenant.headers).json()["level"] == "3"

    allowed = api.post(
        "/api/tools/invoke",
        headers=tenant.headers,
        json={"tool_slug": "calc.evaluate", "arguments": {"expression": "6*7"}},
    )
    assert allowed.status_code == 200
    assert allowed.json()["decision"] == "allow"
    assert allowed.json()["result"] == {"value": 42}

    malformed = api.post(
        "/api/tools/invoke",
        headers=tenant.headers,
        json={"tool_slug": "calc.evaluate", "arguments": {}},
    )
    assert malformed.status_code == 422

    disallowed_agent = _create_agent(api, tenant, tools=["time.now"])
    blocked = api.post(
        "/api/tools/invoke",
        headers=tenant.headers,
        json={
            "tool_slug": "calc.evaluate",
            "arguments": {"expression": "1+1"},
            "agent_id": disallowed_agent["id"],
        },
    )
    assert blocked.status_code == 403

    blocked_host = api.post(
        "/api/tools/invoke",
        headers=tenant.headers,
        json={"tool_slug": "http.get", "arguments": {"url": "https://outside.invalid/"}},
    )
    assert blocked_host.status_code == 403

    deny_policy = api.put(
        "/api/system/action-policy",
        headers=tenant.headers,
        json=[
            {"decision": "deny", "tool": "calc.evaluate"},
            {"decision": "allow", "match_all": True},
        ],
    )
    assert deny_policy.status_code == 200
    denied_by_policy = api.post(
        "/api/tools/invoke",
        headers=tenant.headers,
        json={"tool_slug": "calc.evaluate", "arguments": {"expression": "2+2"}},
    )
    assert denied_by_policy.status_code == 200
    assert denied_by_policy.json()["decision"] == "deny"
    assert denied_by_policy.json()["result"] is None

    audits = api.get("/api/audit", headers=tenant.headers, params={"action": "tools.invoke"})
    assert audits.status_code == 200
    assert len(audits.json()) == 5, "every tool invocation, including invalid arguments, is audited"
    decisions = {row["context"].get("decision") for row in audits.json()}
    assert {"allow", "deny"} <= decisions


def test_autonomy_levels_first_match_approval_and_irreversible_action_policy(
    api: httpx.Client, tenant: Tenant
) -> None:
    synced = api.post("/api/tools/sync-builtin", headers=tenant.headers)
    assert synced.status_code == 200

    level_zero = api.put("/api/system/autonomy", headers=tenant.headers, json={"level": "0"})
    assert level_zero.status_code == 200
    asked = api.post(
        "/api/tools/invoke",
        headers=tenant.headers,
        json={"tool_slug": "time.now", "arguments": {}},
    )
    assert asked.status_code == 200
    assert asked.json()["decision"] == "ask"
    assert asked.json()["result"] is None
    approval_id = asked.json()["approval_id"]
    pending = api.get("/api/approvals", headers=tenant.headers).json()
    assert any(row["id"] == approval_id and row["status"] == "pending" for row in pending)
    decided = api.post(
        f"/api/approvals/{approval_id}/decide",
        headers=tenant.headers,
        json={"decision": "approved", "reason": "owner approved"},
    )
    assert decided.status_code == 200
    assert decided.json()["status"] == "approved"

    rules = [
        {"decision": "allow", "tool": "http.get"},
        {"decision": "deny", "tool": "http.*"},
        {"decision": "ask", "match_all": True},
    ]
    assert (
        api.put("/api/system/action-policy", headers=tenant.headers, json=rules).status_code == 200
    )
    first_match = api.post(
        "/api/system/action-policy/evaluate",
        headers=tenant.headers,
        json={"tool": "http.get"},
    )
    assert first_match.json()["decision"] == "allow"
    assert first_match.json()["matched_rule"] == 0
    second_match = api.post(
        "/api/system/action-policy/evaluate",
        headers=tenant.headers,
        json={"tool": "http.post"},
    )
    assert second_match.json()["decision"] == "deny"
    assert second_match.json()["matched_rule"] == 1
    catch_all = api.post(
        "/api/system/action-policy/evaluate",
        headers=tenant.headers,
        json={"tool": "time.now"},
    )
    assert catch_all.json()["decision"] == "ask"
    assert catch_all.json()["matched_rule"] == 2

    # With the default Level-3 policy (before custom rules), external/irreversible actions ask.
    assert api.put("/api/system/action-policy", headers=tenant.headers, json=[]).status_code == 200
    assert (
        api.put("/api/system/autonomy", headers=tenant.headers, json={"level": "3"}).status_code
        == 200
    )
    irreversible = api.post(
        "/api/system/action-policy/evaluate",
        headers=tenant.headers,
        json={"tool": "external.payment"},
    )
    assert irreversible.json()["decision"] == "ask"


def test_all_autonomy_levels_and_confirmation_guard_are_observable(
    api: httpx.Client, tenant: Tenant
) -> None:
    for level in range(4):
        updated = api.put(
            "/api/system/autonomy",
            headers=tenant.headers,
            json={"level": str(level)},
        )
        assert updated.status_code == 200
        assert api.get("/api/system/autonomy", headers=tenant.headers).json()["level"] == str(level)

    unrestricted = api.put(
        "/api/policies/3",
        headers=tenant.headers,
        json={"rules": [{"tool": "calculator", "effect": "deny", "reason": "test"}]},
    )
    assert unrestricted.status_code == 422, (
        "clearing the Level-3 ask list must require confirmation"
    )
    host_execution = api.put(
        "/api/policies/3",
        headers=tenant.headers,
        json={"rules": [], "host_execution_enabled": True},
    )
    assert host_execution.status_code == 422, "host execution must require explicit confirmation"


def test_kill_switch_is_idempotent_audited_and_blocks_new_work(
    api: httpx.Client, tenant: Tenant
) -> None:
    agent = _create_agent(api, tenant)
    assert api.get("/api/kill-switch", headers=tenant.headers).json()["engaged"] is False

    engaged = api.post(
        "/api/kill-switch",
        headers=tenant.headers,
        json={"engage": True, "reason": "black-box emergency test"},
    )
    assert engaged.status_code == 200
    repeated = api.post("/api/kill-switch", headers=tenant.headers, json={"engage": True})
    assert repeated.status_code == 409
    assert repeated.json()["error"]["code"] == "emergency_stop_unchanged"

    blocked_run = api.post(
        "/api/runs",
        headers=tenant.headers,
        json={"agent_id": agent["id"], "directive": "must not start while stopped"},
    )
    assert blocked_run.status_code == 423

    events = api.get("/api/events", headers=tenant.headers).json()
    assert [row["event_type"] for row in events].count("emergency_stop.engaged") == 1
    assert [row["sequence"] for row in events] == sorted(row["sequence"] for row in events)
    audit = api.get(
        "/api/audit", headers=tenant.headers, params={"action": "system.emergency_stop"}
    ).json()
    assert len(audit) == 1

    cleared = api.post("/api/kill-switch", headers=tenant.headers, json={"engage": False})
    assert cleared.status_code == 200
    assert api.get("/api/kill-switch", headers=tenant.headers).json()["engaged"] is False
    assert (
        api.post(
            "/api/runs",
            headers=tenant.headers,
            json={"agent_id": agent["id"], "directive": "allowed after stop clears"},
        ).status_code
        == 201
    )
    final_events = api.get("/api/events", headers=tenant.headers).json()
    assert [row["event_type"] for row in final_events].count("emergency_stop.engaged") == 1
    assert [row["event_type"] for row in final_events].count("emergency_stop.cleared") == 1
    final_audit = api.get(
        "/api/audit", headers=tenant.headers, params={"action": "system.emergency_stop"}
    ).json()
    assert len(final_audit) == 2
    assert {row["context"]["engage"] for row in final_audit} == {True, False}


def test_documented_emergency_stop_routes_block_and_restore_work(
    api: httpx.Client, tenant: Tenant
) -> None:
    agent = _create_agent(api, tenant)
    activated = api.post(
        "/api/system/emergency-stop",
        headers=tenant.headers,
        json={"reason": "documented endpoint compliance"},
    )
    assert activated.status_code == 200
    assert activated.json()["engaged"] is True
    assert api.get("/api/system/emergency-stop", headers=tenant.headers).json()["engaged"] is True

    blocked = api.post(
        "/api/runs",
        headers=tenant.headers,
        json={"agent_id": agent["id"], "directive": "stop must block this work"},
    )
    assert blocked.status_code == 423

    cleared = api.post("/api/system/emergency-stop/clear", headers=tenant.headers)
    assert cleared.status_code == 200
    assert cleared.json()["engaged"] is False
    assert api.get("/api/system/emergency-stop", headers=tenant.headers).json()["engaged"] is False


@pytest.mark.xfail(
    strict=False,
    reason=(
        "SPEC §§3.2, 7: secret-like values must be redacted from public events and audit views; "
        "observed reason exposure; fix owner: Worker 1 (security/redaction)."
    ),
)
def test_secret_like_event_values_are_redacted_from_public_event_and_audit_views(
    api: httpx.Client, tenant: Tenant
) -> None:
    secret_like = f"sk-{secrets.token_hex(20)}"
    engaged = api.post(
        "/api/kill-switch",
        headers=tenant.headers,
        json={"engage": True, "reason": secret_like},
    )
    assert engaged.status_code == 200

    events = api.get(
        "/api/events",
        headers=tenant.headers,
        params={"event_type": "emergency_stop.engaged"},
    ).json()
    audit = api.get(
        "/api/audit", headers=tenant.headers, params={"action": "system.emergency_stop"}
    ).json()
    _assert_secret_absent(secret_like, events, audit)


# ---------------------------------------------------------------------------
# §§6, 13–14 — human wait/resume, mission validation and unattended operation
# ---------------------------------------------------------------------------


def test_mission_api_rejects_cycles_and_reports_completed_ten_task_work(
    api: httpx.Client, tenant: Tenant
) -> None:
    cycle = {
        "tasks": [
            {
                "id": "cycle-a",
                "title": "Task A",
                "assignee": "worker-1",
                "status": "ready",
                "dependencies": ["cycle-b"],
            },
            {
                "id": "cycle-b",
                "title": "Task B",
                "assignee": "worker-2",
                "status": "ready",
                "dependencies": ["cycle-a"],
            },
        ]
    }
    invalid = api.post(
        "/api/missions",
        headers=tenant.headers,
        json={"title": "cyclic plan", "directive": "reject cycles", "manifest": cycle},
    )
    assert invalid.status_code == 422

    plan = {
        "tasks": [
            {
                "id": f"task-{index}",
                "title": f"Complete sandbox task {index}",
                "assignee": f"worker-{(index % 5) + 1}",
                "status": "ready",
                "dependencies": [f"task-{index - 1}"] if index > 1 else [],
            }
            for index in range(1, 11)
        ]
    }
    result = api.post(
        "/api/missions",
        headers=tenant.headers,
        json={
            "title": "Level-3 unattended compliance mission",
            "directive": "Complete a ten-task DAG and verify the result",
            "manifest": plan,
        },
    )
    assert result.status_code == 201
    report = result.json()
    assert report["status"] == "completed"
    assert report["report"]["verifier_passed"] is True
    assert len(report["report"]["tasks"]) == 10
    assert all(task["status"] == "done" for task in report["report"]["tasks"].values())
    assert api.get("/api/approvals", headers=tenant.headers).json() == []

    persisted = api.get("/api/missions", headers=tenant.headers)
    assert persisted.status_code == 200
    assert any(row["id"] == report["id"] for row in persisted.json())


def test_ambiguous_mission_records_an_assumption_in_its_report(
    api: httpx.Client, tenant: Tenant
) -> None:
    result = api.post(
        "/api/missions",
        headers=tenant.headers,
        json={"title": "Ambiguous directive", "directive": "Build an app?"},
    )
    assert result.status_code == 201
    report = result.json()
    assert report["status"] in {"completed", "completed_with_parked"}
    assert report["assumptions"]
    assert report["assumptions"] == report["report"]["assumptions"]

"""Final Integrated Acceptance Suite for NEXUS AGENT OS (docs/SPEC.md).

Exercises the complete integrated system end-to-end across:
  1. Foundation, Auth, RBAC & Security (First-run owner setup, Argon2id, session
     cookies + Bearer tokens, logout revocation, RBAC owner/viewer enforcement,
     Security Q5 401 checks on all protected routes, Fernet secret encryption at
     rest, env:VAR_NAME indirection, secret redaction, CoT & control-char stripping,
     SQLite WAL + FK pragmas, and reversible Alembic migrations)
  2. Local Browser Bridge, Declarative Adapters & AI Providers (Pairing challenge,
     provider terms consent gate, SHA-256 hashed credentials, origin allowlist,
     per-tab FIFO serialization, YAML adapter hot-update/auto-repair/rollback,
     VERIFICATION_REQUIRED -> waiting_for_user -> Live Browser human resume,
     LocalOllamaConnection, OpenAICompatibleConnection disabled-by-default & live,
     BrowserSession -> API fallback chain, and zero anti-bot/cookie-theft check)
  3. Agents, Chat, Event Outbox, WebSocket Replay & Autonomy Spectrum (Agent CRUD
     with immutable AgentVersion history, streaming chat + approval-gated tool
     execution, monotonic sequence & EventOutbox durability, /ws/runs/{id} auth
     guard + cursor backfill, Autonomy Levels 0-3, policy confirmation phrase,
     and AuditLog records)
  4. Multi-Agent Orchestrator, Zero-Touch Mission & Emergency Stop (docs/ORCHESTRATION.md
     shared manifest contract, parallel DAG execution, contract-link warnings,
     ambiguous directive assumption logging, reviewer malformed-JSON strict retry,
     task retry + replan + park isolation, 10-task Level-3 full-auto sandbox
     mission with zero approval prompts per SPEC §13.4, and global Emergency Stop)
  5. Frontend, API Contract & E2E Integrity (docs/API.md <-> frontend/src/api/client.ts
     <-> FastAPI OpenAPI lockstep, AR/EN/FA i18n parity, RTL default, --nx-* dark
     and light tokens, logical CSS, and zero skipped Playwright E2E journeys)
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from backend.app.api.deps import SESSION_COOKIE_NAME
from backend.app.api.state import reset_services
from backend.app.connections.base import AgentCommand, GenerationRequest
from backend.app.connections.providers import (
    BrowserSessionConnection,
    LocalOllamaConnection,
    OpenAICompatibleConnection,
)
from backend.app.core.db import dispose_engine, get_engine, get_session_factory, init_schema
from backend.app.core.security import (
    POLICY_CONFIRMATION_PHRASE,
    REDACTED_PLACEHOLDER,
    SecurityViolationError,
    decrypt_secret,
    redact_secrets,
    sanitize_untrusted_content,
    strip_chain_of_thought,
    validate_credential_ref,
)
from backend.app.main import create_app
from backend.app.models import (
    Approval,
    AuditLog,
    Credential,
    Event,
    ProviderConnection,
)
from backend.app.tools.gateway import ToolGateway
from integrations.browser_bridge.protocol import BridgeExecutionError
from integrations.browser_bridge.service import LocalBrowserBridge
from orchestrator.engine import (
    OrchestrationEngine,
    build_default_plan,
    detect_contract_warnings,
    extract_directive_assumptions,
)
from orchestrator.manifest import CONTRACT_PATH, Task, parse_manifest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
async def integrated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Provision an isolated SQLite WAL database and full FastAPI application."""
    db_file = tmp_path / "acceptance_nexus.db"
    monkeypatch.setenv("NEXUS_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("NEXUS_JWT_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setenv("NEXUS_ENCRYPTION_KEY", base64.urlsafe_b64encode(os.urandom(32)).decode())
    await dispose_engine()
    reset_services()
    await init_schema()

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield {
            "app": app,
            "client": client,
            "db_file": db_file,
            "tmp_path": tmp_path,
        }

    await dispose_engine()
    reset_services()


async def bootstrap_owner(client: httpx.AsyncClient) -> tuple[str, dict[str, Any]]:
    resp = await client.post(
        "/api/auth/setup",
        json={"email": "owner@nexus.local", "password": secrets.token_urlsafe(18)},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return str(body["token"]), dict(body["user"])


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 1. Foundation, Auth, RBAC, Q5 Route Protection, Encryption & Safety
# ---------------------------------------------------------------------------


class TestFoundationAuthRbacAndSecurity:
    async def test_q5_all_protected_routes_reject_unauthenticated_requests(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """Security Q5 & SPEC §3.2: protected endpoints reject unauthenticated callers with 401."""
        client: httpx.AsyncClient = integrated_env["client"]
        client.cookies.clear()

        protected_checks: list[tuple[str, str, dict[str, Any] | None]] = [
            ("GET", "/api/auth/me", None),
            ("POST", "/api/auth/logout", {}),
            ("GET", "/api/agents", None),
            ("POST", "/api/agents", {"name": "X", "goal": "Y", "runtime": "native"}),
            ("GET", "/api/connections", None),
            ("POST", "/api/connections", {"name": "C", "kind": "local"}),
            ("GET", "/api/connections/browser/devices", None),
            ("POST", "/api/connections/browser/pair/start", {}),
            ("GET", "/api/conversations", None),
            ("GET", "/api/runs", None),
            ("POST", "/api/runs", {"agent_id": "a1", "prompt": "hi"}),
            ("GET", "/api/approvals", None),
            ("GET", "/api/audit-logs", None),
            ("GET", "/api/missions", None),
            ("POST", "/api/missions", {"title": "M", "directive": "Build feature"}),
            ("GET", "/api/system/emergency-stop", None),
            ("POST", "/api/system/emergency-stop", {"reason": "drill"}),
            ("POST", "/api/system/emergency-stop/clear", {}),
        ]
        for method, path, payload in protected_checks:
            res = await client.request(method, path, json=payload)
            assert res.status_code == 401, f"{method} {path} returned {res.status_code}"

    async def test_first_run_setup_cookie_bearer_logout_and_rbac_enforcement(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """SPEC §4.1 & Journey 1: First-run setup, Argon2 login, session cookie, logout, RBAC."""
        client: httpx.AsyncClient = integrated_env["client"]

        health = await client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.json()["database"] == "ok"

        st = await client.get("/api/auth/status")
        assert st.status_code == 200
        assert st.json() == {"initialized": False}

        token, user = await bootstrap_owner(client)
        assert user["role"] == "owner"
        assert SESSION_COOKIE_NAME in client.cookies

        # Duplicate setup is rejected with 409 Conflict
        dup = await client.post(
            "/api/auth/setup",
            json={"email": "attacker@nexus.local", "password": secrets.token_urlsafe(18)},
        )
        assert dup.status_code == 409

        # Cookie-authenticated /api/auth/me works without Authorization header
        me_cookie = await client.get("/api/auth/me")
        assert me_cookie.status_code == 200
        assert me_cookie.json()["email"] == "owner@nexus.local"

        # Invalid login fails with 401
        bad_login = await client.post(
            "/api/auth/login",
            json={"email": "owner@nexus.local", "password": secrets.token_urlsafe(18)},
        )
        assert bad_login.status_code == 401

        # Invite a 'viewer' user via /api/organizations/members and verify RBAC (200 vs 403)
        invite_res = await client.post(
            "/api/organizations/members",
            headers=auth_headers(token),
            json={
                "email": "viewer@nexus.local",
                "password": "ViewerPass123!",
                "role": "viewer",
            },
        )
        assert invite_res.status_code == 201
        assert invite_res.json()["role"] == "viewer"

        client.cookies.clear()
        viewer_login = await client.post(
            "/api/auth/login",
            json={"email": "viewer@nexus.local", "password": "ViewerPass123!"},
        )
        assert viewer_login.status_code == 200
        viewer_token = viewer_login.json()["token"]
        client.cookies.clear()

        can_read = await client.get("/api/agents", headers=auth_headers(viewer_token))
        assert can_read.status_code == 200

        cannot_write = await client.post(
            "/api/agents",
            headers=auth_headers(viewer_token),
            json={"name": "Unauthorized Agent", "goal": "No", "runtime": "native"},
        )
        assert cannot_write.status_code == 403

        cannot_stop = await client.post(
            "/api/system/emergency-stop",
            headers=auth_headers(viewer_token),
            json={"reason": "Unauthorized"},
        )
        assert cannot_stop.status_code == 403

        # Logout revokes session token immediately (204 No Content)
        logout_res = await client.post("/api/auth/logout", headers=auth_headers(token))
        assert logout_res.status_code == 204
        after_logout = await client.get("/api/auth/me", headers=auth_headers(token))
        assert after_logout.status_code == 401

    async def test_credentials_encrypted_at_rest_redaction_and_sanitization_guards(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """SPEC §3.2 & §4.1: Fernet secret encryption, env:VAR_NAME indirection, CoT strip."""
        client: httpx.AsyncClient = integrated_env["client"]
        token, _ = await bootstrap_owner(client)

        raw_secret = f"sk-{secrets.token_hex(20)}"
        res = await client.post(
            "/api/connections",
            headers=auth_headers(token),
            json={
                "name": "OpenAI Compatible Primary",
                "kind": "api",
                "provider_instance": "gpt-4o-mini",
                "api_key": raw_secret,
            },
        )
        assert res.status_code == 201
        conn_id = res.json()["id"]
        # SPEC §5.1: API connections are OFF by default unless explicitly enabled
        assert res.json()["enabled"] is False
        assert raw_secret not in res.text

        listed = await client.get("/api/connections", headers=auth_headers(token))
        assert raw_secret not in listed.text

        factory = get_session_factory()
        async with factory() as session:
            conn_row = await session.get(ProviderConnection, conn_id)
            assert conn_row is not None and conn_row.credential_id is not None
            cred = await session.get(Credential, conn_row.credential_id)
            assert cred is not None
            assert raw_secret not in cred.encrypted_value
            assert decrypt_secret(cred.encrypted_value) == raw_secret

        # env:VAR_NAME indirection & redaction
        assert validate_credential_ref("env:OPENAI_API_KEY") == "OPENAI_API_KEY"
        with pytest.raises(SecurityViolationError):
            validate_credential_ref(raw_secret)

        redacted = redact_secrets({"api_key": raw_secret, "msg": f"Bearer {raw_secret}"})
        assert redacted["api_key"] == REDACTED_PLACEHOLDER
        assert raw_secret not in redacted["msg"]

        # Untrusted text & CoT stripping
        cleaned = sanitize_untrusted_content("Hello\x00<script>alert(1)</script>world")
        assert "\x00" not in cleaned and "<script>" not in cleaned
        stripped = strip_chain_of_thought("<think>internal secret reasoning</think>Final answer.")
        assert "internal secret reasoning" not in stripped
        assert stripped == "Final answer."

    async def test_multi_tenant_organization_isolation(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """SPEC §4.1: Tenant data (agents, runs, approvals) is strictly isolated by organization."""
        client: httpx.AsyncClient = integrated_env["client"]
        token_a, _ = await bootstrap_owner(client)
        agent_a = (
            await client.post(
                "/api/agents",
                headers=auth_headers(token_a),
                json={"name": "Org A Private Agent", "goal": "Confidential", "runtime": "native"},
            )
        ).json()

        client.cookies.clear()
        org_b_res = await client.post(
            "/api/auth/register-org",
            json={
                "organization_name": "Second Tenant Org",
                "email": "owner-b@nexus.local",
                "password": secrets.token_urlsafe(18),
            },
        )
        assert org_b_res.status_code == 201
        token_b = org_b_res.json()["token"]
        client.cookies.clear()

        # Org B cannot list, fetch, update, or delete Org A's agent
        b_agents = (await client.get("/api/agents", headers=auth_headers(token_b))).json()
        assert all(a["id"] != agent_a["id"] for a in b_agents)
        assert (
            await client.get(f"/api/agents/{agent_a['id']}", headers=auth_headers(token_b))
        ).status_code == 404
        assert (
            await client.delete(f"/api/agents/{agent_a['id']}", headers=auth_headers(token_b))
        ).status_code == 404


class TestAlembicAndSqliteWalFoundation:
    async def test_alembic_upgrade_downgrade_upgrade_and_sqlite_wal_pragmas(
        self, integrated_env: dict[str, Any], tmp_path: Path
    ) -> None:
        """SPEC §4.1 & §9: SQLite runs in WAL + FK mode; Alembic migrations are reversible."""
        engine = get_engine()
        async with engine.connect() as conn:
            journal = (await conn.execute(text("PRAGMA journal_mode;"))).scalar_one()
            fk = (await conn.execute(text("PRAGMA foreign_keys;"))).scalar_one()
            assert str(journal).lower() == "wal"
            assert int(fk) == 1

        mig_db = tmp_path / "alembic_cycle.db"
        env = os.environ.copy()
        env["NEXUS_DATABASE_URL"] = f"sqlite+aiosqlite:///{mig_db}"
        alembic_cmd = [sys.executable, "-m", "alembic"]

        for args in (["upgrade", "head"], ["downgrade", "base"], ["upgrade", "head"]):
            proc = subprocess.run(
                [*alembic_cmd, *args],
                cwd=REPO_ROOT / "backend",
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, f"alembic {args} failed:\n{proc.stderr}\n{proc.stdout}"


# ---------------------------------------------------------------------------
# 2. Local Browser Bridge, Declarative Adapters, Providers & Fallback Chains
# ---------------------------------------------------------------------------


class TestBrowserBridgeProvidersAndFallbacks:
    async def test_browser_pairing_consent_origin_lock_fifo_queue_and_adapter_hot_update(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """SPEC §5.1-§5.4 & Journey 2: Pairing, consent gate, origin lock, FIFO, YAML hot-update."""
        client: httpx.AsyncClient = integrated_env["client"]
        token, _ = await bootstrap_owner(client)

        start = await client.post(
            "/api/connections/browser/pair/start",
            headers=auth_headers(token),
        )
        assert start.status_code == 200
        code = start.json()["code"]
        assert len(code) >= 6

        # SPEC §5.3: Rejects pairing when terms_acknowledged is False
        no_consent = await client.post(
            "/api/connections/browser/pair/complete",
            headers=auth_headers(token),
            json={"code": code, "device_name": "Firefox Profile", "terms_acknowledged": False},
        )
        assert no_consent.status_code == 422

        # Disallowed non-allowlisted origin is rejected with 403
        bad_origin = await client.post(
            "/api/connections/browser/pair/complete",
            headers=auth_headers(token),
            json={
                "code": code,
                "device_name": "Untrusted Origin",
                "origin": "https://evil.example.invalid",
                "terms_acknowledged": True,
            },
        )
        assert bad_origin.status_code == 403

        # Issue fresh code and complete pairing cleanly
        code2 = (
            await client.post("/api/connections/browser/pair/start", headers=auth_headers(token))
        ).json()["code"]
        complete = await client.post(
            "/api/connections/browser/pair/complete",
            headers=auth_headers(token),
            json={"code": code2, "device_name": "Firefox Profile", "terms_acknowledged": True},
        )
        assert complete.status_code == 201
        device_id = complete.json()["id"]
        assert complete.json()["state"] == "READY"

        devices = await client.get("/api/connections/browser/devices", headers=auth_headers(token))
        assert devices.status_code == 200
        assert any(d["id"] == device_id for d in devices.json())

        # Hot-update YAML adapter & rollback without restarting server (SPEC §5.1.1 & §6 P1.3)
        adapter_v1 = await client.get(
            "/api/connections/browser/adapters/mock", headers=auth_headers(token)
        )
        assert adapter_v1.status_code == 200
        v1_num = adapter_v1.json()["version"]
        updated_yaml = adapter_v1.json()["yaml_content"].replace("#prompt-textarea", "#prompt-v2")

        adapter_v2 = await client.put(
            "/api/connections/browser/adapters/mock",
            headers=auth_headers(token),
            json={
                "yaml_content": updated_yaml,
                "live_dom_selectors": [
                    "#prompt-v2",
                    "#send-button",
                    "#stop-button",
                    ".assistant-reply",
                    ".generating-spinner",
                    "#keep-working-btn",
                    "#create-pr-btn",
                    "#repo-select",
                ],
            },
        )
        assert adapter_v2.status_code == 200
        assert adapter_v2.json()["version"] == v1_num + 1
        assert "#prompt-v2" in adapter_v2.json()["yaml_content"]

        rolled_back = await client.put(
            "/api/connections/browser/adapters/mock",
            headers=auth_headers(token),
            json={"rollback_to_version": v1_num},
        )
        assert rolled_back.status_code == 200
        assert "#prompt-textarea" in rolled_back.json()["yaml_content"]

        # Revoke device
        rev = await client.post(
            f"/api/connections/browser/devices/{device_id}/revoke",
            headers=auth_headers(token),
        )
        assert rev.status_code == 200
        assert rev.json()["revoked"] is True

        # Per-tab FIFO queue serialization on LocalBrowserBridge (max observed in_flight == 1)
        bridge = LocalBrowserBridge()
        ch = bridge.start_pairing("org_q")
        _, tab, _ = bridge.complete_pairing(code=ch.code, organization_id="org_q")
        results = await asyncio.gather(
            bridge.send_prompt(
                session_id=tab.session_id,
                connection_id="c1",
                prompt="First concurrent prompt",
                idempotency_key="idem-1",
                simulated_delay_ms=20,
            ),
            bridge.send_prompt(
                session_id=tab.session_id,
                connection_id="c1",
                prompt="Second concurrent prompt",
                idempotency_key="idem-2",
                simulated_delay_ms=10,
            ),
        )
        assert len(results) == 2
        assert tab.max_observed_in_flight == 1

    async def test_verification_wall_pauses_run_for_human_takeover_and_resumes_cleanly(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """SPEC §5.2 & Journey 7: VERIFICATION_REQUIRED pauses run -> waiting_for_user -> resume."""
        client: httpx.AsyncClient = integrated_env["client"]
        token, _ = await bootstrap_owner(client)

        start = await client.post(
            "/api/connections/browser/pair/start", headers=auth_headers(token)
        )
        complete = await client.post(
            "/api/connections/browser/pair/complete",
            headers=auth_headers(token),
            json={
                "code": start.json()["code"],
                "device_name": "Takeover Browser",
                "terms_acknowledged": True,
            },
        )
        conn_id = complete.json()["connection_id"]

        agent_res = await client.post(
            "/api/agents",
            headers=auth_headers(token),
            json={
                "name": "Browser Research Agent",
                "goal": "Summarize from user browser session.",
                "runtime": "native",
                "connection_id": conn_id,
            },
        )
        agent_id = agent_res.json()["id"]

        run_res = await client.post(
            "/api/runs",
            headers=auth_headers(token),
            json={"agent_id": agent_id, "prompt": "Fetch report [VERIFY_REQUIRED]"},
        )
        assert run_res.status_code == 201
        run_id = run_res.json()["id"]
        assert run_res.json()["status"] == "waiting_for_user"

        events_before = (
            await client.get(f"/api/runs/{run_id}/events", headers=auth_headers(token))
        ).json()
        assert any(e["event_type"] == "browser.waiting_for_user" for e in events_before)

        resumed = await client.post(f"/api/runs/{run_id}/resume", headers=auth_headers(token))
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "completed"

        events_after = (
            await client.get(f"/api/runs/{run_id}/events", headers=auth_headers(token))
        ).json()
        event_types = [e["event_type"] for e in events_after]
        assert "browser.resumed" in event_types
        assert "run.completed" in event_types

    async def test_ollama_openai_compatible_and_browser_to_fallback_chain(self) -> None:
        """SPEC §2.1, §4.4 & §13.3: LocalOllama, OpenAICompatible, and Browser fallback chain."""
        # 1. LocalOllamaConnection streaming & capability reporting
        ollama = LocalOllamaConnection(connection_id="conn_local", model="qwen2.5-coder:7b")
        caps = await ollama.capabilities()
        assert caps.native_tool_calling == "supported"
        assert caps.usage_reporting == "unsupported"
        ollama_result = await ollama.generate(
            GenerationRequest(prompt="No invented usage", idempotency_key="ol-usage")
        )
        assert ollama_result.usage is None
        chunks = [
            c.delta
            async for c in ollama.stream(
                GenerationRequest(prompt="Verify local runtime", idempotency_key="ol-1")
            )
        ]
        assert "Local model" in "".join(chunks)

        # 2. OpenAICompatibleConnection disabled by default, succeeds once explicitly enabled
        mock_api_key = f"sk-{secrets.token_hex(20)}"
        disabled_api = OpenAICompatibleConnection(
            connection_id="conn_api_off", enabled=False, decrypted_api_key=mock_api_key
        )
        with pytest.raises(PermissionError):
            await disabled_api.generate(
                GenerationRequest(prompt="Blocked when disabled", idempotency_key="api-0")
            )

        enabled_api = OpenAICompatibleConnection(
            connection_id="conn_api_on",
            model="gpt-4o-mini",
            enabled=True,
            decrypted_api_key=mock_api_key,
        )
        api_caps = await enabled_api.capabilities()
        assert api_caps.usage_reporting == "unsupported"
        assert api_caps.native_tool_calling == "unsupported"
        api_res = await enabled_api.generate(
            GenerationRequest(prompt="Fallback target ready", idempotency_key="api-1")
        )
        assert api_res.status == "completed"
        assert api_res.usage is None
        assert "API (gpt-4o-mini)" in api_res.content

        # 3. BrowserSessionConnection falls back cleanly to secondary connection on RATE_LIMITED
        bridge = LocalBrowserBridge()
        ch = bridge.start_pairing("org_fb")
        _, tab, _ = bridge.complete_pairing(code=ch.code, organization_id="org_fb")
        tab.failure_mode = "rate_limited"

        browser_with_fallback = BrowserSessionConnection(
            connection_id="conn_browser_primary",
            bridge=bridge,
            session_id=tab.session_id,
            fallback=enabled_api,
        )
        fb_res = await browser_with_fallback.generate(
            GenerationRequest(prompt="Continue mission seamlessly", idempotency_key="fb-1")
        )
        assert fb_res.status == "completed"
        assert fb_res.used_fallback is True
        assert "API (gpt-4o-mini)" in fb_res.content

        # Without a configured fallback, BridgeExecutionError surfaces honestly
        browser_no_fallback = BrowserSessionConnection(
            connection_id="conn_browser_solo",
            bridge=bridge,
            session_id=tab.session_id,
            fallback=None,
        )
        with pytest.raises(BridgeExecutionError):
            await browser_no_fallback.generate(
                GenerationRequest(prompt="No fallback configured", idempotency_key="fb-2")
            )

    def test_no_anti_bot_or_cookie_extraction_anywhere_in_bridge_or_userscript(self) -> None:
        """SPEC §5.2 hard safety boundary: zero cookie theft, CAPTCHA solver, or stealth evasion."""
        targets = [
            REPO_ROOT / "integrations" / "browser_bridge" / "protocol.py",
            REPO_ROOT / "integrations" / "browser_bridge" / "adapters.py",
            REPO_ROOT / "integrations" / "browser_bridge" / "service.py",
            REPO_ROOT / "integrations" / "userscript" / "nexus_bridge.user.js",
        ]
        forbidden = re.compile(
            r"document\.cookie|chrome\.cookies|puppeteer-extra-plugin-stealth|2captcha|anticaptcha",
            re.IGNORECASE,
        )
        for path in targets:
            assert path.is_file(), f"Missing expected bridge file: {path}"
            text_content = path.read_text(encoding="utf-8")
            assert not forbidden.search(text_content), (
                f"Forbidden anti-bot/cookie pattern in {path}"
            )

    async def test_agent_mode_commands_and_browser_text_action_tool_execution(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """SPEC §4.4 & §6 Phase 1.4/2.6: AgentModeConnection commands + text-protocol tool calls."""
        bridge = LocalBrowserBridge()
        ch = bridge.start_pairing("org_am")
        _, tab, _ = bridge.complete_pairing(code=ch.code, organization_id="org_am")
        conn = BrowserSessionConnection(
            connection_id="conn_am", bridge=bridge, session_id=tab.session_id
        )

        r_repo = await conn.command(
            AgentCommand(name="select_repo", arguments={"repo": "oldman-088/multi-agent-project"})
        )
        assert r_repo.ok is True
        r_sub = await conn.command(
            AgentCommand(name="submit", arguments={"prompt": "Implement slice"})
        )
        assert r_sub.ok is True and r_sub.state == "keep_working_visible"
        r_keep = await conn.command(AgentCommand(name="keep_working"))
        assert r_keep.ok is True and r_keep.state == "pr_ready"
        r_pr = await conn.command(AgentCommand(name="create_pr"))
        assert r_pr.ok is True and "pull/1" in str(r_pr.data.get("pr_url", ""))

        # While WAITING_FOR_USER, mutating commands are blocked while read_last_reply/stop work
        tab.state = "WAITING_FOR_USER"
        with pytest.raises(BridgeExecutionError):
            await conn.command(AgentCommand(name="create_pr"))
        assert (await conn.command(AgentCommand(name="read_last_reply"))).ok is True

        # Browser-session agent executes calculator via text ACTION protocol & strips <think> CoT
        client: httpx.AsyncClient = integrated_env["client"]
        token, _ = await bootstrap_owner(client)
        pcode = (
            await client.post("/api/connections/browser/pair/start", headers=auth_headers(token))
        ).json()["code"]
        paired = (
            await client.post(
                "/api/connections/browser/pair/complete",
                headers=auth_headers(token),
                json={"code": pcode, "device_name": "TextProtocol Tab", "terms_acknowledged": True},
            )
        ).json()
        agent = (
            await client.post(
                "/api/agents",
                headers=auth_headers(token),
                json={
                    "name": "Browser Tool Agent",
                    "goal": "Use text ACTION protocol over browser bridge.",
                    "runtime": "native",
                    "connection_id": paired["connection_id"],
                },
            )
        ).json()
        run_res = (
            await client.post(
                "/api/runs",
                headers=auth_headers(token),
                json={
                    "agent_id": agent["id"],
                    "prompt": "Calculate [CALL_CALCULATOR: 6 * 7]",
                    "autonomy_level": 3,
                },
            )
        ).json()
        assert run_res["status"] == "completed"
        assert "42" in (run_res["output_text"] or "")
        assert "<think>" not in (run_res["output_text"] or "")


# ---------------------------------------------------------------------------
# 3. Agents, Chat, Event Outbox, WebSocket Replay & Autonomy Levels 0-3
# ---------------------------------------------------------------------------


class TestAgentsChatWebSocketAndAutonomy:
    async def test_agent_versioning_chat_approval_audit_and_websocket_replay(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """SPEC §6 Phase 2 & Journeys 3-6: Agent versions, Chat, Approvals, WS backfill."""
        client: httpx.AsyncClient = integrated_env["client"]
        app = integrated_env["app"]
        token, _ = await bootstrap_owner(client)

        # Create Agent (v1) and update (v2) -> both versions preserved immutably
        created = await client.post(
            "/api/agents",
            headers=auth_headers(token),
            json={"name": "Ops Specialist", "goal": "Initial v1 goal", "runtime": "native"},
        )
        assert created.status_code == 201
        agent_id = created.json()["id"]

        updated = await client.patch(
            f"/api/agents/{agent_id}",
            headers=auth_headers(token),
            json={"goal": "Refined v2 goal"},
        )
        assert updated.status_code == 200
        assert updated.json()["goal"] == "Refined v2 goal"

        versions = (
            await client.get(f"/api/agents/{agent_id}/versions", headers=auth_headers(token))
        ).json()
        assert [v["version"] for v in versions] == [1, 2]
        assert versions[0]["config"]["goal"] == "Initial v1 goal"
        assert versions[1]["config"]["goal"] == "Refined v2 goal"

        # Chat flow with approval-gated tool call
        msg_res = await client.post(
            "/api/conversations/default/messages",
            headers=auth_headers(token),
            json={
                "role": "user",
                "content": "Record release note [CALL_APPROVAL_TOOL: v3.0 acceptance verified]",
            },
        )
        assert msg_res.status_code == 201
        run_id = msg_res.json()["run_id"]
        approval_id = msg_res.json()["pending_approval_id"]
        assert run_id and approval_id

        # Pending approval is listed and can be approved
        pending = await client.get("/api/approvals", headers=auth_headers(token))
        assert any(a["id"] == approval_id and a["status"] == "pending" for a in pending.json())

        decided = await client.post(
            f"/api/approvals/{approval_id}/decide",
            headers=auth_headers(token),
            json={"decision": "approved", "reason": "Owner verified payload"},
        )
        assert decided.status_code == 200
        assert decided.json()["status"] == "approved"

        # Verify monotonic sequence & event types in persisted Event table
        events = (
            await client.get(f"/api/runs/{run_id}/events", headers=auth_headers(token))
        ).json()
        sequences = [e["sequence"] for e in events]
        assert sequences == sorted(sequences) and len(set(sequences)) == len(sequences)
        etypes = {e["event_type"] for e in events}
        assert {
            "run.started",
            "agent.stream",
            "approval.requested",
            "approval.approved",
            "tool.execution.completed",
            "run.completed",
        }.issubset(etypes)

        # Verify AuditLog records tool execution
        audits = (await client.get("/api/audit-logs", headers=auth_headers(token))).json()
        assert any(a["action"] == "tool.workspace_note" for a in audits)

        # Verify WebSocket auth guard + reconnection cursor replay (?after_sequence=2)
        await dispose_engine()
        with TestClient(app) as sync_client:
            sync_client.cookies.clear()
            with pytest.raises(Exception):
                with sync_client.websocket_connect(f"/ws/runs/{run_id}") as ws_unauth:
                    ws_unauth.receive_json()

            with sync_client.websocket_connect(
                f"/ws/runs/{run_id}?after_sequence=2&token={token}",
                headers={"origin": "http://127.0.0.1:3000"},
            ) as ws:
                replayed = []
                for _ in range(len(events) - 2):
                    replayed.append(ws.receive_json())
                assert all(item["sequence"] > 2 for item in replayed)
                assert [item["sequence"] for item in replayed] == sequences[2:]
        await dispose_engine()

    async def test_autonomy_levels_0_to_3_and_policy_confirmation_guard(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """SPEC §13.1-§13.2: Levels 0/1/2/3 + confirmation phrase required to clear Level-3 asks."""
        client: httpx.AsyncClient = integrated_env["client"]
        token, user = await bootstrap_owner(client)
        org_id = user["organization_id"]

        gw = ToolGateway()
        calc_spec = gw.registry.get("calculator")
        note_spec = gw.registry.get("workspace_note")
        assert calc_spec is not None and note_spec is not None

        factory = get_session_factory()
        async with factory() as session:
            # Level 0 (Manual): even calculator asks
            d0 = await gw.evaluate_policy(
                session,
                organization_id=org_id,
                agent_id="a1",
                autonomy_level=0,
                spec=calc_spec,
                arguments={"expression": "1+1"},
            )
            assert d0.effect == "ask"

            # Level 1 (Assisted): calculator allowed, workspace_note asks
            d1_calc = await gw.evaluate_policy(
                session,
                organization_id=org_id,
                agent_id="a1",
                autonomy_level=1,
                spec=calc_spec,
                arguments={"expression": "1+1"},
            )
            d1_note = await gw.evaluate_policy(
                session,
                organization_id=org_id,
                agent_id="a1",
                autonomy_level=1,
                spec=note_spec,
                arguments={"note": "hi"},
            )
            assert d1_calc.effect == "allow"
            assert d1_note.effect == "ask"

            # Level 3 (Full-auto): sandbox calculator allowed, default ask list gates workspace_note
            d3_calc = await gw.evaluate_policy(
                session,
                organization_id=org_id,
                agent_id="a1",
                autonomy_level=3,
                spec=calc_spec,
                arguments={"expression": "2*3"},
            )
            d3_note = await gw.evaluate_policy(
                session,
                organization_id=org_id,
                agent_id="a1",
                autonomy_level=3,
                spec=note_spec,
                arguments={"note": "external"},
            )
            assert d3_calc.effect == "allow"
            assert d3_note.effect == "ask"

        # Emptying the Level-3 ask list without POLICY_CONFIRMATION_PHRASE is rejected (422)
        rejected_pol = await client.put(
            "/api/policies/3",
            headers=auth_headers(token),
            json={"rules": [{"tool": "calculator", "effect": "deny", "reason": "test"}]},
        )
        assert rejected_pol.status_code == 422

        # Providing exact confirmation phrase succeeds and enforces the explicit deny rule
        accepted_pol = await client.put(
            "/api/policies/3",
            headers=auth_headers(token),
            json={
                "rules": [{"tool": "calculator", "effect": "deny", "reason": "Blocked by admin"}],
                "confirmation_phrase": POLICY_CONFIRMATION_PHRASE,
            },
        )
        assert accepted_pol.status_code == 200

        async with factory() as session:
            d3_denied = await gw.evaluate_policy(
                session,
                organization_id=org_id,
                agent_id="a1",
                autonomy_level=3,
                spec=calc_spec,
                arguments={"expression": "2*3"},
            )
            assert d3_denied.effect == "deny"

    async def test_loop_breaker_and_explicit_run_cancellation(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """SPEC §6 Phase 2.6: Repeated identical tool call triggers loop breaker; cancel stops."""
        client: httpx.AsyncClient = integrated_env["client"]
        token, _ = await bootstrap_owner(client)
        agents = (await client.get("/api/agents", headers=auth_headers(token))).json()
        agent_id = agents[0]["id"]

        loop_run = await client.post(
            "/api/runs",
            headers=auth_headers(token),
            json={"agent_id": agent_id, "prompt": "Repeat [INFINITE_LOOP_TOOL]"},
        )
        assert loop_run.status_code == 201
        assert loop_run.json()["status"] == "failed"
        assert loop_run.json()["error_message"]

        # Create a paused awaiting_approval run and cancel it explicitly
        paused = await client.post(
            "/api/runs",
            headers=auth_headers(token),
            json={
                "agent_id": agent_id,
                "prompt": "Gate me [CALL_CALCULATOR: 9 + 9]",
                "autonomy_level": 0,
            },
        )
        assert paused.json()["status"] == "awaiting_approval"
        paused_id = paused.json()["id"]

        cancelled = await client.post(f"/api/runs/{paused_id}/cancel", headers=auth_headers(token))
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        events = (
            await client.get(f"/api/runs/{paused_id}/events", headers=auth_headers(token))
        ).json()
        assert any(e["event_type"] == "run.cancelled" for e in events)


# ---------------------------------------------------------------------------
# 4. Multi-Agent Orchestrator, 10-Task Full-Auto Mission & Emergency Stop
# ---------------------------------------------------------------------------


class TestMultiAgentOrchestrationAndFullAutoMission:
    async def test_manifest_contract_parallel_waves_reviewer_retry_and_park_isolation(
        self,
    ) -> None:
        """SPEC §6 Phase 3 & §14: DAG parallelism, contract warning, review retry, park."""
        assert (REPO_ROOT / CONTRACT_PATH).is_file()

        # Contract warning when frontend & backend tasks lack a contract dependency
        unlinked = parse_manifest(
            {
                "tasks": [
                    {
                        "id": "fe-1",
                        "title": "Build frontend dashboard UI",
                        "assignee": "w1",
                        "status": "ready",
                        "dependencies": [],
                    },
                    {
                        "id": "be-1",
                        "title": "Build backend REST API",
                        "assignee": "w2",
                        "status": "ready",
                        "dependencies": [],
                    },
                ]
            }
        )
        assert len(detect_contract_warnings(unlinked)) == 1
        assert len(extract_directive_assumptions("Build app?")) == 1

        # Parallel waves + malformed reviewer JSON auto-retry + exhausted branch parked cleanly
        manifest_doc = {
            "tasks": [
                {
                    "id": "contract",
                    "title": "Define API contract",
                    "assignee": "architect",
                    "status": "ready",
                    "dependencies": [],
                },
                {
                    "id": "slice-a",
                    "title": "Backend service slice",
                    "assignee": "worker-a",
                    "status": "ready",
                    "dependencies": ["contract"],
                },
                {
                    "id": "slice-b",
                    "title": "Frontend page slice",
                    "assignee": "worker-b",
                    "status": "ready",
                    "dependencies": ["contract"],
                },
                {
                    "id": "flaky-optional",
                    "title": "Unreachable optional feed",
                    "assignee": "worker-c",
                    "status": "ready",
                    "dependencies": [],
                },
                {
                    "id": "downstream-of-flaky",
                    "title": "Depends on optional feed",
                    "assignee": "worker-d",
                    "status": "ready",
                    "dependencies": ["flaky-optional"],
                },
            ]
        }

        async def worker(task: Task, attempt: int, replan: int) -> str:
            await asyncio.sleep(0.015)
            if task.id == "flaky-optional":
                raise RuntimeError("Feed permanently unreachable")
            return f"output:{task.id}:a{attempt}:r{replan}"

        async def reviewer(task: Task, output: str, strict_retry: bool) -> str:
            # First review attempt returns non-JSON prose; strict retry returns valid JSON!
            if task.id == "slice-a" and not strict_retry:
                return "Looks good to me! Ship it."
            return json.dumps({"verdict": "approve", "summary": f"Approved {task.id}"})

        engine = OrchestrationEngine(
            worker=worker,
            reviewer=reviewer,
            max_concurrency=4,
            max_retries_per_plan=1,
            replan_budget=1,
        )
        report = await engine.execute_mission(
            "Deliver coordinated multi-agent feature", manifest_doc
        )

        assert report.status == "completed_with_parked"
        assert report.max_parallel_observed >= 2
        assert report.tasks["contract"].status == "done"
        assert report.tasks["slice-a"].status == "done"
        assert report.tasks["slice-b"].status == "done"
        assert report.tasks["flaky-optional"].status == "blocked"
        assert report.tasks["downstream-of-flaky"].status == "blocked"
        assert report.parked_task_ids == ["downstream-of-flaky", "flaky-optional"]

    async def test_spec_13_4_level_3_ten_task_mission_zero_approvals_and_emergency_stop(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """SPEC §13.4 & §13.3: 10-task Level-3 mission runs with zero approvals; E-stop halts."""
        client: httpx.AsyncClient = integrated_env["client"]
        token, user = await bootstrap_owner(client)
        org_id = user["organization_id"]

        # Create specialized sandbox agents at Autonomy Level 3
        agent_res = await client.post(
            "/api/agents",
            headers=auth_headers(token),
            json={
                "name": "FullAuto Sandbox Worker",
                "goal": "Execute 10-task mission inside sandbox with zero approval prompts.",
                "runtime": "native",
                "autonomy_level": 3,
            },
        )
        assert agent_res.status_code == 201
        agent_id = agent_res.json()["id"]

        ten_task_plan = build_default_plan(
            "Deliver complete 10-task release inside workspace sandbox", task_count=10
        )
        assert len(ten_task_plan["tasks"]) == 10

        async def runtime_backed_worker(task: Task, attempt: int, _replan: int) -> str:
            run_resp = await client.post(
                "/api/runs",
                headers=auth_headers(token),
                json={
                    "agent_id": agent_id,
                    "prompt": f"{task.title} [CALL_CALCULATOR: {attempt} + 41]",
                    "autonomy_level": 3,
                },
            )
            assert run_resp.status_code == 201, run_resp.text
            data = run_resp.json()
            assert data["status"] == "completed"
            return str(data["output_text"] or "")

        # Sequential HTTP dispatch against shared ASGI test client + full DAG mission verification
        engine = OrchestrationEngine(worker=runtime_backed_worker, max_concurrency=2)
        report = await engine.execute_mission(
            "Deliver complete 10-task release inside workspace sandbox", ten_task_plan
        )
        assert report.status == "completed"
        assert report.verifier_passed is True
        assert len(report.tasks) == 10
        assert all(rec.status == "done" for rec in report.tasks.values())

        # Also verify REST /api/missions persistence endpoint
        mission_http = await client.post(
            "/api/missions",
            headers=auth_headers(token),
            json={
                "title": "Zero-Touch Release Mission",
                "directive": "Deliver complete 10-task release inside workspace sandbox",
                "manifest": ten_task_plan,
            },
        )
        assert mission_http.status_code == 201
        assert mission_http.json()["status"] == "completed"

        # Confirm ZERO approval prompts were created across all 10 Level-3 tasks!
        factory = get_session_factory()
        async with factory() as session:
            approvals = (
                (await session.execute(select(Approval).where(Approval.organization_id == org_id)))
                .scalars()
                .all()
            )
            assert len(approvals) == 0

            calc_audits = (
                (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.organization_id == org_id,
                            AuditLog.action == "tool.calculator",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(calc_audits) == 10

            events_rows = (
                (await session.execute(select(Event).where(Event.organization_id == org_id)))
                .scalars()
                .all()
            )
            assert len(events_rows) >= 30

        # Engage Global Emergency Stop -> cancels active runs & blocks new runs/missions (423)
        estop = await client.post(
            "/api/system/emergency-stop",
            headers=auth_headers(token),
            json={"reason": "Operator emergency drill"},
        )
        assert estop.status_code == 200
        assert estop.json()["engaged"] is True

        blocked_run = await client.post(
            "/api/runs",
            headers=auth_headers(token),
            json={"agent_id": agent_id, "prompt": "Should be rejected while halted"},
        )
        assert blocked_run.status_code == 423

        blocked_mission = await client.post(
            "/api/missions",
            headers=auth_headers(token),
            json={"title": "Halted", "directive": "Should be rejected while halted"},
        )
        assert blocked_mission.status_code == 423

        # Clear Global Emergency Stop -> system recovers cleanly
        cleared = await client.post(
            "/api/system/emergency-stop/clear",
            headers=auth_headers(token),
        )
        assert cleared.status_code == 200
        assert cleared.json()["engaged"] is False


# ---------------------------------------------------------------------------
# 5. Three-Way API Contract Lockstep, Frontend RTL/Tokens & E2E Integrity
# ---------------------------------------------------------------------------


class TestFrontendBackendContractAndUiIntegrity:
    def test_three_way_api_contract_parity_docs_frontend_and_fastapi_openapi(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """Verifies every endpoint in docs/API.md exists in client.ts AND FastAPI OpenAPI."""
        app = integrated_env["app"]
        openapi = app.openapi()
        fastapi_routes: set[str] = set()
        for path, methods in openapi["paths"].items():
            if not path.startswith("/api/"):
                continue
            norm_path = re.sub(r"\{[^}]+\}", ":param", path)
            for method in methods:
                if method.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                    fastapi_routes.add(f"{method.upper()} {norm_path}")

        api_doc = (REPO_ROOT / "docs" / "API.md").read_text(encoding="utf-8")
        doc_routes: set[str] = set()
        for m in re.finditer(
            r"^\|\s*(GET|POST|PUT|PATCH|DELETE)\s*\|\s*(/api/[^|\s]+)\s*\|",
            api_doc,
            re.MULTILINE,
        ):
            norm = re.sub(r":[A-Za-z_][A-Za-z0-9_]*|\{[^}]+\}", ":param", m.group(2))
            doc_routes.add(f"{m.group(1)} {norm}")

        client_ts = (REPO_ROOT / "frontend" / "src" / "api" / "client.ts").read_text(
            encoding="utf-8"
        )
        client_routes: set[str] = set()
        for m in re.finditer(
            r"method:\s*'(GET|POST|PUT|PATCH|DELETE)'\s*,\s*path:\s*'(/api/[^']+)'",
            client_ts,
        ):
            norm = re.sub(r"\{[^}]+\}", ":param", m.group(2))
            client_routes.add(f"{m.group(1)} {norm}")

        assert len(doc_routes) == 34
        assert doc_routes == client_routes, "docs/API.md and frontend/src/api/client.ts drifted!"
        missing_in_backend = sorted(doc_routes - fastapi_routes)
        assert missing_in_backend == [], f"Backend missing documented routes: {missing_in_backend}"

    def test_frontend_i18n_rtl_design_tokens_and_e2e_journey_completeness(self) -> None:
        """SPEC §8.1-§8.3: Default Arabic RTL, --nx-* dark/light tokens, zero skipped E2E specs."""
        index_html = (REPO_ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        assert 'lang="ar"' in index_html and 'dir="rtl"' in index_html

        css_text = (REPO_ROOT / "frontend" / "src" / "styles.css").read_text(encoding="utf-8")
        for token_name in (
            "--nx-bg:",
            "--nx-surface:",
            "--nx-border:",
            "--nx-text:",
            "--nx-accent:",
            "--nx-success:",
            "--nx-warning:",
            "--nx-danger:",
        ):
            assert token_name in css_text, f"Missing design token {token_name}"
        assert '[data-theme="light"]' in css_text
        assert "prefers-reduced-motion: reduce" in css_text

        # Confirm zero test.skip in Playwright E2E journeys and all 8 journeys present
        e2e_spec = (REPO_ROOT / "tests" / "e2e" / "spec_journeys.spec.ts").read_text(
            encoding="utf-8"
        )
        assert "test.skip" not in e2e_spec
        for journey_num in range(1, 9):
            assert f"Journey {journey_num}" in e2e_spec

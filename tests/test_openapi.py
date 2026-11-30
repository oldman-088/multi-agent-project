"""OpenAPI contract tests.

Verifies that the committed ``backend/openapi.json`` is generated from the
live FastAPI app and stays in sync with the current code, and that the
contract exposes no live secret values.
"""

from __future__ import annotations

import json
from pathlib import Path

from backend.app.main import app

ROOT = Path(__file__).resolve().parents[1]
COMMITTED = ROOT / "backend" / "openapi.json"


def _app_spec() -> dict:
    return app.openapi()


def test_exported_openapi_matches_live_app() -> None:
    """The committed contract must equal what the running app produces.

    Any route/schema change that isn't reflected in ``backend/openapi.json``
    fails this test, so the contract can never drift silently.
    """
    committed = json.loads(COMMITTED.read_text(encoding="utf-8"))
    live = _app_spec()
    assert committed == live, (
        "backend/openapi.json is out of sync with backend/app/main.py; "
        "re-run scripts/export_openapi.py and commit the result"
    )


def test_openapi_has_paths_and_info() -> None:
    spec = _app_spec()
    assert spec["info"]["title"] == "NEXUS AGENT OS"
    assert spec["info"]["version"] == "0.1.0"
    assert isinstance(spec.get("paths"), dict) and len(spec["paths"]) > 0


def test_openapi_contract_contains_no_live_secrets() -> None:
    """No development-default secret material may leak into the OpenAPI contract."""
    payload = json.dumps(_app_spec(), ensure_ascii=False).lower()
    for token in ("nexus-local-dev-ephemeral-jwt-key", "nexus-local-dev-ephemeral-encryption-seed"):
        assert token not in payload

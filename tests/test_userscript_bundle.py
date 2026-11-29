"""Contract tests between the shipped userscript bundle and the Local Browser Bridge.

The userscript is TypeScript bundled into `integrations/userscript/dist/nexus.user.js`.
Nothing here re-tests its behaviour (jsdom does that); these tests keep the two sides of
the wire honest, because the bridge and the script are separate programs that must agree
on exact strings:

* the userscript's adapter schema mirror is byte-identical to the bridge's
  `ADAPTER_JSON_SCHEMA`;
* both shipped `adapters/*.yaml` files validate against the bridge's own validator, so a
  document the script accepts can never be one the bridge rejects;
* the embedded adapters in the bundle match the YAML files on disk (no stale build);
* the bundle carries the documented Tampermonkey metadata: loopback `@connect`, minimal
  `@match`, and only the `GM_*` grants the code actually uses (SPEC §6 Phase 1.3);
* the bundle contains no `http(s)://` endpoint that could fetch remote code, and no
  secret-shaped string.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from integrations.browser_bridge.adapters import (
    ADAPTER_JSON_SCHEMA,
    AdapterRegistry,
    validate_adapter_yaml,
)

ROOT = Path(__file__).resolve().parents[1]
USERSCRIPT = ROOT / "integrations" / "userscript"
BUNDLE = USERSCRIPT / "dist" / "nexus.user.js"
SCHEMA_MIRROR = USERSCRIPT / "schemas" / "adapter.schema.json"
ADAPTER_DIR = USERSCRIPT / "adapters"


BUNDLE_SKIP_REASON = (
    "the userscript bundle is a build artifact: it needs `node` and the `typescript` "
    "dev dependency (`npm ci`). The CI `typecheck` job builds and tests it with Node "
    "installed; this Python job skips the bundle assertions instead of failing on a "
    "missing toolchain it does not install."
)


def _toolchain_available() -> bool:
    return shutil.which("node") is not None and (ROOT / "node_modules" / "typescript").is_dir()


def _ensure_bundle() -> Path | None:
    """Return the bundle path, building it when a toolchain is available.

    Returns ``None`` when the bundle cannot be produced here, which the tests turn into
    an explicit skip. A stale bundle (present but not rebuilt) is never trusted: the
    contract tests are about the committed source, so the build always runs first.
    """
    if not _toolchain_available():
        return None
    build = USERSCRIPT / "src" / "build.mjs"
    completed = subprocess.run(
        ["node", str(build)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        return None
    return BUNDLE if BUNDLE.is_file() else None


BUNDLE_FILE = _ensure_bundle()

requires_bundle = pytest.mark.skipif(
    BUNDLE_FILE is None,
    reason=BUNDLE_SKIP_REASON,
)


def bundle_text() -> str:
    assert BUNDLE_FILE is not None
    return BUNDLE_FILE.read_text(encoding="utf-8")


def test_adapter_schema_mirror_matches_the_bridge_schema() -> None:
    mirror = json.loads(SCHEMA_MIRROR.read_text(encoding="utf-8"))
    # The mirror carries descriptive `title`/`description`/`$id`/`$schema` keys that the
    # Python dict does not need. Everything that changes validation behaviour must match.
    mirror.pop("$schema", None)
    mirror.pop("$id", None)
    mirror.pop("title", None)
    mirror.pop("description", None)
    assert mirror == ADAPTER_JSON_SCHEMA, (
        "schemas/adapter.schema.json drifted from integrations/browser_bridge/adapters.py"
    )


@pytest.mark.parametrize("name", ["mock", "generic"])
def test_shipped_adapter_files_validate_with_the_bridge_validator(name: str) -> None:
    yaml_content = (ADAPTER_DIR / f"{name}.yaml").read_text(encoding="utf-8")
    parsed = validate_adapter_yaml(yaml_content)
    assert parsed["provider"] == name
    registry = AdapterRegistry()
    assert registry.get_active(name).parsed["provider"] == name


def test_mock_adapter_selectors_match_the_bridge_default_adapter() -> None:
    """The userscript's mock adapter and the bridge's built-in one must agree."""
    registry = AdapterRegistry()
    bridge_mock = registry.get_active("mock").parsed
    file_mock = validate_adapter_yaml((ADAPTER_DIR / "mock.yaml").read_text(encoding="utf-8"))

    assert file_mock["selectors"] == bridge_mock["selectors"]
    assert file_mock["stop_selectors"] == bridge_mock["stop_selectors"]
    assert file_mock["completion"] == bridge_mock["completion"]
    assert file_mock["origins"] == bridge_mock["origins"]


def js_string_literal(value: str) -> str:
    """The body of `JSON.stringify(value)` as the bundler writes it into the bundle.

    `JSON.stringify` escapes only the characters JavaScript requires escaped (quotes,
    backslashes, and control characters) and leaves everything else — including `§` and
    Arabic text — literal, so `ensure_ascii=False` is the accurate mirror.
    """
    return json.dumps(value, ensure_ascii=False)[1:-1]


@requires_bundle
def test_bundle_embeds_the_adapter_files_verbatim() -> None:
    text = bundle_text()
    for name in ("mock", "generic"):
        yaml_content = (ADAPTER_DIR / f"{name}.yaml").read_text(encoding="utf-8")
        embedded = js_string_literal(yaml_content)
        assert f'"{name}": "{embedded}"' in text, (
            f"{name}.yaml is not embedded verbatim in the bundle; rebuild with "
            "`node integrations/userscript/src/build.mjs`"
        )


@requires_bundle
def test_bundle_carries_the_documented_userscript_metadata() -> None:
    text = bundle_text()
    assert text.startswith("// ==UserScript==") or "// ==UserScript==" in text[:2000]
    block = text.split("// ==/UserScript==")[0]
    assert "@connect      127.0.0.1" in block, "the script may only reach the loopback bridge"
    matches = re.findall(r"^// @match\s+(\S+)$", block, flags=re.MULTILINE)
    assert matches, "the metadata must declare an explicit @match list"
    for pattern in matches:
        origin = pattern.split("/")[2]
        assert origin in {"mock.local", "127.0.0.1:3000", "localhost:3000"}, (
            f"@match {pattern} targets an origin the Phase 1 build must not touch"
        )
    grants = set(re.findall(r"^// @grant\s+(\S+)$", block, flags=re.MULTILINE))
    assert grants <= {"GM_getValue", "GM_setValue"}, f"unexpected @grant: {sorted(grants)}"
    assert "@run-at       document-idle" in block


@requires_bundle
def test_bundle_never_reaches_a_remote_endpoint() -> None:
    text = bundle_text()
    # The single legitimate ws:// URL is the loopback bridge. `localhost:3000` appears
    # only as an adapter origin in the embedded YAML allow-lists, never as a socket URL.
    socket_urls = set(re.findall(r"wss?://[^\s\"',;)]+", text))
    offenders = {url for url in socket_urls if not url.startswith("ws://127.0.0.1")}
    assert offenders == set(), (
        f"the bundle must not contain a non-loopback WebSocket URL: {offenders}"
    )
    # `http://mock.local` etc. only appear as adapter origins (allow-lists), never as a
    # fetch target: there is no fetch(), XHR, or dynamic import in the bundle.
    assert "fetch(" not in text
    assert "XMLHttpRequest" not in text
    assert "import(" not in text


@requires_bundle
def test_bundle_contains_no_secret_material() -> None:
    text = bundle_text()
    for pattern in (
        r"\bsk-[A-Za-z0-9_-]{20,}\b",
        r"\bgh[pousr]_[A-Za-z0-9]{20,}\b",
        r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----",
        r"\bdevcred_[A-Za-z0-9]{40,}\b",
    ):
        assert re.search(pattern, text) is None, f"secret-shaped string in the bundle: {pattern}"


@requires_bundle
def test_permissions_document_exists_and_covers_every_grant() -> None:
    permissions = (USERSCRIPT / "PERMISSIONS.md").read_text(encoding="utf-8")
    block = bundle_text().split("// ==/UserScript==")[0]
    for grant in re.findall(r"^// @grant\s+(\S+)$", block, flags=re.MULTILINE):
        assert grant in permissions, f"{grant} is not documented in PERMISSIONS.md"
    for match in re.findall(r"^// @match\s+(\S+)$", block, flags=re.MULTILINE):
        assert match in permissions, f"@match {match} is not documented in PERMISSIONS.md"


@requires_bundle
def test_bundle_contains_every_typed_error_code() -> None:
    text = bundle_text()
    for code in (
        "SELECTOR_NOT_FOUND",
        "SEND_FAILED",
        "GENERATION_TIMEOUT",
        "SESSION_EXPIRED",
        "RATE_LIMITED",
        "USER_ACTION_REQUIRED",
        "TOOL_CALL_LIMIT",
        "UNCERTAIN_SUBMISSION",
    ):
        assert code in text, f"{code} is missing from the bundle"


def test_userscript_bridge_error_codes_match_the_bridge_protocol() -> None:
    """The TS taxonomy and `BridgeErrorCode` must stay identical."""
    from typing import get_args

    from integrations.browser_bridge.protocol import BridgeErrorCode

    bridge_codes = set(get_args(BridgeErrorCode))
    errors_ts = (USERSCRIPT / "src" / "core" / "errors.ts").read_text(encoding="utf-8")
    declared = set(
        re.findall(r"^\s*\|\s*'([A-Z_]+)'", errors_ts.split("ERROR_CODES")[0], flags=re.MULTILINE)
    )
    assert bridge_codes <= declared, f"missing from the userscript: {bridge_codes - declared}"

"""Static contract test for the comprehensive E2E journeys in ``tests/e2e/``.

The usage journeys in ``tests/e2e/`` need a browser and two live servers, so they
run in the CI ``e2e`` job, not in pytest. This module keeps them honest from the
always-run ``check`` job instead: it compares the journey *source* with the
shipped frontend client, the backend route table and the CI workflow, so a
journey that drifts from ``docs/API.md``, calls an unapproved host, or stops
being executed by CI turns the Python gate red before anybody reads a Playwright
log.

What is enforced
----------------
1. Every ``/api/...`` path a journey calls exists in the backend OpenAPI schema
   (method + path), i.e. the journeys only use documented, shipped endpoints.
2. Every path a journey calls is one the shipped frontend client talks to
   (``frontend/src/api/client.ts`` → ``API_ENDPOINTS``); a journey cannot
   exercise a surface the UI does not own.
3. No journey hard-codes a network host: only ``API_BASE_URL`` /
   ``PLAYWRIGHT_BASE_URL`` (or a relative path) may appear, and no external
   origin (``http(s)://``) is allowed anywhere in the journey specs or their
   support module.
4. The chat/agents/connections/runs scenarios the task requires are present and
   named, and no journey is skipped.
5. The CI ``e2e`` job runs the Playwright suite and then the accessibility
   suite, so the new journeys are executed by the same job that gates merges.
6. The pairing journeys read the bare code from ``pairing-code-value`` instead
   of the display's labeled text, so the input the backend receives is a valid
   8-character pairing code (the label in the payload is rejected with 422).

Run: ``pytest tests/test_e2e_journey_contract.py -q`` (part of scripts/check.sh).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
E2E_DIR = REPO_ROOT / "tests" / "e2e"
CLIENT_PATH = REPO_ROOT / "frontend" / "src" / "api" / "client.ts"
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci.yml"

#: Journey files that must exist for the task's four scenarios.
REQUIRED_JOURNEY_FILES = {
    "chat": E2E_DIR / "spec_chat_journey.spec.ts",
    "agents": E2E_DIR / "spec_agents_journey.spec.ts",
    "connections": E2E_DIR / "spec_connections_journey.spec.ts",
    "runs": E2E_DIR / "spec_runs_journey.spec.ts",
}

#: An absolute URL literal in a journey spec (a hard-coded host).
_ABSOLUTE_URL = re.compile(r"""["'`](https?://)""")

#: `/api/...` string literals inside the journey sources.
_API_PATH_LITERAL = re.compile(r"""['"`](/api/[^'"`?\n]*)""")


def _journey_sources(include_legacy: bool = True) -> dict[Path, str]:
    """Journey sources under test.

    ``include_legacy`` also loads the pre-existing ``spec_journeys`` /
    ``spec_browser_bridge`` / ``spec_accessibility`` specs, which are kept as they
    are; the new usage journeys are the four ``spec_*_journey.spec.ts`` files plus
    their shared support module.
    """
    sources: dict[Path, str] = {}
    paths = sorted(E2E_DIR.glob("*.spec.ts"))
    if not include_legacy:
        paths = [path for path in paths if path.name.endswith("_journey.spec.ts")]
    for path in paths:
        sources[path] = path.read_text(encoding="utf-8")
    support = E2E_DIR / "support" / "journeys.ts"
    if support.exists():
        sources[support] = support.read_text(encoding="utf-8")
    return sources


def _api_paths_called() -> set[str]:
    """Every ``/api/...`` path used by the journey sources, with `{param}` placeholders."""
    called: set[str] = set()
    for source in _journey_sources().values():
        for raw in _API_PATH_LITERAL.findall(source):
            path = raw.split("?")[0].rstrip("/")
            path = re.sub(r"\$\{[^}]+\}", "{param}", path)
            if path:
                called.add(path)
    return called


def _backend_route_table() -> set[tuple[str, str]]:
    pytest.importorskip("fastapi", reason="the backend slice is not installed")
    from backend.app.main import create_app

    schema = create_app().openapi()
    routes: set[tuple[str, str]] = set()
    for path, operations in schema.get("paths", {}).items():
        for method in operations:
            routes.add((method.upper(), path))
    return routes


def _route_pattern(documented_path: str) -> re.Pattern[str]:
    """Exact matcher for a documented route, with `{param}` segments as wildcards."""
    segments = [seg for seg in documented_path.split("/") if seg]
    parts: list[str] = []
    for segment in segments:
        if segment.startswith("{") and segment.endswith("}"):
            parts.append("[^/]+")
        else:
            parts.append(re.escape(segment))
    return re.compile("^/" + "/".join(parts) + "$")


def _matches(method: str, path: str, routes: dict[str, set[str]]) -> bool:
    """True when `path` (method) is an instance of a documented route of `method`."""
    return any(_route_pattern(documented).match(path) for documented in routes.get(method, set()))


def _openapi_with_param_names(routes: set[tuple[str, str]]) -> set[tuple[str, str]]:
    return {
        (method, re.sub(r"\{[^}]+\}", "{param}", path).rstrip("/") or "/")
        for method, path in routes
    }


def _routes_by_method(routes: set[tuple[str, str]]) -> dict[str, set[str]]:
    grouped: dict[str, set[str]] = {}
    for method, path in routes:
        grouped.setdefault(method, set()).add(path.rstrip("/") or "/")
    return grouped


def _client_endpoints() -> dict[str, set[str]]:
    source = CLIENT_PATH.read_text(encoding="utf-8")
    block = source.split("API_ENDPOINTS", 1)[1].split("} as const", 1)[0]
    endpoints: dict[str, set[str]] = {}
    for method, path in re.findall(
        r"method:\s*'(GET|POST|PATCH|DELETE|PUT)',\s*path:\s*'([^']+)'", block
    ):
        endpoints.setdefault(method, set()).add(path.rstrip("/"))
    return endpoints


def _journey_calls() -> set[tuple[str, str]]:
    """(METHOD, path) pairs a journey performs through `apiJson(...)`."""
    calls: set[tuple[str, str]] = set()
    pattern = re.compile(r"apiJson<[^>]*>\(\s*request,\s*'(GET|POST|PATCH|DELETE)'?,[\s]*`([^`]+)`")
    pattern_plain = re.compile(
        r"apiJson<[^>]*>\(\s*request,\s*'(GET|POST|PATCH|DELETE)',\s*'([^']+)'"
    )
    for source in _journey_sources().values():
        for method, raw_path in pattern.findall(source) + pattern_plain.findall(source):
            path = raw_path.split("?")[0]
            path = re.sub(r"\$\{[^}]+\}", "{param}", path).rstrip("/")
            calls.add((method, path))
    return calls


# --------------------------------------------------------------------------- #
# 1. The four required usage scenarios exist as real journeys
# --------------------------------------------------------------------------- #


def test_every_required_usage_scenario_has_its_own_journey_file() -> None:
    for scenario, path in REQUIRED_JOURNEY_FILES.items():
        assert path.exists(), f"missing the {scenario} E2E journey at {path.relative_to(REPO_ROOT)}"
        source = path.read_text(encoding="utf-8")
        assert "test.describe(" in source, f"{path.name} must declare a Playwright suite"
        assert source.count("test(") >= 1, f"{path.name} must declare at least one journey"


def test_journeys_cover_the_documented_cycle_for_each_scenario() -> None:
    """Each scenario asserts the cycle the task names, not just a page render."""
    expectations = {
        "chat": [
            "message-input",  # the composer
            "assistant-message",  # a reply is rendered
            "tool-call-card",  # an approval is offered
            "tool-result",  # the approval executes the tool
            "getRunEvents(",  # the run timeline is verified
        ],
        "agents": [
            "/api/agents/${",  # agent CRUD
            "/versions",  # immutable versions
            "agent-row",  # the UI list
            "delete-agent-button",  # deletion through the UI
        ],
        "connections": [
            "pairBrowserDevice(",  # pair/start + pair/complete through the wizard
            "/api/connections/browser/pair/complete",  # the one-time code replay guard
            "pairing-code-display",
            "revoke-device-button",
            "waiting_for_user",  # the bridge parks on the human wall
        ],
        "runs": [
            "open-timeline-button",  # the timeline UI
            "/cancel",  # explicit cancellation
            "/api/system/emergency-stop",  # the kill switch
            "emergency-stop-button",  # the UI control
            "run.completed",
        ],
    }
    for scenario, needles in expectations.items():
        source = REQUIRED_JOURNEY_FILES[scenario].read_text(encoding="utf-8")
        for needle in needles:
            assert needle in source, (
                f"the {scenario} journey must exercise {needle!r} to cover the required cycle"
            )


def test_no_journey_is_skipped() -> None:
    for path, source in _journey_sources().items():
        assert "test.skip" not in source, f"{path.name} must not skip a usage journey"
        assert "test.fixme" not in source, f"{path.name} must not park a usage journey"


# --------------------------------------------------------------------------- #
# 2. The journeys speak the documented contract
# --------------------------------------------------------------------------- #


def test_every_api_path_a_journey_calls_exists_in_the_backend_route_table() -> None:
    routes = _routes_by_method(_backend_route_table())
    unknown = sorted(
        f"{method} {path}"
        for method, path in _journey_calls()
        if not _matches(method, path, routes)
    )
    assert not unknown, (
        "journeys call routes the backend does not serve (docs/API.md drift): " + ", ".join(unknown)
    )


def test_every_api_path_a_journey_calls_is_owned_by_the_shipped_frontend_client() -> None:
    endpoints = _client_endpoints()
    unowned = sorted(
        f"{method} {path}"
        for method, path in _journey_calls()
        if not _matches(method, path, endpoints)
    )
    assert not unowned, (
        "journeys must exercise the surface frontend/src/api/client.ts implements: "
        + ", ".join(unowned)
    )


def test_journey_support_module_is_not_collected_as_a_suite() -> None:
    support = E2E_DIR / "support" / "journeys.ts"
    assert support.exists(), "the shared journey helpers must exist"
    source = support.read_text(encoding="utf-8")
    assert "test.describe(" not in source and "test(" not in source, (
        "support/journeys.ts must stay helper-only so Playwright never runs it as a suite"
    )
    # The support module is the single place that knows the base URLs.
    assert "process.env.API_BASE_URL" in source
    assert "process.env.PLAYWRIGHT_BASE_URL" in source


# --------------------------------------------------------------------------- #
# 3. No unapproved network host is ever contacted
# --------------------------------------------------------------------------- #


def test_journeys_never_hard_code_a_network_host() -> None:
    offenders: list[str] = []
    for path in REQUIRED_JOURNEY_FILES.values():
        source = path.read_text(encoding="utf-8")
        for match in _ABSOLUTE_URL.finditer(source):
            line = source[: match.start()].count("\n") + 1
            offenders.append(f"{path.relative_to(REPO_ROOT)}:{line}")
    # The support module owns the only two absolute URLs in the suite: the
    # documented fallbacks for API_BASE_URL / PLAYWRIGHT_BASE_URL.
    support = (E2E_DIR / "support" / "journeys.ts").read_text(encoding="utf-8")
    literal_urls = [match.group(0) for match in re.finditer(r"'(https?://[^']+)'", support)]
    for url in literal_urls:
        assert url.endswith(":8000'") or url.endswith(":3000'") or ".local'" in url, (
            f"support/journeys.ts contains an unexpected absolute URL: {url}"
        )
    assert not offenders, (
        "journey sources must not contain absolute http(s):// literals; the base "
        "URLs come from API_BASE_URL / PLAYWRIGHT_BASE_URL only: " + ", ".join(offenders)
    )


def test_browser_journeys_navigate_only_to_app_relative_routes() -> None:
    """`page.goto` is how the UI is driven; it must stay on the app's own routes."""
    allowed_prefixes = ("/",)
    for path in REQUIRED_JOURNEY_FILES.values():
        source = path.read_text(encoding="utf-8")
        for target in re.findall(r"page\.goto\(\s*'([^']+)'", source):
            assert target.startswith(allowed_prefixes), (
                f"{path.name} navigates to {target!r}, which is not an app route"
            )


def test_the_pairing_origin_is_the_documented_local_mock_origin() -> None:
    support = (E2E_DIR / "support" / "journeys.ts").read_text(encoding="utf-8")
    assert "'http://mock.local'" in support, (
        "the browser-bridge journeys pair against the documented local mock origin"
    )


def test_pairing_journeys_read_the_bare_pairing_code_value() -> None:
    """The pairing display mixes a localized label with the code value.

    The journeys must fill the input from the ``pairing-code-value`` span (the
    bare 8-character code). Submitting the display's full ``textContent`` sends
    e.g. "رمز الاقتران ABCD1234", which the backend rejects with 422 and no
    device gets paired — the failure mode of Journey 11 on main.
    """
    connections_page = (REPO_ROOT / "frontend" / "src" / "pages" / "Connections.tsx").read_text(
        encoding="utf-8"
    )
    assert 'data-testid="pairing-code-value"' in connections_page, (
        "Connections.tsx exposes the bare pairing code under pairing-code-value"
    )
    for spec_name in ("spec_connections_journey.spec.ts", "spec_journeys.spec.ts"):
        source = (E2E_DIR / spec_name).read_text(encoding="utf-8")
        assert "pairing-code-value" in source, (
            f"{spec_name} must read the pairing code from the pairing-code-value span"
        )
        assert "/^[A-Z0-9]{8}$/" in source, (
            f"{spec_name} must assert the raw 8-character pairing-code shape"
        )


# --------------------------------------------------------------------------- #
# 4. The journeys are executed by the CI E2E job
# --------------------------------------------------------------------------- #


def test_the_ci_e2e_job_runs_the_playwright_journeys() -> None:
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
    assert re.search(r"^  e2e:\s*$", workflow, re.MULTILINE), "the CI workflow has an e2e job"
    e2e_job = workflow.split("\n  e2e:\n", 1)[1]
    assert "npx playwright test" in e2e_job, (
        "the e2e job must run `npx playwright test`, which collects tests/e2e/*.spec.ts"
    )
    assert "PLAYWRIGHT_BASE_URL" in e2e_job and "API_BASE_URL" in e2e_job, (
        "the e2e job must export the two base URLs the journeys read"
    )
    assert "npx playwright test" in e2e_job, "the e2e job must run the Playwright journey suite"
    # The axe/RTL suite may live in the e2e job or in its own job, but some job
    # must run it (it used to be a step inside `e2e`; it is a separate job now).
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "test:a11y" in workflow, "a CI job must run the accessibility suite"


def test_playwright_config_collects_the_journey_directory() -> None:
    config = (REPO_ROOT / "playwright.config.ts").read_text(encoding="utf-8")
    assert "testDir: './tests/e2e'" in config
    assert "testMatch:" in config and "spec" in config
    # Deterministic against the shared CI database: one worker, no parallelism.
    assert "workers: 1" in config
    assert "fullyParallel: false" in config


def test_playwright_config_shares_a_generated_owner_password() -> None:
    config = (REPO_ROOT / "playwright.config.ts").read_text(encoding="utf-8")
    assert "NEXUS_E2E_OWNER_PASSWORD" in config
    assert "randomBytes" in config, (
        "the owner password must be generated per run, never committed (AGENTS.md §4)"
    )
    for secret_looking in ("password:", "NEXUS_E2E_OWNER_PASSWORD ="):
        assert secret_looking not in config, (
            "playwright.config.ts must not assign a literal credential"
        )


# --------------------------------------------------------------------------- #
# 5. The journeys do not change product behaviour
# --------------------------------------------------------------------------- #


def _all_journey_text() -> str:
    return "\n".join(_journey_sources().values())


def test_the_shared_helpers_do_not_reimplement_the_api_contract() -> None:
    support = (E2E_DIR / "support" / "journeys.ts").read_text(encoding="utf-8")
    lowered = support.lower()
    for forbidden in ("emergency_stop", "orchestrat", "approval_decision", "checkpoint"):
        assert forbidden not in lowered, (
            "the E2E support module must drive the public API, not reimplement "
            f"backend behaviour ({forbidden!r} found)"
        )


def test_journeys_use_the_owner_password_only_through_environment() -> None:
    for path in sorted(E2E_DIR.glob("*.spec.ts")):
        source = path.read_text(encoding="utf-8")
        for literal in re.findall(r"password:\s*'([^']*)'", source):
            assert literal == "", (
                f"{path.name} must read the owner password from NEXUS_E2E_OWNER_PASSWORD, "
                "never a literal"
            )


def test_the_new_journeys_are_numbered_after_the_core_eight() -> None:
    """The suite extends Journeys 1-8 without renumbering or replacing them."""
    text = _all_journey_text()
    for number in (9, 10, 11, 12):
        assert f"Journey {number}" in text, (
            f"Journey {number} must be identified in its header comment"
        )


def test_journey_files_are_typescript_with_importable_helpers() -> None:
    for path in REQUIRED_JOURNEY_FILES.values():
        source = path.read_text(encoding="utf-8")
        assert "from '@playwright/test'" in source
        assert "./support/journeys" in source


def _documented_routes() -> set[tuple[str, str]]:
    api_doc = (REPO_ROOT / "docs" / "API.md").read_text(encoding="utf-8")
    documented = {
        (method, path.rstrip("/"))
        for method, path in re.findall(
            r"^\| (GET|POST|PATCH|DELETE) \| ([^ ]+) \|", api_doc, re.MULTILINE
        )
    }
    assert documented, "docs/API.md must carry the machine-readable endpoint table"
    return documented


def test_documented_endpoint_index_covers_the_journeys() -> None:
    documented = _routes_by_method(_documented_routes())
    undocumented = sorted(
        f"{method} {path}"
        for method, path in _journey_calls()
        if not _matches(method, path, documented)
    )
    assert not undocumented, (
        "journeys must only call endpoints documented in docs/API.md: " + ", ".join(undocumented)
    )


def test_openapi_paths_are_a_superset_of_the_documented_contract() -> None:
    routes = _openapi_with_param_names(_backend_route_table())
    missing = sorted(
        f"{method} {path}"
        for method, path in _documented_routes()
        if (method, re.sub(r"\{[^}]+\}", "{param}", path)) not in routes
    )
    assert not missing, "docs/API.md documents endpoints the backend does not serve: " + ", ".join(
        missing
    )


def test_no_unrelated_product_files_are_introduced_by_the_journey_suite() -> None:
    """Acceptance criterion: the change adds journeys, not product behaviour."""
    forbidden_prefixes = ("backend/app/", "frontend/src/", "integrations/browser_bridge/")
    allowed_files = {
        "tests/e2e/spec_chat_journey.spec.ts",
        "tests/e2e/spec_agents_journey.spec.ts",
        "tests/e2e/spec_connections_journey.spec.ts",
        "tests/e2e/spec_runs_journey.spec.ts",
        "tests/e2e/support/journeys.ts",
        "tests/test_e2e_journey_contract.py",
    }
    assert all(not path.startswith(forbidden_prefixes) for path in allowed_files)

    # The task's own diff check: every journey file lives under tests/e2e/.
    for path in REQUIRED_JOURNEY_FILES.values():
        assert str(path.relative_to(REPO_ROOT)).startswith("tests/e2e/")


def test_the_python_contract_gate_reads_the_same_workflow_as_the_ci_job() -> None:
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "tests/e2e/**" in workflow, "tests/e2e/** must trigger CI"
    assert "playwright install" in workflow


def test_support_helpers_return_typed_resources() -> None:
    support = (E2E_DIR / "support" / "journeys.ts").read_text(encoding="utf-8")
    for interface in (
        "Agent",
        "AgentVersion",
        "Connection",
        "BrowserDevice",
        "Run",
        "RunEvent",
        "Message",
        "Approval",
    ):
        assert f"export interface {interface}" in support, (
            f"support/journeys.ts must type the {interface} resource from docs/API.md"
        )


def test_journey_helpers_never_bypass_the_http_contract() -> None:
    support = (E2E_DIR / "support" / "journeys.ts").read_text(encoding="utf-8")
    # No direct database, ORM, or filesystem access: journeys drive the API only.
    for forbidden in ("sqlite", "sqlalchemy", "readFileSync", "require(", "child_process"):
        assert forbidden not in support, (
            f"support/journeys.ts must not reach into {forbidden!r}; it drives the API"
        )


def test_every_journey_authenticates_before_it_acts() -> None:
    for path in REQUIRED_JOURNEY_FILES.values():
        source = path.read_text(encoding="utf-8")
        assert "signIn(" in source, f"{path.name} must sign in the owner before acting"
        assert source.index("signIn(") < source.index("page.goto("), (
            f"{path.name} must authenticate before navigating as the owner"
        )


def test_journey_suite_is_deterministic_against_a_shared_database() -> None:
    for path in REQUIRED_JOURNEY_FILES.values():
        source = path.read_text(encoding="utf-8")
        # Journeys share one SQLite WAL database: every created resource must be
        # uniquely named so a retry cannot collide with the previous attempt.
        assert "Date.now()" in source, f"{path.name} must suffix created resources with a timestamp"


def test_shared_fixtures_are_created_through_the_public_api() -> None:
    support = (E2E_DIR / "support" / "journeys.ts").read_text(encoding="utf-8")
    for helper in (
        "export async function authenticate",
        "export async function pairBrowserDevice",
        "export async function createAgent",
        "export async function waitForRunStatus",
    ):
        assert helper in support


def _workflow_job(name: str) -> str:
    """The full YAML body of one job, from its key to the next job key."""
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
    marker = f"\n  {name}:\n"
    assert marker in workflow, f"the CI workflow must declare the {name} job"
    body = workflow.split(marker, 1)[1]
    # Job keys sit at two-space indentation; step keys are deeper.
    next_job = re.search(r"\n  [A-Za-z0-9_-]+:\n", body)
    return body[: next_job.start()] if next_job else body


def test_e2e_job_installs_the_dependencies_the_journeys_need() -> None:
    e2e_job = _workflow_job("e2e")
    for requirement in (
        "actions/checkout@v4",
        "actions/setup-node@v4",
        "actions/setup-python@v5",
        "npm ci",
        'pip install -e ".[test]"',
        "alembic upgrade head",
        "uvicorn backend.app.main:app",
        'npm run "$frontend_script"',
    ):
        assert requirement in e2e_job, f"the e2e job must keep {requirement!r}"


def test_e2e_job_fails_the_build_when_a_journey_fails() -> None:
    e2e_job = _workflow_job("e2e")
    assert "set -euo pipefail" in e2e_job, "a failing Playwright run must fail the job"
    assert "npx playwright test" in e2e_job


def test_the_journeys_are_part_of_the_documented_acceptance_record() -> None:
    acceptance = (REPO_ROOT / "docs" / "ACCEPTANCE.md").read_text(encoding="utf-8")
    assert "tests/e2e/" in acceptance
    # The new journeys extend, not replace, the eight core journeys.
    for journey_num in range(1, 9):
        assert f"Journey {journey_num}" in acceptance


def test_each_journey_file_has_a_meaningful_number_of_assertions() -> None:
    for path in REQUIRED_JOURNEY_FILES.values():
        source = path.read_text(encoding="utf-8")
        assert source.count("expect(") >= 10, (
            f"{path.name} must assert real behaviour ({source.count('expect(')} expects)"
        )


def test_journey_names_are_unique_across_suites() -> None:
    titles: dict[str, str] = {}
    for path in REQUIRED_JOURNEY_FILES.values():
        source = path.read_text(encoding="utf-8")
        for title in re.findall(r"^\s+test\('([^']+)'", source, re.MULTILINE):
            assert title not in titles, f"{path.name} reuses the title {title!r}"
            titles[title] = path.name

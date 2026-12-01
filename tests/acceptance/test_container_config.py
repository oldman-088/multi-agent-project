"""Container deployment configuration — contract tests for the app stack.

Task: AATM-cd55e4a7-3b58-46b4-924c-47f5289481ca — the actual container
operational elements (backend image, frontend image, compose stack with
PostgreSQL and health pages) that unblock the `docs/SPEC.md §6` Phase 5 cadence
`docs/RUNBOOK.md` §6 had to mark as missing.

These tests read and validate the deployment artifacts. They deliberately never
shell out to `docker`: the CI `check` job runs on a container-less runner and
`AGENTS.md` E49 forbids a gate that depends on a tool only some jobs install.
Real image builds, container start-up and live health responses are exercised in
the `containers` job of `.github/workflows/ci.yml`, which owns Docker.

What is pinned here is the part only a test can keep from rotting:

* the compose file parses, and the three services named by the acceptance
  criteria exist;
* every published port is loopback-bound and the database publishes nothing
  (`docs/SPEC.md §3.2`: this deployment is never network-exposed);
* every service carries a health check, and the backend one targets the real
  `GET /api/health` handler of `backend/app/main.py`;
* no credential value, live or placeholder, appears in a container file — the
  only way a protected setting can arrive is `${VAR}` indirection, which is
  exactly what `backend/app/core/config.py::get_settings()` reads from the
  process environment;
* the images drop privileges, and `.dockerignore` keeps `.git`, `.env`, `*.db`
  and host-installed trees out of every build context;
* the operations documents do not claim more than this configuration delivers.
"""

from __future__ import annotations

import fnmatch
import posixpath
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "docker-compose.yml"
DOCKERIGNORE = ROOT / ".dockerignore"
ENV_TEMPLATE = ROOT / ".env.example"
GITIGNORE = ROOT / ".gitignore"
BACKEND_DOCKERFILE = ROOT / "infrastructure" / "docker" / "backend.Dockerfile"
FRONTEND_DOCKERFILE = ROOT / "infrastructure" / "docker" / "frontend.Dockerfile"
ENTRYPOINT = ROOT / "infrastructure" / "docker" / "backend-entrypoint.sh"

BACKEND_MAIN = ROOT / "backend" / "app" / "main.py"
BACKEND_CONFIG = ROOT / "backend" / "app" / "core" / "config.py"
BACKEND_DB = ROOT / "backend" / "app" / "core" / "db.py"
PYPROJECT = ROOT / "pyproject.toml"
VITE_CONFIG = ROOT / "vite.config.ts"
DEPLOYMENT_DOC = ROOT / "docs" / "DEPLOYMENT.md"
RUNBOOK_DOC = ROOT / "docs" / "RUNBOOK.md"
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"

# Settings the backend reads from the environment. Container files may reference
# these names but never supply a value for the two credential ones.
SECRET_ENV_VARS = ("NEXUS_JWT_SECRET", "NEXUS_ENCRYPTION_KEY")
GUARDED_ENV_VARS = (*SECRET_ENV_VARS, "NEXUS_DATABASE_URL", "NEXUS_ALLOWED_ORIGINS")
# `${VAR:?…}` — compose fails the start instead of using a default.
REQUIRED_INTERPOLATION = re.compile(r"\$\{([A-Z][A-Z0-9_]+):\?[^}\n]*\}")
ANY_INTERPOLATION = re.compile(r"\$\{([A-Z][A-Z0-9_]+)(?::-[^}\n]*)?\}")

# Anything that looks like a credential value rather than a variable name.
SECRET_VALUE_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    # The development fallbacks of backend/app/core/config.py must stay there.
    re.compile(r"nexus-local-dev-ephemeral", re.IGNORECASE),
)


def _raw_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _compose_code_lines() -> list[tuple[int, str]]:
    """`docker-compose.yml` without whole-line comments (compose does not
    interpolate inside a comment, so documentation prose must not be scanned)."""
    out: list[tuple[int, str]] = []
    for number, line in enumerate(_raw_text(COMPOSE).splitlines(), 1):
        if line.strip().startswith("#"):
            continue
        out.append((number, line))
    return out


def _mask_interpolations(text: str) -> str:
    """Replace `${VAR…}` with a token so YAML sees an unambiguous scalar.

    A `${VAR:?message with spaces}` inside an unquoted YAML value is legal
    compose interpolation but ambiguous YAML. Masking keeps the structural
    assertions (keys, nesting, ports, volumes, healthchecks) honest, and the
    interpolation contract itself is asserted on the RAW text.
    """
    return re.sub(r"\$\{[A-Z][A-Z0-9_]+(?::[?#/-][^}\n]*)?\}", "__ENV_INTERPOLATION__", text)


def _compose() -> dict[str, Any]:
    data = yaml.safe_load(_mask_interpolations(_raw_text(COMPOSE)))
    assert isinstance(data, dict), "docker-compose.yml must be a YAML mapping"
    return cast(dict[str, Any], data)


def _services() -> dict[str, Any]:
    services = _compose().get("services")
    assert isinstance(services, dict), "compose file has no `services:` mapping"
    return cast(dict[str, Any], services)


def _service(name: str) -> dict[str, Any]:
    service = _services()[name]
    assert isinstance(service, dict)
    return cast(dict[str, Any], service)


def _env_of(name: str) -> dict[str, str]:
    env = _service(name).get("environment") or {}
    assert isinstance(env, dict)
    return {str(key): str(value) for key, value in env.items()}


def _health_command(name: str) -> str:
    health = _service(name).get("healthcheck")
    assert isinstance(health, dict), f"service {name} declares no healthcheck"
    test = health.get("test")
    if isinstance(test, list):
        return " ".join(str(part) for part in test)
    return str(test or "")


def _dockerignore_patterns() -> list[str]:
    return [
        line.strip()
        for line in _raw_text(DOCKERIGNORE).splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def _ancestors(rel: str) -> Iterator[str]:
    """`a/b/c.py` → `a/b/c.py`, `a/b`, `a` — every path Docker matches against."""
    current = rel
    while current:
        yield current
        parent = posixpath.dirname(current)
        if parent == current:
            return
        current = parent


def _matches(pattern: str, rel: str) -> bool:
    """Path matching close enough to the Docker rules for this repository.

    A slash-less pattern matches any single path segment (Docker expands it to
    `**/pattern`); a pattern with a slash is a shell pattern over the path; a
    trailing `/**` or `/` matches the directory and everything under it.
    """
    pat = pattern.removeprefix("!").rstrip("/")
    if pat.startswith("**/"):
        pat = pat[3:]
    if "/" in pat:
        if pat.endswith("/**"):
            root = pat[: -len("/**")]
            return any(anc == root or anc.startswith(root + "/") for anc in _ancestors(rel))
        return any(fnmatch.fnmatchcase(anc, pat) for anc in _ancestors(rel))
    return any(
        fnmatch.fnmatchcase(anc, pat) or fnmatch.fnmatchcase(posixpath.basename(anc), pat)
        for anc in _ancestors(rel)
    )


def _excluded(rel: str) -> bool:
    excluded = False
    for pattern in _dockerignore_patterns():
        if _matches(pattern, rel):
            excluded = not pattern.startswith("!")
    return excluded


# --------------------------------------------------------------------------- #
# The deliverables exist and hold what their names promise.
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("path", "needle"),
    [
        (COMPOSE, "services:"),
        (BACKEND_DOCKERFILE, "FROM python:3.12-slim"),
        (FRONTEND_DOCKERFILE, "FROM node:20-alpine"),
        (ENTRYPOINT, 'exec "$@"'),
        (DOCKERIGNORE, ".env"),
        (ENV_TEMPLATE, "NEXUS_JWT_SECRET"),
    ],
)
def test_container_files_exist_with_expected_content(path: Path, needle: str) -> None:
    assert path.is_file(), f"{path.relative_to(ROOT)} is missing"
    assert needle in _raw_text(path), f"{path.relative_to(ROOT)} no longer mentions {needle!r}"


def test_compose_services_are_backend_frontend_and_postgres() -> None:
    services = _services()
    assert set(services) == {"backend", "db", "frontend"}, sorted(services)
    assert str(services["db"]["image"]).startswith("postgres:16"), "SPEC §4.2 pins PostgreSQL 16"
    backend, frontend = services["backend"], services["frontend"]
    assert str(backend["build"]["dockerfile"]) == "infrastructure/docker/backend.Dockerfile"
    assert str(frontend["build"]["dockerfile"]) == "infrastructure/docker/frontend.Dockerfile"
    # Both images build from the repository root: they need the lockfile, the
    # migration scripts and `frontend/index.html` from one shared context.
    assert str(backend["build"]["context"]) == "."
    assert str(frontend["build"]["context"]) == "."


def test_compose_declares_named_volumes_for_stateful_services() -> None:
    """Local-first rule: state lives in a named volume, never in an image layer."""
    volumes = _compose().get("volumes")
    assert isinstance(volumes, dict) and volumes, "no named volumes declared"
    db_volumes = _service("db").get("volumes")
    assert isinstance(db_volumes, list)
    sources = [str(item) for item in db_volumes]
    assert any(item.endswith(":/var/lib/postgresql/data") for item in sources), sources
    assert not any(item.startswith("./") for item in sources), (
        "a bind mount of a host path hides database state from `compose down -v`"
    )
    assert any(name in volumes for name in ("postgres-data", "nexus-postgres-data")), sources


# --------------------------------------------------------------------------- #
# Health checks: `docker compose ps` must be able to answer "is it up?".
# --------------------------------------------------------------------------- #


def test_every_service_declares_a_health_check() -> None:
    for name in sorted(_services()):
        command = _health_command(name)
        assert command.strip(), f"service {name} declares an empty healthcheck"
        for key in ("interval", "timeout", "retries"):
            assert key in _service(name)["healthcheck"], f"{name} healthcheck lacks {key}"
    # The app services answer on their own loopback, so their probe must not
    # depend on DNS or on a host name that may not resolve inside the container.
    for name in ("backend", "frontend"):
        assert "127.0.0.1" in _health_command(name), f"{name} healthcheck does not probe loopback"


def test_backend_health_check_asks_the_real_health_page() -> None:
    command = _health_command("backend")
    assert "/api/health" in command, "the backend healthcheck must probe GET /api/health"
    assert "status" in command and "ok" in command, (
        "the healthcheck must verify the JSON status, not just a socket"
    )
    # The probed page is the one the app actually exposes.
    assert '"/api/health"' in _raw_text(BACKEND_MAIN)
    assert '"database": "ok"' in _raw_text(BACKEND_MAIN), (
        "GET /api/health no longer proves database reachability"
    )
    health = _service("backend")["healthcheck"]
    assert int(str(health["start_period"]).rstrip("s")) >= 30, (
        "the first probe must outlive `alembic upgrade head` on an empty database"
    )


def test_frontend_health_check_probes_the_served_page() -> None:
    command = _health_command("frontend")
    assert "127.0.0.1:3000/" in command, f"unexpected frontend healthcheck: {command}"


def test_database_health_check_uses_pg_isready() -> None:
    command = _health_command("db")
    assert "pg_isready" in command and "-U nexus" in command, command


def test_start_order_waits_on_health_not_sleep() -> None:
    assert _service("backend")["depends_on"]["db"]["condition"] == "service_healthy"
    assert _service("frontend")["depends_on"]["backend"]["condition"] == "service_healthy"
    raw = _raw_text(COMPOSE)
    assert "sleep" not in raw, "a fixed sleep is not a readiness check"


# --------------------------------------------------------------------------- #
# Secrets: only variable names may appear in the container files.
# --------------------------------------------------------------------------- #


def test_required_variables_use_env_indirection_and_are_guarded() -> None:
    """`${VAR:?…}` fails the start instead of falling back to a dev default.

    `get_settings()` substitutes an ephemeral development value when
    `NEXUS_JWT_SECRET` / `NEXUS_ENCRYPTION_KEY` are unset. A container must
    never boot on that fallback, so compose demands the variables explicitly.
    """
    raw = _raw_text(COMPOSE)
    required = set(REQUIRED_INTERPOLATION.findall(raw))
    assert set(SECRET_ENV_VARS) <= required, sorted(required)
    assert "POSTGRES_PASSWORD" in required, "the database password has no default anywhere"
    for var in SECRET_ENV_VARS:
        assert re.search(rf"^\s*{var}: \${{{var}:\?", raw, re.MULTILINE), (
            f"{var} must be passed through by name, not embedded"
        )


def test_interpolation_is_confined_to_environment_and_image_tag() -> None:
    """Ports, volumes and commands stay literal: no `${…}` in a list item."""
    for number, line in _compose_code_lines():
        if "${" not in line:
            continue
        stripped = line.strip()
        assert not stripped.startswith("- "), f"line {number}: interpolation in a list item"
        assert re.match(r"^[A-Za-z0-9_.-]+:", stripped), (
            f"line {number}: interpolation outside a mapping value"
        )


def test_no_secret_value_appears_in_container_files() -> None:
    for path in (COMPOSE, BACKEND_DOCKERFILE, FRONTEND_DOCKERFILE, ENTRYPOINT, ENV_TEMPLATE):
        text = _raw_text(path)
        relative = path.relative_to(ROOT)
        for pattern in SECRET_VALUE_PATTERNS:
            assert not pattern.search(text), f"{relative} matches {pattern.pattern}"
        assert not re.search(r"^\s*POSTGRES_PASSWORD:\s*[^$\s]", text, re.MULTILINE), (
            f"{relative} sets a literal database password"
        )
        assert not re.search(r"://[^\s/@]+:[^\s/${@]+@", text), (
            f"{relative} embeds a password in a URL"
        )


def test_images_do_not_supply_defaults_for_the_guarded_settings() -> None:
    """A guarded `ENV` in an image would defeat the compose `${VAR:?…}` guard."""
    for path in (BACKEND_DOCKERFILE, FRONTEND_DOCKERFILE):
        text = _raw_text(path)
        statements = _dockerfile_env_statements(text)
        for var in GUARDED_ENV_VARS:
            assert not re.search(rf"\b{var}=", statements), (
                f"{path.relative_to(ROOT)} sets {var} in the image; pass it at run time"
            )


def _dockerfile_env_statements(text: str) -> str:
    """`ENV` instructions with their `\\` continuations joined, comments dropped."""
    joined: list[str] = []
    pending = ""
    for line in text.splitlines():
        stripped = line.strip()
        if pending:
            pending = pending + " " + stripped
        elif stripped.startswith("ENV "):
            pending = stripped
        else:
            continue
        if pending.endswith("\\"):
            pending = pending[:-1]
            continue
        joined.append(pending)
        pending = ""
    return "\n".join(joined)


def test_required_variables_are_documented_in_the_template() -> None:
    """No operator should have to read the compose file to learn the interface."""
    code = "\n".join(line for _, line in _compose_code_lines())
    used = set(ANY_INTERPOLATION.findall(code)) | set(REQUIRED_INTERPOLATION.findall(code))
    assert used, "no interpolation found in docker-compose.yml"
    documented = set(re.findall(r"^([A-Z][A-Z0-9_]+)=", _raw_text(ENV_TEMPLATE), re.MULTILINE))
    assert used <= documented, f"undocumented: {sorted(used - documented)}"
    for var in SECRET_ENV_VARS:
        assert re.search(rf"^{var}=\s*$", _raw_text(ENV_TEMPLATE), re.MULTILINE), (
            f".env.example must ship {var} EMPTY: even a placeholder value invites "
            "copy-pasting a credential into a tracked file"
        )


def test_local_env_files_are_ignored_by_git_and_by_docker() -> None:
    gitignore = _raw_text(GITIGNORE)
    assert re.search(r"^\.env\s*$", gitignore, re.MULTILINE), ".env is committable"
    assert re.search(r"^\.env\.\*\s*$", gitignore, re.MULTILINE)
    assert re.search(r"^!\.env\.example\s*$", gitignore, re.MULTILINE), (
        "the template must stay tracked while .env is ignored"
    )
    assert _excluded(".env") and _excluded(".env.local")
    assert not _excluded(".env.example"), "the template must be available to the build"


# --------------------------------------------------------------------------- #
# Image hygiene: privileges, build context, migration ordering.
# --------------------------------------------------------------------------- #


def test_images_drop_privileges_before_serving() -> None:
    for path in (BACKEND_DOCKERFILE, FRONTEND_DOCKERFILE):
        lines = [
            line.strip()
            for line in _raw_text(path).splitlines()
            if line.strip().startswith("USER ")
        ]
        assert lines, f"{path.relative_to(ROOT)} never drops privileges"
        assert all(not line.endswith(" root") for line in lines), f"{path.name} runs as root"
        # The user switch has to come before the server is started.
        cmd_at = next(
            (
                index
                for index, line in enumerate(_raw_text(path).splitlines())
                if line.startswith(("CMD ", "ENTRYPOINT "))
            ),
            -1,
        )
        user_at = next(
            index
            for index, line in enumerate(_raw_text(path).splitlines())
            if line.strip().startswith("USER ")
        )
        assert cmd_at == -1 or user_at < cmd_at, f"{path.name}: USER must precede CMD"


def test_backend_image_migrates_then_runs_the_app() -> None:
    text = _raw_text(BACKEND_DOCKERFILE)
    assert 'ENTRYPOINT ["/app/infrastructure/docker/backend-entrypoint.sh"]' in text
    assert 'CMD ["uvicorn", "backend.app.main:app"' in text
    assert 'pip install --no-cache-dir ".[postgres]"' in text, "asyncpg comes from the extra"
    assert "HEALTHCHECK" in text and "/api/health" in text
    entry = _raw_text(ENTRYPOINT)
    assert "alembic -c backend/alembic.ini upgrade head" in entry
    assert entry.index("alembic") < entry.index('exec "$@"'), "migrations must precede the app"
    assert "NEXUS_RUN_MIGRATIONS" in entry, "read-only replicas need an opt-out"
    assert "set -eu" in entry, "the entrypoint must fail fast"


def test_postgres_driver_extra_is_declared() -> None:
    pyproject = _raw_text(PYPROJECT)
    assert re.search(r"^postgres = \[\"asyncpg", pyproject, re.MULTILINE), (
        "the [postgres] extra the backend image installs is missing"
    )
    assert "psycopg[binary]" in pyproject, (
        "the [postgres] extra must also ship psycopg: sync engines "
        "(apps/backend/tests conftest, parity tests) resolve a plain "
        "postgresql:// URL onto psycopg, which the CI check job exercises"
    )
    db = _raw_text(BACKEND_DB)
    assert "postgresql+asyncpg://" in db, (
        "normalize_async_database_url no longer maps postgres:// onto asyncpg"
    )


def test_frontend_image_builds_the_bundle_it_serves() -> None:
    text = _raw_text(FRONTEND_DOCKERFILE)
    stages = re.findall(r"^FROM .* AS (\w+)$", text, re.MULTILINE)
    assert "build" in stages and "runtime" in stages, f"unexpected stages: {stages}"
    assert re.search(r"^RUN npm ci$", text, re.MULTILINE), "install from the lockfile only"
    assert "npm run build" in text
    assert "--from=build" in text, "the runtime stage must reuse the built bundle"
    # The runtime stage must be writable by the unprivileged user, INCLUDING the
    # workdir: a TS config is transpiled into `<config-dir>/vite.config.ts.timestamp-*.mjs`
    # at start-up, so a root-owned /src kills `vite preview` with EACCES.
    assert "COPY --chown=node:node" in text, "runtime copies must be owned by `node`"
    assert re.search(r"^RUN mkdir -p /src && chown node:node /src$", text, re.MULTILINE), (
        "the frontend workdir itself must belong to `node`"
    )
    assert text.index("chown node:node /src") < text.index("USER node"), (
        "ownership must be fixed before the image drops privileges"
    )
    assert "vite" in text and "preview" in text
    assert re.search(r"^COPY .*frontend/ \./frontend/$", text, re.MULTILINE)
    assert "HEALTHCHECK" in text


def test_build_context_keeps_the_source_and_drops_state_and_secrets() -> None:
    patterns = set(_dockerignore_patterns())
    for expected in {".git", ".env", ".env.*", "*.db", "node_modules", "**/__pycache__"}:
        assert expected in patterns, f".dockerignore no longer excludes {expected}"
    for kept in (
        "pyproject.toml",
        "package.json",
        "package-lock.json",
        "vite.config.ts",
        "tsconfig.json",
        "backend/app/main.py",
        "backend/alembic.ini",
        "backend/alembic/versions/0001_initial_schema.py",
        "backend/py.typed",
        "orchestrator/manifest.py",
        "integrations/browser_bridge/service.py",
        "frontend/index.html",
        "frontend/src/main.tsx",
        "infrastructure/docker/backend-entrypoint.sh",
        "infrastructure/docker/backend.Dockerfile",
    ):
        assert not _excluded(kept), f".dockerignore would drop {kept} from the build context"
    for dropped in (
        ".env",
        ".env.local",
        ".git/config",
        "nexus.db",
        "backend/nexus.db-wal",
        "node_modules/react/package.json",
        "frontend/node_modules/vite/package.json",
        "frontend/dist/index.html",
        "backend/app/__pycache__/main.cpython-311.pyc",
        ".venv/bin/python",
        "docs/DEPLOYMENT.md",
        "tests/acceptance/test_container_config.py",
    ):
        assert _excluded(dropped), f".dockerignore leaks {dropped} into the build context"


# --------------------------------------------------------------------------- #
# Network exposure: the stack stays on loopback (SPEC §3.2 / §13.4).
# --------------------------------------------------------------------------- #


def test_the_database_is_not_published_and_app_ports_are_loopback_only() -> None:
    assert "ports" not in _service("db"), "PostgreSQL must not be reachable from the host"
    for name in ("backend", "frontend"):
        published = [str(item) for item in _service(name).get("ports", [])]
        assert published, f"{name} publishes nothing; its health page is unreachable"
        for mapping in published:
            match = re.fullmatch(r"127\.0\.0\.1:(\d+):(\d+)", mapping)
            assert match, f"{name} publishes {mapping!r}; only loopback is allowed"
            host_port, container_port = match.groups()
            assert host_port == container_port, f"{name}: {mapping} remaps the documented port"


def test_no_service_mounts_the_socket_or_adds_privileges() -> None:
    raw = _raw_text(COMPOSE).lower()
    assert "/var/run/docker.sock" not in raw, "the docker socket is root on the host"
    assert "privileged:" not in raw
    for name, service in sorted(_services().items()):
        assert isinstance(service, dict)
        assert "pid: host" not in str(service)
        assert "network_mode" not in service, "host networking bypasses the loopback binding"
        assert "cap_add" not in service, f"{name} adds Linux capabilities"
        security_opt = [str(item) for item in service.get("security_opt", [])]
        assert "no-new-privileges:true" in security_opt, f"{name} keeps privilege escalation"


def test_no_bridge_service_runs_in_a_container() -> None:
    """The browser bridge keeps its loopback-only invariant by staying on the host.

    `integrations/browser_bridge/protocol.py` refuses any bind other than
    127.0.0.1/::1, so a containerized bridge with published ports would violate
    `docs/SPEC.md §3.2`. Compose therefore ships no bridge service.
    """
    services = _services()
    assert not [name for name in services if "bridge" in name], sorted(services)
    for name, service in services.items():
        assert "bridge" not in str(service.get("command", "")), f"{name} starts a bridge"


def test_uvicorn_and_vite_bind_the_container_interface_for_internal_proxying() -> None:
    """Cross-container traffic needs the container bind; the host stays loopback."""
    backend_text = _raw_text(BACKEND_DOCKERFILE)
    assert '"--host", "0.0.0.0", "--port", "8000"' in backend_text
    assert _env_of("frontend")["API_BASE_URL"] == "http://backend:8000"
    assert not re.search(r'^\s*-\s*"?8000:8000', _raw_text(COMPOSE), re.MULTILINE)


def test_compose_ports_match_the_configured_server_ports() -> None:
    vite = _raw_text(VITE_CONFIG)
    assert re.search(r"preview:\s*{[^}]*port:\s*3000", vite, re.DOTALL), (
        "the frontend image runs `vite preview`; its config must bind port 3000"
    )
    assert re.search(r"preview:\s*{[^}]*proxy", vite, re.DOTALL), (
        "`vite preview` needs the same /api + /ws proxy as `vite dev` (AGENTS.md §6)"
    )
    assert "process.env.API_BASE_URL ?? 'http://127.0.0.1:8000'" in vite, (
        "the proxy target must stay a single environment knob"
    )


def test_backend_environment_names_match_the_settings_snapshot() -> None:
    """Typo guard: every `NEXUS_*` key compose sets must be read by the backend."""
    config = _raw_text(BACKEND_CONFIG)
    read = set(re.findall(r'os\.environ\.get\(\s*"?(NEXUS_[A-Z0-9_]+)"?', config))
    assert read, "backend/app/core/config.py no longer reads NEXUS_* from the environment"
    for name in sorted(_services()):
        for key in _env_of(name):
            if key.startswith("NEXUS_"):
                assert key in read, f"compose sets {key} on {name}, which nothing reads"
    env = _env_of("backend")
    assert env["NEXUS_DATABASE_URL"].startswith("postgresql+asyncpg://")
    assert "db:5432/nexus" in env["NEXUS_DATABASE_URL"]
    for var in GUARDED_ENV_VARS:
        assert var in env, f"backend service is missing {var}"


# --------------------------------------------------------------------------- #
# Documentation honesty (SPEC §3.3: a runbook that lies is a failed gate).
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("path", [DEPLOYMENT_DOC, RUNBOOK_DOC])
def test_ops_documents_describe_the_container_run(path: Path) -> None:
    doc = _raw_text(path)
    assert "docker compose up" in doc, f"{path.name} never says how to start the stack"
    assert "docker compose down" in doc, f"{path.name} never says how to stop it"
    assert "/api/health" in doc, f"{path.name} omits the health check"
    assert "`docker-compose.yml`" in doc, f"{path.name} does not cite the compose file"
    for var in GUARDED_ENV_VARS:
        assert var in doc, f"{path.name} does not document {var}"


def test_runbook_no_longer_claims_the_container_configuration_is_missing() -> None:
    """`docs/RUNBOOK.md` §6 asserted compose and Dockerfiles were absent.

    That claim was true and gated by `tests/ci/check-delivery-docs.mjs`; once
    this configuration lands it must not stay in the runbook, or the runbook
    tells the operator to ignore a stack that now exists.
    """
    runbook = _raw_text(RUNBOOK_DOC)
    assert COMPOSE.is_file(), "docker-compose.yml disappeared from the tree"
    assert "لا يوجد تكوين حاويات" not in runbook, (
        "docs/RUNBOOK.md still states that the repository ships no container configuration"
    )
    assert "الحاويات" in runbook, "docs/RUNBOOK.md lost its containers section"
    assert "`docker compose config`" in runbook, "the static pre-flight step is undocumented"


def test_ci_boots_the_stack_and_waits_for_health() -> None:
    workflow = _raw_text(CI_WORKFLOW)
    assert re.search(r"^ {2}containers:\s*$", workflow, re.MULTILINE), (
        "the `containers` job that builds and boots this stack is gone"
    )
    assert "docker compose config" in workflow, "static validation must run before any up"
    assert "docker compose build" in workflow
    assert "docker compose up -d" in workflow
    assert "docker compose down" in workflow, "the job must clean its stack up"
    assert "/api/health" in workflow
    assert re.search(r"^ {8}if: .*hashFiles\('docker-compose\.yml'\)", workflow, re.MULTILINE), (
        "compose steps must be guarded at step level; hashFiles is invalid on a job `if`"
    )


def test_container_docs_do_not_overstate_the_stack() -> None:
    """No doc may claim TLS, a registry, or the Phase 5 sandbox shipped with it."""
    for path in (DEPLOYMENT_DOC, RUNBOOK_DOC):
        doc = _raw_text(path)
        for line in doc.splitlines():
            if "docker compose up" not in line:
                continue
            assert "TLS" not in line, f"{path.name}: TLS is not terminated by this stack"
        assert not re.search(r"docker compose up[^\n]*\|\s*Complete", doc), (
            f"{path.name} marks container startup Complete without a recorded run"
        )


def test_tracked_container_files_are_the_expected_set() -> None:
    """A compose file must not silently grow root clutter or override files."""
    root_files = {path.name for path in ROOT.iterdir() if path.is_file()}
    assert {"docker-compose.yml", ".dockerignore", ".env.example"} <= root_files
    for stray in ("docker-compose.override.yml", "compose.yaml", "compose.override.yaml"):
        assert stray not in root_files, f"{stray} would change what `up` starts"
    assert not (ROOT / "backend" / "Dockerfile").exists(), (
        "the image files live under infrastructure/docker/ (docs/RUNBOOK.md §6)"
    )
    assert not re.search(r"^\s*version:\s*[\"']?3", _raw_text(COMPOSE), re.MULTILINE), (
        "the obsolete top-level `version:` key is rejected by Compose v2 linters"
    )

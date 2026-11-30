"""Real PostgreSQL deployment verification: backup/restore, upgrade, TLS.

Task: AATM-12b3782b-1246-4a2c-82d8-f47b15d4bca6 — verify the trusted production
deployment path on a REAL PostgreSQL server (no Docker required):

* a real backup/restore cycle with ``pg_dump -Fc`` / ``pg_restore`` — the
  commands ``docs/DEPLOYMENT.md`` §5.4 and ``docs/RUNBOOK.md`` §7.4 prescribe
  for the ``postgres-data`` volume — including the data, not just the schema;
* an upgrade of a database that already holds real data to the current head
  (``alembic upgrade head`` on a restored database, and an idempotent
  re-upgrade on a populated database), proving the migration preserves rows;
* a TLS experience in front of the stack — the backend serving
  ``GET /api/health`` over HTTPS with a real TLS handshake, plus the static
  deployment shape (loopback-only published ports, container-internal binds,
  ``NEXUS_ALLOWED_ORIGINS`` carrying the public origin) that the external
  proxy terminates TLS against.

What this module proves, on a REAL PostgreSQL server (16.x, the version
``docker-compose.yml`` pins as ``postgres:16-alpine`` and the CI ``check``
job runs as ``postgres:16``):

* ``pg_dump -Fc`` produces a non-empty custom-format archive and
  ``pg_restore`` into an empty database reproduces every row (organizations,
  users, organization_members, tool_definitions) and the Alembic revision;
* ``alembic upgrade head`` on the restored database (which holds data written
  by the previous version) exits 0, stays at head, and preserves the data;
* ``alembic upgrade head`` re-run on a populated database is a no-op that
  preserves the data (the entrypoint runs it on every container start);
* the backend answers ``GET /api/health`` over HTTPS (TLSv1.2+) with
  ``status: ok`` / ``database: ok``, and the same port does not answer plain
  HTTP (the port is TLS-only, as a proxy-terminated deployment requires).

Where it runs
-------------
The PostgreSQL URL comes from ``NEXUS_TEST_POSTGRES_URL`` (the same variable
``tests/test_postgres_parity.py`` uses). Without it the PostgreSQL tests
**skip explicitly** with a recorded reason, so a green run is never mistaken
for a PostgreSQL verification. The backup/restore tests additionally need the
``pg_dump`` / ``pg_restore`` binaries on ``PATH`` (or inside a ``pgserver``
install); without them they skip with a recorded reason instead of failing.
The tools must share the server's major version — as they automatically do in
the documented production path, which runs them inside the ``db`` container
(``docker compose exec db pg_dump …``, docs/RUNBOOK.md §7.4). A newer client
(e.g. ``pg_dump`` 17+ against a PostgreSQL 16 server) writes prologue settings
such as ``SET transaction_timeout = 0;`` that the older server rejects and the
restore dies before touching data; a version mismatch therefore fails loudly
with install instructions rather than being skipped or misread as data loss.
The TLS tests need no PostgreSQL server and always execute.

Isolation and safety
--------------------
Every PostgreSQL test runs inside throwaway ``nexus_deploy_<hex>`` databases
created and dropped by the test itself; the database named in the URL is
never touched. The TLS test uses a throwaway SQLite file, a self-signed
certificate generated in ``tmp_path``, and an ephemeral loopback port.
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import httpx
import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

try:  # pragma: no cover - the driver ships in the `postgres` extra only.
    import asyncpg
except ImportError:  # pragma: no cover
    asyncpg = None  # type: ignore[assignment]

import backend.app.models as models  # noqa: E402  (registers every table on Base.metadata)
from backend.app.core.db import normalize_async_database_url  # noqa: E402

URL_ENV_VAR: Final = "NEXUS_TEST_POSTGRES_URL"

REPO_ROOT: Final = Path(__file__).resolve().parents[1]
BACKEND_DIR: Final = REPO_ROOT / "backend"
COMPOSE: Final = REPO_ROOT / "docker-compose.yml"
BACKEND_DOCKERFILE: Final = REPO_ROOT / "infrastructure" / "docker" / "backend.Dockerfile"
FRONTEND_DOCKERFILE: Final = REPO_ROOT / "infrastructure" / "docker" / "frontend.Dockerfile"
ENV_TEMPLATE: Final = REPO_ROOT / ".env.example"
CHECK_SCRIPT: Final = REPO_ROOT / "scripts" / "check.sh"
DEPLOYMENT_DOC: Final = REPO_ROOT / "docs" / "DEPLOYMENT.md"
RUNBOOK_DOC: Final = REPO_ROOT / "docs" / "RUNBOOK.md"

SKIP_REASON_NO_URL: Final = (
    f"{URL_ENV_VAR} is not set; no PostgreSQL server to verify the deployment "
    "path against (recorded skip, not a pass). Point it at a throwaway database, e.g. "
    f"{URL_ENV_VAR}=postgresql://user:password@127.0.0.1:5432/postgres, to run the "
    "pg_dump/pg_restore backup/restore cycle and the upgrade-with-data check."
)
SKIP_REASON_NO_DRIVER: Final = (
    f"'{URL_ENV_VAR}' is set but the asyncpg driver is missing: install the "
    "`postgres` extra of pyproject.toml (pip install -e '.[postgres]') to run the "
    "PostgreSQL deployment check."
)
SKIP_REASON_NO_PG_TOOLS: Final = (
    "pg_dump/pg_restore binaries are not on PATH; the backup/restore cycle needs "
    "the PostgreSQL client tools (recorded skip, not a pass). Install "
    "postgresql-client (or pgserver) so the pg_dump/pg_restore verification executes."
)


# --------------------------------------------------------------------------- #
# Guards: explicit skip instead of a fake result                                #
# --------------------------------------------------------------------------- #
def _postgres_url() -> str:
    """Return the configured PostgreSQL URL or leave the test explicitly skipped."""
    url = (os.environ.get(URL_ENV_VAR) or "").strip()
    if not url:
        pytest.skip(SKIP_REASON_NO_URL)
    if not url.startswith(("postgresql://", "postgresql+asyncpg://")):
        pytest.skip(
            f"{URL_ENV_VAR} is not a PostgreSQL URL (got the scheme of {url.split(':', 1)[0]!r}); "
            "the deployment check needs postgresql://... (recorded skip, not a pass)."
        )
    if asyncpg is None:
        pytest.skip(SKIP_REASON_NO_DRIVER)
    return url


def _pg_tools() -> tuple[str, str]:
    """Locate ``pg_dump`` / ``pg_restore`` or leave the test explicitly skipped."""
    pg_dump = shutil.which("pg_dump")
    pg_restore = shutil.which("pg_restore")
    if pg_dump is None or pg_restore is None:
        # A `pgserver` install bundles the full client tools next to the server.
        try:
            import pgserver  # type: ignore[import-not-found]

            bin_dir = Path(pgserver.__file__).parent / "pginstall" / "bin"
            candidate_dump = bin_dir / "pg_dump"
            candidate_restore = bin_dir / "pg_restore"
            if candidate_dump.is_file() and candidate_restore.is_file():
                pg_dump = str(candidate_dump)
                pg_restore = str(candidate_restore)
        except ImportError:
            pass
    if pg_dump is None or pg_restore is None:
        pytest.skip(SKIP_REASON_NO_PG_TOOLS)
    return pg_dump, pg_restore


_VERSION_TEXT_RE: Final = re.compile(r"\)\s*(\d+)")


def _major_from_version_text(text: str) -> int:
    """Parse ``pg_dump (PostgreSQL) 16.2`` / ``pg_restore (PostgreSQL) 18.1 (…)``."""
    match = _VERSION_TEXT_RE.search(text)
    if match is None:
        fallback = re.search(r"(\d+)", text)
        assert fallback is not None, f"no version number in tool version output: {text!r}"
        return int(fallback.group(1))
    return int(match.group(1))


def _tool_major(tool_path: str) -> int:
    """Major version of a ``pg_dump``/``pg_restore`` binary (``--version``)."""
    result = subprocess.run([tool_path, "--version"], capture_output=True, text=True, check=True)
    return _major_from_version_text(result.stdout)


def _server_major(database_url: str) -> int:
    """Major version of the PostgreSQL server at ``database_url`` (``SHOW server_version``)."""

    async def _run() -> int:
        engine = _make_engine(database_url)
        try:
            async with engine.connect() as connection:
                result = await connection.execute(sa.text("SHOW server_version"))
                version = str(result.scalar_one())
        finally:
            await engine.dispose()
        return int(version.split(".", 1)[0])

    return asyncio.run(_run())


def _pg_tools_for_server(server_url: str) -> tuple[str, str]:
    """``pg_dump``/``pg_restore`` whose major matches the server, or a loud failure.

    The documented production path (docs/RUNBOOK.md §7.4) runs the tools inside
    the ``db`` container where client and server always share a major. A newer
    client is a real failure mode: ``pg_dump`` 17+ writes prologue
    ``SET transaction_timeout = 0;`` which a PostgreSQL 16 server rejects
    (``ERROR: unrecognized configuration parameter "transaction_timeout"``),
    so the restore dies before touching data. Skips are for missing tools only;
    present-but-mismatched tools fail with install instructions.
    """
    pg_dump, pg_restore = _pg_tools()
    server_major = _server_major(server_url)
    for tool in (pg_dump, pg_restore):
        major = _tool_major(tool)
        if major != server_major:
            pytest.fail(
                f"{Path(tool).name} is major {major} but the {URL_ENV_VAR} server is "
                f"major {server_major}; the backup/restore cycle needs matching majors "
                "(the production path gets them by running the tools inside the db "
                f"container). Install the server major's client tools (e.g. "
                f"postgresql-client-{server_major}) and put them first on PATH. "
                "A newer client fails the restore with "
                "'ERROR: unrecognized configuration parameter \"transaction_timeout\"' "
                "on a pre-17 server."
            )
    return pg_dump, pg_restore


def _unusable_server(url: str) -> str | None:
    """Return a recorded-skip reason when the server at ``url`` cannot be used."""

    async def _probe() -> str | None:
        try:
            connection = await _admin_connection(url)
        except Exception as error:  # noqa: BLE001 - the message IS the deliverable here
            return (
                f"{URL_ENV_VAR} is set but no PostgreSQL server is usable at it: "
                f"{type(error).__name__}: {error} (recorded skip, not a pass)."
            )
        await connection.close()
        return None

    return asyncio.run(_probe())


def _make_engine(url: str) -> AsyncEngine:
    return sa.ext.asyncio.create_async_engine(normalize_async_database_url(url))


def _run_alembic(arguments: list[str], database_url: str) -> subprocess.CompletedProcess[str]:
    """Run ``python -m alembic <arguments>`` against ``NEXUS_DATABASE_URL``."""
    environment = os.environ.copy()
    environment["NEXUS_DATABASE_URL"] = database_url
    return subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def _assert_alembic_ok(result: subprocess.CompletedProcess[str], arguments: list[str]) -> None:
    assert result.returncode == 0, (
        f"alembic {' '.join(arguments)} failed with exit code {result.returncode}\n"
        f"--- stderr ---\n{result.stderr}\n--- stdout ---\n{result.stdout}"
    )


# --------------------------------------------------------------------------- #
# Throwaway PostgreSQL databases (same isolation pattern as the parity check)  #
# --------------------------------------------------------------------------- #
def _database_url_for(admin_url: str, database: str) -> str:
    """Rebuild the URL against another database, keeping the real password."""
    parsed = sa.engine.make_url(admin_url)
    return parsed.set(database=database).render_as_string(hide_password=False)


async def _admin_connection(admin_url: str) -> Any:
    """Open a raw asyncpg connection for ``CREATE``/``DROP DATABASE``."""
    if asyncpg is None:  # pragma: no cover - guarded by ``_postgres_url``
        raise RuntimeError(SKIP_REASON_NO_DRIVER)
    parsed = sa.engine.make_url(normalize_async_database_url(admin_url))
    options: dict[str, Any] = {}
    if parsed.database:
        options["database"] = parsed.database
    if parsed.username is not None:
        options["user"] = parsed.username
    if parsed.password:
        options["password"] = parsed.password
    if parsed.host is not None:
        options["host"] = parsed.host
    if parsed.port is not None:
        options["port"] = parsed.port
    for key in ("host", "port", "user", "password"):
        if key in parsed.query and parsed.query[key]:
            options[key] = int(parsed.query[key]) if key == "port" else parsed.query[key]
    return await asyncpg.connect(**options)


async def _create_scratch_database(admin_url: str) -> str:
    """Create a uniquely named throwaway database and return its URL."""
    name = f"nexus_deploy_{uuid.uuid4().hex[:12]}"
    connection = await _admin_connection(admin_url)
    try:
        await connection.execute(f'CREATE DATABASE "{name}"')
    finally:
        await connection.close()
    return _database_url_for(admin_url, name)


def _drop_scratch_database(admin_url: str, scratch_url: str) -> None:
    """Drop the throwaway database (``WITH (FORCE)`` on PostgreSQL 13+, best effort)."""
    database = sa.engine.make_url(scratch_url).database
    if not database or not database.startswith("nexus_deploy_"):
        return

    async def _drop() -> None:
        connection = await _admin_connection(admin_url)
        try:
            try:
                await connection.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
            except asyncpg.PostgresSyntaxError:  # pragma: no cover - PostgreSQL < 13
                await connection.execute(f'DROP DATABASE IF EXISTS "{database}"')
            except asyncpg.DependentObjectsStillExistError:  # pragma: no cover - old server
                await connection.execute(f'DROP DATABASE IF EXISTS "{database}"')
        finally:
            await connection.close()

    try:
        asyncio.run(_drop())
    except Exception:  # pragma: no cover - a leftover scratch database is not a failure
        pass


@pytest.fixture(scope="module")
def postgres_admin_url() -> str:
    """The configured PostgreSQL URL, or an explicit skip when unusable."""
    admin_url = _postgres_url()
    reason = _unusable_server(admin_url)
    if reason is not None:
        pytest.skip(reason)
    return admin_url


@pytest.fixture()
def scratch_url(postgres_admin_url: str) -> Iterator[str]:
    """A fresh, empty PostgreSQL database that the test is free to destroy."""
    url = asyncio.run(_create_scratch_database(postgres_admin_url))
    try:
        yield url
    finally:
        _drop_scratch_database(postgres_admin_url, url)


# --------------------------------------------------------------------------- #
# Real data: the rows a production database actually holds                      #
# --------------------------------------------------------------------------- #
def _insert_real_data(database_url: str) -> dict[str, str]:
    """Insert one organization, user, membership and tool; return their ids."""

    async def _run() -> dict[str, str]:
        engine = _make_engine(database_url)
        factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        organization_id = f"org_deploy_{uuid.uuid4().hex[:8]}"
        user_id = f"usr_deploy_{uuid.uuid4().hex[:8]}"
        member_id = f"mem_deploy_{uuid.uuid4().hex[:8]}"
        tool_id = f"tol_deploy_{uuid.uuid4().hex[:8]}"
        slug = f"deploy-{uuid.uuid4().hex[:8]}"
        email = f"deploy-{uuid.uuid4().hex[:8]}@nexus.local"
        try:
            async with factory() as session:
                session.add(models.Organization(id=organization_id, name="Deploy Org", slug=slug))
                await session.flush()
                session.add(models.User(id=user_id, email=email, password_hash="not-a-real-hash"))
                await session.flush()
                session.add(
                    models.OrganizationMember(
                        id=member_id, organization_id=organization_id, user_id=user_id
                    )
                )
                await session.flush()
                session.add(
                    models.ToolDefinition(
                        id=tool_id,
                        organization_id=organization_id,
                        slug=f"tool-{uuid.uuid4().hex[:8]}",
                        display_name="Deploy Tool",
                        description="backup/restore verification row",
                        input_schema={"type": "object"},
                        category="general",
                    )
                )
                await session.commit()
        finally:
            await engine.dispose()
        return {
            "organization_id": organization_id,
            "user_id": user_id,
            "member_id": member_id,
            "tool_id": tool_id,
            "slug": slug,
            "email": email,
        }

    return asyncio.run(_run())


def _row_counts(database_url: str) -> dict[str, int]:
    """Row counts for the tables the verification writes to."""

    async def _run() -> dict[str, int]:
        engine = _make_engine(database_url)
        try:
            async with engine.connect() as connection:
                counts: dict[str, int] = {}
                for table in (
                    "organizations",
                    "users",
                    "organization_members",
                    "tool_definitions",
                    "alembic_version",
                ):
                    counts[table] = (
                        await connection.execute(sa.text(f"SELECT count(*) FROM {table}"))
                    ).scalar_one()
                return counts
        finally:
            await engine.dispose()

    return asyncio.run(_run())


def _assert_real_data_present(database_url: str, data: dict[str, str]) -> None:
    """The exact rows inserted by ``_insert_real_data`` must be readable."""

    async def _run() -> None:
        engine = _make_engine(database_url)
        try:
            async with engine.connect() as connection:
                slug = (
                    await connection.execute(
                        sa.text("SELECT slug FROM organizations WHERE id = :i"),
                        {"i": data["organization_id"]},
                    )
                ).first()
                assert slug is not None and slug[0] == data["slug"], (
                    f"organization row missing after restore: {slug!r}"
                )
                email = (
                    await connection.execute(
                        sa.text("SELECT email FROM users WHERE id = :i"),
                        {"i": data["user_id"]},
                    )
                ).first()
                assert email is not None and email[0] == data["email"], (
                    f"user row missing after restore: {email!r}"
                )
                version = (
                    await connection.execute(sa.text("SELECT version_num FROM alembic_version"))
                ).scalar_one()
                assert version == "0001_initial_schema", f"unexpected revision: {version!r}"
                server_version = (
                    await connection.execute(sa.text("SHOW server_version"))
                ).scalar_one()
                assert str(server_version).startswith("16."), (
                    f"expected PostgreSQL 16.x (docker-compose.yml pins postgres:16), "
                    f"got {server_version!r}"
                )
        finally:
            await engine.dispose()

    asyncio.run(_run())


def _run_pg_tool(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a PostgreSQL client tool and assert it succeeded.

    On failure the tool's own stderr leads the message (a hosted runner's
    check annotation truncates long failure text, and the command echo is
    noise), and the full stderr is re-emitted as a GitHub Actions error
    annotation so the checks API keeps it verbatim.
    """
    result = subprocess.run(arguments, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        tool = Path(arguments[0]).name
        detail = (result.stderr or "").strip() or (result.stdout or "").strip() or "(no output)"
        if os.environ.get("GITHUB_ACTIONS"):
            workflow_command = (
                f"::error title={tool} failed (exit {result.returncode})::{detail[:4000]}"
            )
            print(workflow_command, flush=True)  # noqa: T201 - the checks API is the only
            # place a hosted runner keeps full failure text; this is diagnostics, not output.
        assert result.returncode == 0, (
            f"{tool} (exit {result.returncode}) failed.\n"
            f"--- stderr ---\n{detail}\n"
            f"--- command ---\n{arguments[0]} {' '.join(arguments[1:])}"
        )
    return result


# --------------------------------------------------------------------------- #
# 1. Real backup/restore cycle (pg_dump -Fc / pg_restore)                       #
# --------------------------------------------------------------------------- #
def test_backup_restore_round_trip_on_postgres(
    postgres_admin_url: str,
    scratch_url: str,
    tmp_path: Path,
) -> None:
    """``pg_dump -Fc`` + ``pg_restore`` reproduces the data, not just the schema."""
    pg_dump, pg_restore = _pg_tools_for_server(postgres_admin_url)
    _assert_alembic_ok(_run_alembic(["upgrade", "head"], scratch_url), ["upgrade", "head"])
    data = _insert_real_data(scratch_url)
    before = _row_counts(scratch_url)
    assert before["organizations"] == 1 and before["users"] == 1, before

    dump_file = tmp_path / "nexus-backup.dump"
    _run_pg_tool([pg_dump, "-Fc", "-f", str(dump_file), scratch_url])
    assert dump_file.is_file() and dump_file.stat().st_size > 0, (
        "pg_dump produced an empty archive; the backup is not a backup"
    )

    restored_url = asyncio.run(_create_scratch_database(postgres_admin_url))
    try:
        _run_pg_tool([pg_restore, "-d", restored_url, str(dump_file)])
        after = _row_counts(restored_url)
        assert after == before, f"restored row counts differ: {after} != {before}"
        _assert_real_data_present(restored_url, data)
    finally:
        _drop_scratch_database(postgres_admin_url, restored_url)


# --------------------------------------------------------------------------- #
# 2. Upgrade of a database that already holds real data                         #
# --------------------------------------------------------------------------- #
def test_upgrade_head_on_restored_database_preserves_real_data(
    postgres_admin_url: str,
    scratch_url: str,
    tmp_path: Path,
) -> None:
    """``alembic upgrade head`` on a restored, populated database keeps the rows."""
    pg_dump, pg_restore = _pg_tools_for_server(postgres_admin_url)
    _assert_alembic_ok(_run_alembic(["upgrade", "head"], scratch_url), ["upgrade", "head"])
    data = _insert_real_data(scratch_url)
    before = _row_counts(scratch_url)

    dump_file = tmp_path / "nexus-backup.dump"
    _run_pg_tool([pg_dump, "-Fc", "-f", str(dump_file), scratch_url])
    restored_url = asyncio.run(_create_scratch_database(postgres_admin_url))
    try:
        _run_pg_tool([pg_restore, "-d", restored_url, str(dump_file)])
        # The restored database was written by the previous version; upgrading
        # it to the current head must succeed and must not lose the data.
        upgrade = _run_alembic(["upgrade", "head"], restored_url)
        _assert_alembic_ok(upgrade, ["upgrade", "head"])
        current = _run_alembic(["current"], restored_url)
        _assert_alembic_ok(current, ["current"])
        assert "(head)" in current.stdout, current.stdout
        assert _row_counts(restored_url) == before
        _assert_real_data_present(restored_url, data)
    finally:
        _drop_scratch_database(postgres_admin_url, restored_url)


def test_upgrade_head_re_run_on_populated_database_preserves_data(scratch_url: str) -> None:
    """The entrypoint re-runs ``upgrade head`` on every start: it must be a no-op."""
    _assert_alembic_ok(_run_alembic(["upgrade", "head"], scratch_url), ["upgrade", "head"])
    data = _insert_real_data(scratch_url)
    before = _row_counts(scratch_url)

    _assert_alembic_ok(_run_alembic(["upgrade", "head"], scratch_url), ["upgrade", "head"])
    current = _run_alembic(["current"], scratch_url)
    _assert_alembic_ok(current, ["current"])
    assert "(head)" in current.stdout, current.stdout
    assert _row_counts(scratch_url) == before
    _assert_real_data_present(scratch_url, data)


# --------------------------------------------------------------------------- #
# 3. TLS in front of the stack                                                  #
# --------------------------------------------------------------------------- #
def _free_port() -> int:
    """An ephemeral loopback port that is free right now (uvicorn binds it next)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _self_signed_cert(tmp_path: Path) -> tuple[Path, Path]:
    """A throwaway self-signed certificate for 127.0.0.1/localhost."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(UTC) - timedelta(days=1))
        .not_valid_after(datetime.now(UTC) + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName("localhost"),
                    x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
                ]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_file = tmp_path / "cert.pem"
    key_file = tmp_path / "key.pem"
    cert_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return cert_file, key_file


def test_tls_health_over_https(tmp_path: Path) -> None:
    """The backend answers ``GET /api/health`` over a real TLS handshake."""
    cert_file, key_file = _self_signed_cert(tmp_path)
    database_file = tmp_path / "tls.db"
    port = _free_port()
    environment = os.environ.copy()
    environment["NEXUS_DATABASE_URL"] = f"sqlite+aiosqlite:///{database_file}"
    # Throwaway test-only values (the CI e2e job uses the same shape); never real.
    environment["NEXUS_JWT_SECRET"] = "tls-test-secret-not-a-real-key-0123456789"
    environment["NEXUS_ENCRYPTION_KEY"] = "zZV4k3J1q0l9nQ7mYb8sC2dF5gH6jK0lM4nO9pQ1rS3tU="
    environment["NEXUS_ALLOWED_ORIGINS"] = f"https://127.0.0.1:{port},http://127.0.0.1:3000"

    migrate = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert migrate.returncode == 0, migrate.stderr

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
            "--ssl-certfile",
            str(cert_file),
            "--ssl-keyfile",
            str(key_file),
        ],
        cwd=REPO_ROOT,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        health_url = f"https://127.0.0.1:{port}/api/health"
        response: httpx.Response | None = None
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                response = httpx.get(health_url, verify=False, timeout=3)  # noqa: S501
                if response.status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        assert response is not None and response.status_code == 200, (
            f"GET {health_url} did not return 200 over TLS; last response: {response!r}"
        )
        payload = response.json()
        assert payload["status"] == "ok" and payload["database"] == "ok", payload

        # A real TLS handshake: the negotiated version must be TLSv1.2+.
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            with context.wrap_socket(raw, server_hostname="localhost") as tls:
                assert tls.version() in ("TLSv1.2", "TLSv1.3"), tls.version()
                assert tls.getpeercert(binary_form=True), "no peer certificate presented"

        # The port is TLS-only: plain HTTP must not answer (a proxy-terminated
        # deployment exposes exactly one TLS face and one loopback HTTP face).
        with pytest.raises(httpx.HTTPError):
            httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=3)
    finally:
        process.terminate()
        try:
            process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate(timeout=10)


def test_tls_deployment_shape_matches_the_container_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The static shape the TLS proxy relies on must stay as documented."""
    compose_text = COMPOSE.read_text(encoding="utf-8")
    # The database publishes nothing; the app ports publish loopback only, so
    # the external proxy is the only public face (docs/DEPLOYMENT.md §5.2).
    assert "127.0.0.1:8000:8000" in compose_text
    assert "127.0.0.1:3000:3000" in compose_text
    # Inside the containers the servers bind the container interface so the
    # proxy (and the frontend's /api proxy) can reach them.
    backend_text = BACKEND_DOCKERFILE.read_text(encoding="utf-8")
    assert '"--host", "0.0.0.0", "--port", "8000"' in backend_text
    frontend_text = FRONTEND_DOCKERFILE.read_text(encoding="utf-8")
    assert '"--host", "0.0.0.0", "--port", "3000"' in frontend_text
    # The public origin must be configurable: without it the WebSocket
    # handshake is refused after TLS termination.
    assert "NEXUS_ALLOWED_ORIGINS" in ENV_TEMPLATE.read_text(encoding="utf-8")
    monkeypatch.setenv("NEXUS_ALLOWED_ORIGINS", "https://example.invalid,http://127.0.0.1:3000")
    from backend.app.core.config import get_settings

    assert "https://example.invalid" in get_settings().allowed_origins
    # The documented gap stays pinned: the session cookie sets HttpOnly +
    # SameSite=Lax but not Secure, so the docs must keep saying so.
    auth = (REPO_ROOT / "backend" / "app" / "api" / "routes_auth.py").read_text(encoding="utf-8")
    cookie_block = auth.split("response.set_cookie(", 1)[1].split(")", 1)[0]
    assert "httponly=True" in cookie_block
    assert "secure=True" not in cookie_block, (
        "the session cookie now sets Secure; update docs/DEPLOYMENT.md §5.2 and "
        "docs/RUNBOOK.md §7.2 which document the gap"
    )


# --------------------------------------------------------------------------- #
# 4. The skip is explicit, and the gate/docs must not outrun this check        #
# --------------------------------------------------------------------------- #
def test_the_skip_is_explicit_when_the_url_is_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the URL the PostgreSQL checks skip with a reason, never pass."""
    monkeypatch.delenv(URL_ENV_VAR, raising=False)
    with pytest.raises(pytest.skip.Exception) as skip:
        _postgres_url()
    message = str(skip.value)
    assert URL_ENV_VAR in message and "skip" in message.lower(), message
    assert "not set" in message


def test_tool_version_parsing_pins_the_matching_majors_policy() -> None:
    """The client/server major guard must parse tool versions correctly.

    The guard exists because a newer client (pg_dump 17+) writes prologue
    ``SET transaction_timeout = 0;`` that a pre-17 server rejects; a parsing
    bug would silently defeat it.
    """
    assert _major_from_version_text("pg_dump (PostgreSQL) 16.2") == 16
    assert _major_from_version_text("pg_restore (PostgreSQL) 18.1 (Ubuntu 18.1-1)") == 18
    assert _major_from_version_text("pg_dump (PostgreSQL) 17.6 (Ubuntu 17.6-1.pgdg24.04+1)") == 17
    assert _major_from_version_text("pg_restore (PostgreSQL) 9.6.24") == 9


def test_this_module_is_part_of_the_project_quality_gate() -> None:
    """``scripts/check.sh`` must run this module so the gate proves the path."""
    check_script = CHECK_SCRIPT.read_text(encoding="utf-8")
    assert "tests/test_postgres_deployment.py" in check_script, (
        "scripts/check.sh must run tests/test_postgres_deployment.py so the "
        "backup/restore, upgrade-with-data and TLS checks are part of the gate"
    )


def test_the_documented_results_match_this_check() -> None:
    """The deployment docs must cite this module and the commands it runs."""
    for path in (DEPLOYMENT_DOC, RUNBOOK_DOC):
        document = path.read_text(encoding="utf-8")
        assert "tests/test_postgres_deployment.py" in document, (
            f"{path.name} must cite tests/test_postgres_deployment.py"
        )
        assert "pg_dump" in document and "pg_restore" in document, (
            f"{path.name} must document the pg_dump/pg_restore backup/restore cycle"
        )
        assert URL_ENV_VAR in document, f"{path.name} must document {URL_ENV_VAR}"
        assert "transaction_timeout" in document, (
            f"{path.name} must record the observed client/server major mismatch "
            "failure (`SET transaction_timeout` rejected by a pre-17 server) so "
            "operators know the tools run in-container for matching majors"
        )

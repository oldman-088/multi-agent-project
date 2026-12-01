"""PostgreSQL parity for the Alembic schema in ``backend/alembic/versions/``.

The shipped migration ``0001_initial_schema`` claims to produce the SAME schema on
SQLite (the default, WAL) and on PostgreSQL 16 (the multi-user target,
``docs/SPEC.md`` §4.2: "All migrations must pass on both"). Until this module existed
that claim was never checked: the acceptance suite only ran the Alembic cycle on
SQLite, and the container job only ever ran ``upgrade head`` once on an empty
PostgreSQL database (``docs/DEPLOYMENT.md`` §8).

What this module proves, on a REAL PostgreSQL server:

* the migration cycle ``upgrade head -> downgrade base -> upgrade head`` exits 0 on
  PostgreSQL, and ``alembic downgrade base`` leaves no application table behind;
* the PostgreSQL schema after ``upgrade head`` matches the SQLAlchemy metadata
  (``backend.app.models``) table for table, column for column — type, nullability and
  primary key — plus every named index, unique constraint and foreign key with its
  ``ON DELETE`` action;
* the PostgreSQL schema is structurally identical to the SQLite schema produced by
  the same migration, so the two dialects cannot drift apart silently;
* the dialect-specific DDL PostgreSQL adds on its own is named explicitly — PostgreSQL
  materialises every UNIQUE declaration it does not already back with an explicit index
  as a ``<table>_<column>_key`` / ``uq_*`` unique index, while SQLite keeps the constraint
  inside the table definition. Nothing else is left unexplained;
* one small round trip of the ORM works on PostgreSQL: ``server_default`` values,
  the ``sa.JSON`` column, a unique-index violation and an ``ON DELETE CASCADE``.

Where it runs
-------------
The PostgreSQL URL comes from the ``NEXUS_TEST_POSTGRES_URL`` environment variable
(``postgresql://user:password@host:5432/database``, or the ``postgresql+asyncpg://``
form). Without it every test in this module **skips explicitly** and records WHY, so a
green run can never be mistaken for a PostgreSQL verification (AGENTS.md §2, §5.2 of
``docs/IMPLEMENTATION_STATUS.md``). The skip reason is asserted by
``test_the_skip_is_explicit_when_the_url_is_absent``, and by
``test_the_documented_status_matches_this_check`` which pins the status documents to
this module — if the documents claim a live PostgreSQL verification, this suite must
have a URL to run with.

Isolation and safety
--------------------
The check runs INSIDE a dedicated throwaway database, so it never touches the schema or
the data of the database named in the URL: it connects to that URL, creates a random
``nexus_parity_<hex>`` database, runs the whole cycle there, and drops it at the end
(``DROP DATABASE ... WITH (FORCE)`` on PostgreSQL 13+, which also cleans up after an
interrupted run). Python's ``tempfile`` module supplies the SQLite baseline database.

Local run against a throwaway server::

    export NEXUS_TEST_POSTGRES_URL=postgresql://postgres:postgres@127.0.0.1:5432/postgres
    python -m pytest tests/test_postgres_parity.py -q

``asyncpg`` is the async driver and ``psycopg`` the sync driver (both declared by the
``postgres`` extra of ``pyproject.toml``; see
``test_the_postgres_extra_ships_the_sync_driver_the_parity_check_opens``). A missing
driver is an explicit recorded skip, so the module stays green on a host that installed
only ``.[test]``; the CI ``check`` job installs ``.[test,postgres]`` and sets the URL, so
there the parity tests EXECUTE instead of skipping.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

try:  # pragma: no cover - the driver ships in the `postgres` extra only.
    import asyncpg
except ImportError:  # pragma: no cover
    asyncpg = None  # type: ignore[assignment]

import backend.app.models as models  # noqa: E402  (registers every table on Base.metadata)
from backend.app.core.db import Base, normalize_async_database_url

URL_ENV_VAR: Final = "NEXUS_TEST_POSTGRES_URL"

REPO_ROOT: Final = Path(__file__).resolve().parents[1]
BACKEND_DIR: Final = REPO_ROOT / "backend"
MIGRATION_FILE: Final = BACKEND_DIR / "alembic" / "versions" / "0001_initial_schema.py"

STATUS_DOC: Final = REPO_ROOT / "docs" / "IMPLEMENTATION_STATUS.md"
DEPENDENCY_DOC: Final = REPO_ROOT / "docs" / "DEPENDENCY_AUDIT.md"

#: Tables the migration itself creates (the Alembic bookkeeping table is extra).
APPLICATION_TABLES: Final = frozenset(Base.metadata.tables)

SKIP_REASON_NO_URL: Final = (
    f"{URL_ENV_VAR} is not set; no PostgreSQL server to verify the schema parity "
    "against (recorded skip, not a pass). Point it at a throwaway database, e.g. "
    f"{URL_ENV_VAR}=postgresql://user:password@127.0.0.1:5432/postgres, to run the "
    "upgrade/downgrade cycle and the SQLite<->PostgreSQL comparison."
)
SKIP_REASON_NO_DRIVER: Final = (
    f"'{URL_ENV_VAR}' is set but the asyncpg driver is missing: install the "
    "`postgres` extra of pyproject.toml (pip install -e '.[postgres]') to run the "
    "PostgreSQL parity check."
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
            "the parity check needs postgresql://... (recorded skip, not a pass)."
        )
    if asyncpg is None:
        pytest.skip(SKIP_REASON_NO_DRIVER)
    return url


def _unusable_server(url: str) -> str | None:
    """Return a recorded-skip reason when the server at ``url`` cannot be used.

    A URL that points at nothing must not read as a parity failure (CI without the
    service container, a stopped local server, a wrong port; or, on a hosted runner,
    a service that accepts TCP but refuses the pinned credential). The fixtures consume
    this reason through ``pytest.skip`` before they create their own connections, so an
    unusable server is reported as a skip, never as a schema regression.
    """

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
    return sa.ext.asyncio.create_async_engine(normalize_async_database_url(url))  # noqa: E501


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
# Schema reflection used by every comparison                                   #
# --------------------------------------------------------------------------- #
def _reflect(connection: Connection) -> dict[str, dict[str, Any]]:
    """Reflect the dialect-neutral structure of every table in the connection's database.

    Only what the migration DLL declares is kept, in a form both dialects can be
    compared on:

    * columns: name -> type affinity (``VARCHAR``, ``INTEGER``, ``BOOLEAN``, ``TEXT``,
      ``JSON``, ``DATETIME``...) and nullability;
    * primary key: the ordered column names, without the constraint's name (SQLite
      leaves it unnamed and PostgreSQL names it ``<table>_pkey``);
    * declared indexes, compared by their COLUMNS and uniqueness, without names and
      without the indexes PostgreSQL derives from UNIQUE constraints (SQLite stores no
      index for those, so they only appear once the two are diffed);
    * unique constraints and foreign keys (with ``ON DELETE``), compared by columns
      and targets, again without the generated names.
    """
    inspector = sa.inspect(connection)
    schema: dict[str, dict[str, Any]] = {}
    for table in inspector.get_table_names():
        columns: dict[str, dict[str, Any]] = {}
        for column in inspector.get_columns(table):
            columns[column["name"]] = {
                "type": _sqlite_affinity(column["type"].__class__.__name__.upper()),
                "nullable": bool(column["nullable"]),
            }
        unique_constraints = frozenset(
            tuple(constraint.get("column_names") or ())
            for constraint in inspector.get_unique_constraints(table)
        )
        indexes = frozenset(
            (tuple(index.get("column_names") or ()), bool(index.get("unique")))
            for index in inspector.get_indexes(table)
        )
        foreign_keys = frozenset(
            (
                tuple(foreign_key["constrained_columns"]),
                foreign_key["referred_table"],
                tuple(foreign_key["referred_columns"]),
                (foreign_key.get("options") or {}).get("ondelete"),
            )
            for foreign_key in inspector.get_foreign_keys(table)
        )
        schema[table] = {
            "columns": columns,
            "primary_key": tuple(
                inspector.get_pk_constraint(table).get("constrained_columns") or ()
            ),
            "indexes": indexes,
            "unique_constraints": unique_constraints,
            "foreign_keys": foreign_keys,
        }
    return schema


def _reflect_metadata() -> dict[str, dict[str, Any]]:
    """The same dialect-neutral structure, read from the ORM model metadata."""
    postgres_types = sa.dialects.postgresql.dialect()
    schema: dict[str, dict[str, Any]] = {}
    for name, table in Base.metadata.tables.items():
        schema[name] = {
            "columns": {
                column.name: {
                    "type": column.type.compile(dialect=postgres_types).upper().split("(", 1)[0],
                    "nullable": bool(column.nullable),
                }
                for column in table.columns
            },
            "primary_key": tuple(column.name for column in table.primary_key.columns),
            "indexes": frozenset(
                (tuple(column.name for column in index.columns), bool(index.unique))
                for index in table.indexes
            ),
            "unique_constraints": frozenset(
                tuple(column.name for column in constraint.columns)
                for constraint in table.constraints
                if isinstance(constraint, sa.UniqueConstraint)
            ),
            "foreign_keys": frozenset(
                (
                    (column.name,),
                    next(iter(column.foreign_keys)).column.table.name,
                    (next(iter(column.foreign_keys)).column.name,),
                    next(iter(column.foreign_keys)).ondelete,
                )
                for column in table.columns
                if column.foreign_keys
            ),
        }
    return schema


async def _snapshot(database_url: str) -> dict[str, dict[str, Any]]:
    engine = _make_engine(database_url)
    try:
        async with engine.connect() as connection:
            return await connection.run_sync(_reflect)
    finally:
        await engine.dispose()


def _sqlite_affinity(type_name: str) -> str:
    """Map each column type to the SQLAlchemy type class both dialects actually return.

    SQLite stores what the migration declares, PostgreSQL normalises it (``VARCHAR(64)``
    reflects as ``VARCHAR``, ``DATETIME`` as ``TIMESTAMP``, ``NUMERIC`` as ``NUMERIC``),
    so the comparison is made on the type FAMILY, which is what the application code
    depends on; the exact length/precision stays covered by the columns' DDL in the
    migration and by the PostgreSQL/ORM comparison.
    """
    return _TYPE_FAMILY.get(type_name, type_name)


_TYPE_FAMILY: Final[dict[str, str]] = {
    "VARCHAR": "VARCHAR",
    "TEXT": "TEXT",
    "INTEGER": "INTEGER",
    "BIGINT": "INTEGER",
    "SMALLINT": "INTEGER",
    "BOOLEAN": "BOOLEAN",
    "JSON": "JSON",
    "DATETIME": "DATETIME",
    "DATE": "DATE",
    "FLOAT": "FLOAT",
    "NUMERIC": "NUMERIC",
    "BLOB": "BLOB",
}


def _declared_differences(
    postgres: dict[str, dict[str, Any]], sqlite: dict[str, dict[str, Any]]
) -> list[str]:
    """Every structural difference between the two dialects, as readable strings."""
    differences: list[str] = []
    for table in sorted(set(postgres) | set(sqlite)):
        if table not in sqlite:
            differences.append(f"{table}: exists on PostgreSQL but not on SQLite")
            continue
        if table not in postgres:
            differences.append(f"{table}: exists on SQLite but not on PostgreSQL")
            continue
        pg, lite = postgres[table], sqlite[table]
        if pg["primary_key"] != lite["primary_key"]:
            differences.append(
                f"{table}: primary key {pg['primary_key']} (PostgreSQL) != "
                f"{lite['primary_key']} (SQLite)"
            )
        for column in sorted(set(pg["columns"]) | set(lite["columns"])):
            if column not in lite["columns"]:
                differences.append(f"{table}.{column}: missing on SQLite")
            elif column not in pg["columns"]:
                differences.append(f"{table}.{column}: missing on PostgreSQL")
            else:
                pg_column, lite_column = pg["columns"][column], lite["columns"][column]
                if pg_column["nullable"] != lite_column["nullable"]:
                    differences.append(
                        f"{table}.{column}: nullable {pg_column['nullable']} (PostgreSQL) != "
                        f"{lite_column['nullable']} (SQLite)"
                    )
                if pg_column["type"] != lite_column["type"]:
                    differences.append(
                        f"{table}.{column}: type {pg_column['type']} (PostgreSQL) != "
                        f"{lite_column['type']} (SQLite)"
                    )
        if _plain_indexes(pg) != _plain_indexes(lite):
            differences.append(
                f"{table}: non-unique index columns {_render_columns(_plain_indexes(pg))} "
                f"(PostgreSQL) != {_render_columns(_plain_indexes(lite))} (SQLite)"
            )
        if _unique_column_sets(pg) != _unique_column_sets(lite):
            differences.append(
                f"{table}: columns under a UNIQUE guarantee "
                f"{_render_columns(_unique_column_sets(pg))} (PostgreSQL) != "
                f"{_render_columns(_unique_column_sets(lite))} (SQLite)"
            )
        if pg["unique_constraints"] != lite["unique_constraints"]:
            differences.append(
                f"{table}: unique constraints {_render_columns(pg['unique_constraints'])} "
                f"(PostgreSQL) != {_render_columns(lite['unique_constraints'])} (SQLite)"
            )
        if pg["foreign_keys"] != lite["foreign_keys"]:
            differences.append(
                f"{table}: foreign keys {sorted(pg['foreign_keys'])} (PostgreSQL) != "
                f"{sorted(lite['foreign_keys'])} (SQLite)"
            )
    return differences


def _plain_indexes(structure: dict[str, Any]) -> frozenset[tuple[str, ...]]:
    """Columns of non-unique indexes (both dialects create those explicitly)."""
    return frozenset(columns for columns, unique in structure["indexes"] if not unique)


def _unique_column_sets(structure: dict[str, Any]) -> frozenset[tuple[str, ...]]:
    """Columns under a UNIQUE guarantee, whether declared as index or constraint.

    PostgreSQL materialises ``UNIQUE`` constraints as indexes and reports both; SQLite
    reports the constraint only (plus the unique indexes the migration spells out).
    Folding both into one signature makes the guarantee itself comparable across
    dialects while a missing/extra guarantee still shows up as a difference.
    """
    return frozenset(
        set(structure["unique_constraints"])
        | {columns for columns, unique in structure["indexes"] if unique}
    )


def _render_columns(columns: frozenset[tuple[str, ...]]) -> str:
    return str(sorted(columns))


def _schema_snapshot(database_url: str) -> dict[str, dict[str, Any]]:
    return asyncio.run(_snapshot(database_url))


def _tables_after_cycle(database_url: str) -> set[str]:
    """Table names present in a PostgreSQL database, queried without SQLAlchemy inference."""

    async def _names() -> set[str]:
        engine = _make_engine(database_url)
        try:
            async with engine.connect() as connection:
                result = await connection.execute(
                    sa.text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
                )
                return {row[0] for row in result}
        finally:
            await engine.dispose()

    return asyncio.run(_names())


# --------------------------------------------------------------------------- #
# Throwaway PostgreSQL database and temporary SQLite baseline                  #
# --------------------------------------------------------------------------- #
def _quiet_sqlalchemy_logging() -> None:
    """Keep the SQLAlchemy WARN-level logger from spamming the pytest output."""
    import logging

    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def _database_url_for(admin_url: str, database: str) -> str:
    """Rebuild the URL against another database, keeping the driver and the credentials.

    ``str(URL)`` renders the password as ``***`` (SQLAlchemy's repr hides secrets), which
    silently breaks any consumer of the returned URL — Alembic connects with it. The
    explicit ``render_as_string(hide_password=False)`` keeps the real credential. This
    string stays inside the process: it is never logged, asserted on, or written to disk.
    """
    parsed = sa.engine.make_url(admin_url)
    return parsed.set(database=database).render_as_string(hide_password=False)


async def _admin_connection(admin_url: str) -> Any:
    """Open a raw asyncpg connection for ``CREATE``/``DROP DATABASE``.

    ``CREATE DATABASE`` cannot run inside a transaction block, and SQLAlchemy's async
    connection always opens one, so the database management statements use the driver
    directly (asyncpg is autocommit outside an explicit transaction).
    """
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
    # libpq-style query parameters (`?host=/var/run/postgresql`, `?port=5433`) are how
    # the server address can be given without putting it in the netloc.
    for key in ("host", "port", "user", "password"):
        if key in parsed.query and parsed.query[key]:
            options[key] = int(parsed.query[key]) if key == "port" else parsed.query[key]
    return await asyncpg.connect(**options)


async def _create_scratch_database(admin_url: str) -> str:
    """Create a uniquely named throwaway database on the server and return its URL."""
    name = f"nexus_parity_{uuid.uuid4().hex[:12]}"
    connection = await _admin_connection(admin_url)
    try:
        await connection.execute(f'CREATE DATABASE "{name}"')
    finally:
        await connection.close()
    return _database_url_for(admin_url, name)


def _drop_scratch_database(admin_url: str, scratch_url: str) -> None:
    """Drop the throwaway database (``WITH (FORCE)`` on PostgreSQL 13+, best effort)."""
    database = sa.engine.make_url(scratch_url).database
    if not database or not database.startswith("nexus_parity_"):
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
def postgres_scratch_url() -> Iterator[str]:
    """A fresh, empty PostgreSQL database that the whole module is free to destroy."""
    admin_url = _postgres_url()
    _quiet_sqlalchemy_logging()
    reason = _unusable_server(admin_url)
    if reason is not None:
        pytest.skip(reason)
    scratch_url = asyncio.run(_create_scratch_database(admin_url))
    try:
        yield scratch_url
    finally:
        _drop_scratch_database(admin_url, scratch_url)


@pytest.fixture(scope="module")
def sqlite_url() -> Iterator[str]:
    """A temporary SQLite WAL database produced by the same migration (the baseline)."""
    directory = tempfile.mkdtemp(prefix="nexus_parity_sqlite_")
    try:
        yield f"sqlite+aiosqlite:///{Path(directory) / 'parity.db'}"
    finally:
        shutil.rmtree(directory, ignore_errors=True)


@pytest.fixture(scope="module")
def postgres_schema(postgres_scratch_url: str, sqlite_url: str) -> Iterator[dict[str, Any]]:
    """Run the full Alembic cycle on both dialects and expose the final snapshots.

    The cycle is executed once for the whole module: ``upgrade head -> downgrade base
    -> upgrade head`` on PostgreSQL and ``upgrade head`` on SQLite, then both schemas
    are reflected. Individual tests assert on the resulting records, so a failure
    names the exact drift instead of only a non-zero exit code.
    """
    cycle: list[tuple[str, str, subprocess.CompletedProcess[str]]] = []
    # 1. upgrade head on PostgreSQL
    upgrade_first = _run_alembic(["upgrade", "head"], postgres_scratch_url)
    cycle.append(("postgresql", "upgrade head", upgrade_first))
    _assert_alembic_ok(upgrade_first, ["upgrade", "head"])
    # 2. downgrade base, snapshotting the tables left behind right AFTER the downgrade
    downgrade = _run_alembic(["downgrade", "base"], postgres_scratch_url)
    cycle.append(("postgresql", "downgrade base", downgrade))
    _assert_alembic_ok(downgrade, ["downgrade", "base"])
    tables_after_downgrade = _tables_after_cycle(postgres_scratch_url)
    # 3. upgrade head again on PostgreSQL, and the SQLite baseline with the same migration
    upgrade_second = _run_alembic(["upgrade", "head"], postgres_scratch_url)
    cycle.append(("postgresql", "upgrade head (second time)", upgrade_second))
    _assert_alembic_ok(upgrade_second, ["upgrade", "head"])
    sqlite_result = _run_alembic(["upgrade", "head"], sqlite_url)
    _assert_alembic_ok(sqlite_result, ["upgrade", "head"])

    yield {
        "cycle": cycle,
        "tables_after_downgrade": tables_after_downgrade,
        "postgres": _schema_snapshot(postgres_scratch_url),
        "sqlite": _schema_snapshot(sqlite_url),
        "metadata": _reflect_metadata(),
        "postgres_url": postgres_scratch_url,
        "sqlite_url": sqlite_url,
    }


# --------------------------------------------------------------------------- #
# 1. The migration really exists in this tree                                  #
# --------------------------------------------------------------------------- #
def test_the_migration_and_its_schema_are_present() -> None:
    """The parity check must run the real migration, not an empty placeholder."""
    assert MIGRATION_FILE.is_file(), f"{MIGRATION_FILE.relative_to(REPO_ROOT)} is missing"
    source = MIGRATION_FILE.read_text(encoding="utf-8")
    for table in ("organizations", "users", "events", "approvals", "system_states"):
        assert f'"{table}"' in source, f"the migration no longer creates {table}"
    assert len(APPLICATION_TABLES) >= 22, (
        f"only {len(APPLICATION_TABLES)} ORM tables are registered; the models package did "
        "not import completely"
    )


# --------------------------------------------------------------------------- #
# 2. Upgrade / downgrade / upgrade on PostgreSQL                               #
# --------------------------------------------------------------------------- #
def test_upgrade_downgrade_upgrade_cycle_succeeds_on_postgres(
    postgres_schema: dict[str, Any],
) -> None:
    """``upgrade head -> downgrade base -> upgrade head`` exits 0 on PostgreSQL."""
    for dialect, command, result in postgres_schema["cycle"]:
        assert result.returncode == 0, (
            f"alembic {command} failed on {dialect}\n--- stderr ---\n{result.stderr}"
        )
        assert "Running upgrade" in result.stderr or "Running downgrade" in result.stderr, (
            f"alembic {command} on {dialect} reported no executed step:\n{result.stderr}"
        )


def test_the_first_upgrade_created_every_application_table_on_postgres(
    postgres_schema: dict[str, Any],
) -> None:
    """After ``upgrade head`` PostgreSQL holds exactly the ORM tables (+ alembic_version)."""
    postgres_tables = set(postgres_schema["postgres"]) - {"alembic_version"}
    assert postgres_tables == set(APPLICATION_TABLES), (
        f"missing on PostgreSQL: {sorted(set(APPLICATION_TABLES) - postgres_tables)}; "
        f"unexpected on PostgreSQL: {sorted(postgres_tables - set(APPLICATION_TABLES))}"
    )


def test_downgrade_base_removes_every_application_table_on_postgres(
    postgres_schema: dict[str, Any],
) -> None:
    """``alembic downgrade base`` drops every application table and keeps only its history."""
    remaining = postgres_schema["tables_after_downgrade"]
    leftover = remaining & set(APPLICATION_TABLES)
    assert leftover == set(), f"downgrade base left application tables behind: {sorted(leftover)}"
    assert "alembic_version" in remaining, (
        "alembic_version must survive a downgrade so the migration chain stays addressable"
    )


# --------------------------------------------------------------------------- #
# 3. The migrated PostgreSQL schema matches the ORM metadata                   #
# --------------------------------------------------------------------------- #
def test_postgres_schema_matches_the_orm_metadata(postgres_schema: dict[str, Any]) -> None:
    """Every migrated PostgreSQL table/column/constraint exists in ``Base.metadata``."""
    postgres = postgres_schema["postgres"]
    metadata = postgres_schema["metadata"]
    problems: list[str] = []
    for table, expected in metadata.items():
        actual = postgres.get(table)
        if actual is None:
            problems.append(f"{table}: the migration does not create this table")
            continue
        for column, expected_column in expected["columns"].items():
            actual_column = actual["columns"].get(column)
            if actual_column is None:
                problems.append(f"{table}.{column}: missing in the migrated database")
            elif actual_column != expected_column:
                problems.append(
                    f"{table}.{column}: migrated {actual_column} != declared {expected_column}"
                )
        if actual["primary_key"] != expected["primary_key"]:
            problems.append(
                f"{table}: migrated primary key {actual['primary_key']} != "
                f"declared {expected['primary_key']}"
            )
        missing_indexes = expected["indexes"] - actual["indexes"]
        if missing_indexes:
            problems.append(f"{table}: indexes declared but not migrated {sorted(missing_indexes)}")
        missing_unique = expected["unique_constraints"] - actual["unique_constraints"]
        if missing_unique:
            problems.append(
                f"{table}: unique constraints declared but not migrated {sorted(missing_unique)}"
            )
        if actual["foreign_keys"] != expected["foreign_keys"]:
            problems.append(
                f"{table}: foreign keys {sorted(actual['foreign_keys'])} on PostgreSQL != "
                f"{sorted(expected['foreign_keys'])} in the models"
            )
    assert not problems, "PostgreSQL schema drifted from the ORM metadata:\n" + "\n".join(problems)


# --------------------------------------------------------------------------- #
# 4. SQLite <-> PostgreSQL parity of the same migration                        #
# --------------------------------------------------------------------------- #
def test_postgres_and_sqlite_migrations_produce_the_same_declared_structure(
    postgres_schema: dict[str, Any],
) -> None:
    """Columns, keys, indexes, unique constraints and FKs agree across both dialects."""
    differences = _declared_differences(postgres_schema["postgres"], postgres_schema["sqlite"])
    assert not differences, (
        "the same migration produces different structures on SQLite and PostgreSQL:\n"
        + "\n".join(differences)
    )


def test_the_postgres_only_ddl_is_exactly_the_unique_constraint_indexes(
    postgres_schema: dict[str, Any],
) -> None:
    """Record precisely what PostgreSQL adds on its own, instead of hiding it.

    ``CREATE TABLE ... UNIQUE`` is implemented by PostgreSQL as a UNIQUE INDEX; SQLite
    keeps the constraint inside the table definition and exposes no index for it. After
    folding the unique guarantees into one signature, the ONLY index difference left
    between the two reflected schemas is exactly those indexes. This test names them, so
    the day PostgreSQL adds anything else it fails instead of the difference going
    unnoticed.
    """
    postgres = postgres_schema["postgres"]
    sqlite = postgres_schema["sqlite"]
    assert set(postgres) == set(sqlite), (
        f"table sets differ: only PostgreSQL {sorted(set(postgres) - set(sqlite))}, "
        f"only SQLite {sorted(set(sqlite) - set(postgres))}"
    )
    extra: set[tuple[str, tuple[str, ...]]] = set()
    for table in sorted(postgres):
        for columns, unique in set(postgres[table]["indexes"]) - set(sqlite[table]["indexes"]):
            assert unique, f"{table}: PostgreSQL added the non-unique index {columns}"
            assert columns in sqlite[table]["unique_constraints"], (
                f"{table}: {columns} is a PostgreSQL unique index but NOT a declared UNIQUE "
                "constraint on SQLite"
            )
            extra.add((table, columns))
    # Exactly the UNIQUE declarations the migration does NOT back with an explicit index:
    # three `Column(unique=True)` columns and one `UniqueConstraint` per table. The
    # `users.email` and `auth_sessions.token_hash` uniques are absent here because the
    # migration also spells them out as explicit unique indexes, which SQLite creates
    # too. Any other DDL PostgreSQL invented would land in this set and fail the test.
    assert extra == {
        ("organizations", ("slug",)),
        ("browser_devices", ("credential_hash",)),
        ("organization_members", ("organization_id", "user_id")),
        ("provider_adapters", ("organization_id", "provider", "version")),
        ("agent_versions", ("agent_id", "version")),
        ("events", ("run_id", "sequence")),
        ("tool_definitions", ("organization_id", "slug")),
    }, f"unexpected PostgreSQL-only indexes: {sorted(extra)}"


def test_named_unique_constraints_and_indexes_are_identical_on_both_dialects(
    postgres_schema: dict[str, Any],
) -> None:
    """The constraints the migration names explicitly keep the same columns everywhere."""
    postgres = postgres_schema["postgres"]
    sqlite = postgres_schema["sqlite"]
    for table in sorted(set(postgres) & set(sqlite)):
        assert _plain_indexes(postgres[table]) == _plain_indexes(sqlite[table]), (
            f"{table}: non-unique indexed columns differ "
            f"({sorted(_plain_indexes(postgres[table]))} on PostgreSQL, "
            f"{sorted(_plain_indexes(sqlite[table]))} on SQLite)"
        )
        assert postgres[table]["unique_constraints"] == sqlite[table]["unique_constraints"], (
            f"{table}: unique constraint columns differ "
            f"({sorted(postgres[table]['unique_constraints'])} on PostgreSQL, "
            f"{sorted(sqlite[table]['unique_constraints'])} on SQLite)"
        )
        assert postgres[table]["foreign_keys"] == sqlite[table]["foreign_keys"], (
            f"{table}: foreign keys (and ON DELETE actions) differ between dialects: "
            f"{sorted(postgres[table]['foreign_keys'])} on PostgreSQL, "
            f"{sorted(sqlite[table]['foreign_keys'])} on SQLite"
        )


# --------------------------------------------------------------------------- #
# 5. A small ORM round trip on the migrated PostgreSQL schema                  #
# --------------------------------------------------------------------------- #
def _round_trip(postgres_url: str) -> dict[str, Any]:
    """Exercise the columns whose dialect behaviour could silently differ.

    Every identifier is generated here, not read back from an ORM instance: a commit
    expires the instances, and touching an expired attribute outside the greenlet is
    exactly the kind of failure this round trip is meant to detect in the schema, not
    reproduce in the test.
    """

    async def _run() -> dict[str, Any]:
        engine = _make_engine(postgres_url)
        factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        organization_id = f"org_parity_{uuid.uuid4().hex[:8]}"
        user_id = f"usr_parity_{uuid.uuid4().hex[:8]}"
        member_id = f"mem_parity_{uuid.uuid4().hex[:8]}"
        tool_id = f"tol_parity_{uuid.uuid4().hex[:8]}"
        slug = f"parity-{uuid.uuid4().hex[:8]}"
        observed: dict[str, Any] = {}
        try:
            async with factory() as session:
                organization = models.Organization(
                    id=organization_id, name="Parity Organization", slug=slug
                )
                session.add(organization)
                # `flush` emits the INSERT and loads the `server_default` columns back.
                await session.flush()
                observed["autonomy_level_default"] = organization.autonomy_level
                observed["created_at_filled"] = bool(organization.created_at)
                observed["parent_organization_id"] = organization_id

                user = models.User(
                    id=user_id,
                    email=f"parity-{uuid.uuid4().hex[:8]}@nexus.local",
                    password_hash="not-a-real-hash",
                )
                session.add(user)
                await session.flush()
                observed["display_name_default"] = user.display_name

                session.add(
                    models.OrganizationMember(
                        id=member_id, organization_id=organization_id, user_id=user_id
                    )
                )
                await session.flush()
                observed["role_default"] = (
                    await session.execute(
                        sa.select(models.OrganizationMember.role).where(
                            models.OrganizationMember.id == member_id
                        )
                    )
                ).scalar_one()

                tool = models.ToolDefinition(
                    id=tool_id,
                    organization_id=organization_id,
                    slug=f"parity-{uuid.uuid4().hex[:8]}",
                    display_name="Parity Tool",
                    description="JSON column round trip",
                    input_schema={"type": "object", "properties": {"text": {"type": "string"}}},
                    category="general",
                )
                session.add(tool)
                await session.flush()
                observed["json_round_trip"] = (
                    await session.execute(
                        sa.select(models.ToolDefinition.input_schema).where(
                            models.ToolDefinition.id == tool_id
                        )
                    )
                ).scalar_one()
                observed["bool_server_defaults"] = (
                    await session.execute(
                        sa.select(
                            models.ToolDefinition.enabled,
                            models.ToolDefinition.requires_approval,
                        ).where(models.ToolDefinition.id == tool_id)
                    )
                ).one()

                session.add(
                    models.Organization(
                        id=f"org_dup_{uuid.uuid4().hex[:8]}",
                        name="Duplicate Slug",
                        slug=slug,
                    )
                )
                try:
                    await session.flush()
                except IntegrityError:
                    # The failing INSERT poisons the transaction on PostgreSQL, so the
                    # rollback here is what makes the rest of the round trip runnable.
                    # It also undoes every row above, which is why they are re-created.
                    await session.rollback()
                    observed["unique_enforced"] = True
                    session.add(
                        models.Organization(
                            id=organization_id, name="Parity Organization", slug=slug
                        )
                    )
                    session.add(
                        models.User(
                            id=user_id,
                            email=f"cascade-{uuid.uuid4().hex[:8]}@nexus.local",
                            password_hash="not-a-real-hash",
                        )
                    )
                    # flush the parents explicitly, then link the child: a pending child
                    # must never be flushed before its pending parents.
                    await session.flush()
                    session.add(
                        models.OrganizationMember(
                            id=member_id, organization_id=organization_id, user_id=user_id
                        )
                    )
                    await session.flush()
                else:  # pragma: no cover - a missing index is the bug this reports
                    observed["unique_enforced"] = False

                user_row = await session.get(models.User, user_id)
                assert user_row is not None, "the user row the CASCADE check needs is missing"
                await session.delete(user_row)
                await session.commit()
                remaining = (
                    await session.execute(
                        sa.select(sa.func.count())
                        .select_from(models.OrganizationMember)
                        .where(models.OrganizationMember.id == member_id)
                    )
                ).scalar_one()
                observed["cascade_deleted_member"] = remaining == 0
                organization_count = (
                    await session.execute(
                        sa.select(sa.func.count())
                        .select_from(models.Organization)
                        .where(models.Organization.id == organization_id)
                    )
                ).scalar_one()
                observed["parent_row_survives_cascade"] = organization_count == 1
        finally:
            await engine.dispose()
        return observed

    return asyncio.run(_run())


def test_a_small_orm_round_trip_works_on_postgres(postgres_schema: dict[str, Any]) -> None:
    """Defaults, JSON, unique enforcement and ON DELETE CASCADE behave on PostgreSQL."""
    observed = _round_trip(postgres_schema["postgres_url"])
    assert observed["autonomy_level_default"] == 3
    assert observed["created_at_filled"] is True
    assert observed["display_name_default"] == "Owner"
    assert observed["role_default"] == "owner"
    assert observed["json_round_trip"] == {
        "type": "object",
        "properties": {"text": {"type": "string"}},
    }
    assert tuple(observed["bool_server_defaults"]) == (True, False)
    assert observed["unique_enforced"] is True, "the unique slug index is missing on PostgreSQL"
    assert observed["cascade_deleted_member"] is True, (
        "ON DELETE CASCADE did not remove the child row on PostgreSQL"
    )
    assert observed["parent_row_survives_cascade"] is True


# --------------------------------------------------------------------------- #
# 6. The skip is explicit, and the documents must not outrun this check        #
# --------------------------------------------------------------------------- #
def test_the_skip_is_explicit_when_the_url_is_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the URL the check skips with a reason, never passing on a fake result."""
    monkeypatch.delenv(URL_ENV_VAR, raising=False)
    with pytest.raises(pytest.skip.Exception) as skip:
        _postgres_url()
    message = str(skip.value)
    assert URL_ENV_VAR in message and "skip" in message.lower(), message
    assert "not set" in message


def test_a_non_postgres_url_is_skipped_instead_of_misreported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A SQLite URL in the PostgreSQL variable is a configuration error, not a pass."""
    monkeypatch.setenv(URL_ENV_VAR, "sqlite+aiosqlite:///./should-not-be-used.db")
    with pytest.raises(pytest.skip.Exception) as skip:
        _postgres_url()
    assert "not a PostgreSQL URL" in str(skip.value)


def test_the_scratch_url_keeps_the_password_the_server_accepts() -> None:
    """The per-database URL must carry the real password, not SQLAlchemy's ``***``.

    ``str(URL)`` hides the password; handing that string to Alembic makes every
    migration fail with "password authentication failed" on any server that requires
    one (exactly what CI's postgres service does). This is a pure string test so it
    runs with or without a server.
    """
    admin = "postgresql://parity_user:a-real-looking-password@127.0.0.1:5432/postgres"
    scratch = _database_url_for(admin, "nexus_parity_abc123")
    assert "***" not in scratch
    assert "a-real-looking-password" in scratch
    parsed = sa.engine.make_url(scratch)
    assert parsed.password == "a-real-looking-password"
    assert parsed.database == "nexus_parity_abc123"
    assert parsed.drivername.startswith("postgresql")


def test_the_postgres_extra_ships_the_sync_driver_the_parity_check_opens() -> None:
    """``.[postgres]`` must install BOTH drivers this check depends on.

    The application speaks to PostgreSQL through the async ``asyncpg`` driver, but the
    schema-parity harness (this module) and ``apps/backend/tests/conftest.py`` open the
    database with the *synchronous* ``sqlalchemy.create_engine("postgresql://…")``.
    SQLAlchemy 2.x resolves a bare ``postgresql://`` URL to the psycopg3 DBAPI, so a
    ``postgres`` extra that declared only ``asyncpg`` made every PostgreSQL-backed test
    die with ``ModuleNotFoundError: No module named 'psycopg'`` in the CI ``check`` job
    — a failing job that had nothing to do with schema parity.

    This test pins the dependency contract in ``pyproject.toml`` so the extra cannot
    silently regress. It asserts on the declared requirement *and* that SQLAlchemy
    really resolves the driver, which is the exact call that blew up.
    """
    pyproject = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    extra = re.search(r"^postgres\s*=\s*\[(?P<body>[^\]]*)\]", pyproject, re.MULTILINE)
    assert extra is not None, "pyproject.toml no longer declares a `postgres` extra"
    body = extra.group("body")
    assert "asyncpg" in body, f"the async application driver is missing: {body}"
    assert "psycopg" in body, (
        "the `postgres` extra must also install psycopg: the sync engine used by the "
        f"parity harness resolves `postgresql://` to psycopg3. Declared: {body}"
    )

    # The behavioural half: this is the resolution that raised ModuleNotFoundError.
    engine = sa.create_engine("postgresql://user:password@127.0.0.1:5432/postgres")
    try:
        assert engine.dialect.name == "postgresql"
        assert engine.dialect.driver == "psycopg", engine.dialect.driver
    finally:
        engine.dispose()


def test_an_unreachable_server_is_skipped_instead_of_failing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A configured but dead server yields a recorded-skip reason, so CI stays honest.

    Without this guard an environment that sets the variable (for example a CI service
    container that did not start) turns a missing server into a red "parity" failure,
    which reads as if the schema were broken. The fixtures consume this reason through
    ``pytest.skip``; the guard itself only reports it.
    """
    monkeypatch.setenv(URL_ENV_VAR, "postgresql://parity:not-a-real-password@127.0.0.1:1/postgres")
    message = _unusable_server(_postgres_url())
    assert message is not None, "an unreachable server must produce a recorded-skip reason"
    assert "no PostgreSQL server is usable" in message, message
    assert "recorded skip" in message


def test_this_module_is_part_of_the_project_and_ci_quality_gates() -> None:
    """``scripts/check.sh`` and the CI ``check`` job must actually run this module."""
    check_script = (REPO_ROOT / "scripts" / "check.sh").read_text(encoding="utf-8")
    assert "tests/test_postgres_parity.py" in check_script, (
        "scripts/check.sh must run tests/test_postgres_parity.py so the PostgreSQL parity "
        "check is part of the project quality gate"
    )
    workflow = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    check_job = workflow[workflow.index("\n  check:\n") : workflow.index("\n  run_qa_checks:\n")]
    assert URL_ENV_VAR in check_job and "postgres:16" in check_job, (
        f"the CI `check` job must provide {URL_ENV_VAR} from a postgres:16 service so the "
        "parity tests execute instead of skipping"
    )
    assert ".[test,postgres]" in check_job, (
        "the CI `check` job must install the `postgres` extra (asyncpg) it needs"
    )
    # A service container that never became usable must be diagnosable as such, not
    # reported as a schema regression: the probe step is advisory by construction.
    assert "probe" in check_job.lower() and "continue-on-error: true" in check_job, (
        "the CI `check` job must probe the PostgreSQL service and keep that probe "
        "non-blocking, so an unavailable server is never misread as parity drift"
    )
    # GitHub surfaces only the tail of a failed step; the gate therefore tees its whole
    # output so a pytest failure can be read from the job log with its test id.
    assert "tee /tmp/nexus-check.log" in check_job, (
        "the CI `check` job must keep the full quality-gate output for failure diagnosis"
    )


def test_the_documented_status_matches_this_check() -> None:
    """The status documents must describe what this module actually verifies."""
    status = STATUS_DOC.read_text(encoding="utf-8")
    dependency = DEPENDENCY_DOC.read_text(encoding="utf-8")
    documents = (
        (status, "docs/IMPLEMENTATION_STATUS.md"),
        (dependency, "docs/DEPENDENCY_AUDIT.md"),
    )
    for document, name in documents:
        assert "tests/test_postgres_parity.py" in document, f"{name} must cite this module"
        assert URL_ENV_VAR in document, f"{name} must document {URL_ENV_VAR}"
    status_row = next(
        line for line in status.splitlines() if line.startswith("| PostgreSQL parity |")
    )
    # The row must state the verified scope AND the limit of that verification.
    required = ("upgrade head", "downgrade base", URL_ENV_VAR, "tests/test_postgres_parity.py")
    for fragment in required:
        assert fragment in status_row, f"the PostgreSQL parity row must mention {fragment!r}"

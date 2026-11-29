"""Contract tests for the one-command local stack (task AATM-d6454199).

The deliverable of this task is that the application runs locally with one
command against a PostgreSQL service, with no extra manual setup, while the
secret hygiene pinned by `tests/acceptance/test_container_config.py` keeps
holding. What only a test can keep from rotting:

* the repository-root `Dockerfile` exists and is byte-identical to
  `infrastructure/docker/backend.Dockerfile` (the path `docker-compose.yml`
  builds), so `docker build .` and the compose build cannot drift;
* `scripts/docker-up.sh --init-only` materializes an environment file from
  `.env.example` with fresh random secrets in the exact shapes the backend
  accepts (two 32-byte hex strings and a real Fernet key), keeps the template
  itself empty, writes the file privately (0600) and never rotates secrets of
  an existing file;
* the launcher really is the one command: it ends in
  `docker compose up --build` and forwards extra arguments (proven against a
  stub `docker` on PATH — no Docker daemon is needed, per AGENTS.md E49);
* every `${VAR:?…}` guard in `docker-compose.yml` points an operator who skips
  the launcher at `./scripts/docker-up.sh`, so the zero-setup path is
  discoverable from the failure itself.
"""

from __future__ import annotations

import base64
import os
import re
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "docker-up.sh"
TEMPLATE = ROOT / ".env.example"
COMPOSE = ROOT / "docker-compose.yml"
ROOT_DOCKERFILE = ROOT / "Dockerfile"
BACKEND_DOCKERFILE = ROOT / "infrastructure" / "docker" / "backend.Dockerfile"

GENERATED_SECRETS = ("POSTGRES_PASSWORD", "NEXUS_JWT_SECRET", "NEXUS_ENCRYPTION_KEY")
REQUIRED_INTERPOLATION = re.compile(r"\$\{([A-Z][A-Z0-9_]+):\?[^}\n]*\}")
REQUIRED_MESSAGE = re.compile(r"\$\{[A-Z][A-Z0-9_]+:\?([^}\n]*)\}")
ANY_INTERPOLATION = re.compile(r"\$\{([A-Z][A-Z0-9_]+)(?::-[^}\n]*)?\}")


def _run(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, env=env, check=True, capture_output=True, text=True)


def _launcher_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    env = dict(os.environ)
    env["NEXUS_ENV_FILE"] = str(tmp_path / ".env")
    env.update(extra)
    return env


def _parse_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        values[name.strip()] = value
    return values


def _compose_code_lines() -> list[str]:
    """`docker-compose.yml` without whole-line comments (compose does not
    interpolate inside a comment)."""
    return [
        line
        for line in COMPOSE.read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith("#")
    ]


# --------------------------------------------------------------------------- #
# The root Dockerfile mirror.
# --------------------------------------------------------------------------- #


def test_root_dockerfile_is_a_byte_identical_mirror_of_the_backend_image() -> None:
    """`docker build .` must build the same backend image the compose stack runs.

    `docker-compose.yml` pins `infrastructure/docker/backend.Dockerfile`
    (contract of tests/acceptance/test_container_config.py), so the root
    `Dockerfile` required by the task exists as a mirror of exactly that image.
    Equality is byte-for-byte: anything else would let the two builds diverge.
    """
    assert ROOT_DOCKERFILE.is_file(), "the root Dockerfile deliverable is missing"
    assert BACKEND_DOCKERFILE.is_file()
    assert ROOT_DOCKERFILE.read_bytes() == BACKEND_DOCKERFILE.read_bytes(), (
        "Dockerfile and infrastructure/docker/backend.Dockerfile have drifted apart; "
        "the root file must stay a byte-identical copy of the image docker-compose.yml builds"
    )


def test_root_dockerfile_builds_the_application_image() -> None:
    text = ROOT_DOCKERFILE.read_text(encoding="utf-8")
    assert "FROM python:3.12-slim" in text
    assert 'CMD ["uvicorn", "backend.app.main:app"' in text, (
        "the root Dockerfile must serve the FastAPI application, not a stub"
    )
    assert "alembic" in (ROOT / "infrastructure" / "docker" / "backend-entrypoint.sh").read_text(
        encoding="utf-8"
    ), "the image entrypoint must migrate the database before serving"


# --------------------------------------------------------------------------- #
# Zero-manual-setup environment provisioning.
# --------------------------------------------------------------------------- #


def test_init_only_materializes_env_with_fresh_secrets(tmp_path: Path) -> None:
    env = _launcher_env(tmp_path)
    result = _run(["bash", str(SCRIPT), "--init-only"], env)
    assert "--init-only" in result.stdout

    env_file = tmp_path / ".env"
    assert env_file.is_file(), "the launcher did not create the environment file"
    values = _parse_env(env_file)

    password, jwt_secret = values["POSTGRES_PASSWORD"], values["NEXUS_JWT_SECRET"]
    for name, value in (("POSTGRES_PASSWORD", password), ("NEXUS_JWT_SECRET", jwt_secret)):
        assert re.fullmatch(r"[0-9a-f]{64}", value), f"{name} is not 32 random bytes as hex"
    fernet_raw = values["NEXUS_ENCRYPTION_KEY"]
    assert len(base64.urlsafe_b64decode(fernet_raw)) == 32, (
        "NEXUS_ENCRYPTION_KEY must be a real Fernet key (urlsafe base64 of 32 bytes)"
    )
    assert len({password, jwt_secret, fernet_raw}) == 3, "the three secrets must be independent"

    # Everything else is carried over from the template unchanged.
    template = _parse_env(TEMPLATE)
    for name, value in template.items():
        if name not in GENERATED_SECRETS:
            assert values[name] == value, f"{name} was altered instead of copied from .env.example"

    # The generated file satisfies every interpolation docker-compose.yml uses,
    # which is what makes `docker compose up` work right after the launcher.
    code = "\n".join(_compose_code_lines())
    used = set(REQUIRED_INTERPOLATION.findall(code)) | set(ANY_INTERPOLATION.findall(code))
    assert used, "docker-compose.yml no longer interpolates anything"
    for name in sorted(used):
        assert values.get(name, "").strip(), f"{name} would still be unset after --init-only"


def test_generated_env_is_private_and_secrets_are_never_rotated(tmp_path: Path) -> None:
    env = _launcher_env(tmp_path)
    _run(["bash", str(SCRIPT), "--init-only"], env)
    env_file = tmp_path / ".env"
    mode = stat.S_IMODE(env_file.stat().st_mode)
    assert mode == 0o600, f".env must not be group/world readable, found {oct(mode)}"

    first = _parse_env(env_file)
    result = _run(["bash", str(SCRIPT), "--init-only"], env)
    assert "already exists" in result.stdout, (
        "a second run must keep the existing file instead of rotating live secrets"
    )
    assert _parse_env(env_file) == first, "an existing .env must never be rewritten"


def test_the_template_keeps_shipping_empty_secrets(tmp_path: Path) -> None:
    """Generation must never write values back into the tracked template."""
    before = TEMPLATE.read_text(encoding="utf-8")
    _run(["bash", str(SCRIPT), "--init-only"], _launcher_env(tmp_path))
    assert TEMPLATE.read_text(encoding="utf-8") == before
    for name in GENERATED_SECRETS:
        assert re.search(rf"^{name}=\s*$", before, re.MULTILINE), (
            f".env.example must keep {name} EMPTY for template users"
        )


# --------------------------------------------------------------------------- #
# The launcher really is the one command.
# --------------------------------------------------------------------------- #


def _stub_docker(tmp_path: Path) -> tuple[dict[str, str], Path]:
    """A PATH-shadowing `docker` that records its invocations (no daemon)."""
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir(exist_ok=True)
    log = tmp_path / "docker-invocations.log"
    stub = stub_bin / "docker"
    stub.write_text('#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$DOCKER_STUB_LOG"\n', encoding="utf-8")
    stub.chmod(0o755)
    env = _launcher_env(
        tmp_path,
        PATH=f"{stub_bin}{os.pathsep}{os.environ.get('PATH', '')}",
        DOCKER_STUB_LOG=str(log),
    )
    return env, log


def test_one_command_runs_docker_compose_up_and_forwards_arguments(tmp_path: Path) -> None:
    env, log = _stub_docker(tmp_path)
    _run(["bash", str(SCRIPT), "-d"], env)

    invocations = [line for line in log.read_text(encoding="utf-8").splitlines() if line]
    assert invocations, "the launcher never invoked docker"
    assert invocations[0] == "compose version", "the launcher must require Compose v2"
    assert invocations[-1] == "compose up --build -d", (
        "the one command must end in `docker compose up --build` with extra args forwarded, "
        f"got {invocations[-1]!r}"
    )
    assert (tmp_path / ".env").is_file(), "the one command must also provision the environment"


def test_init_only_never_touches_docker(tmp_path: Path) -> None:
    env, log = _stub_docker(tmp_path)
    _run(["bash", str(SCRIPT), "--init-only"], env)
    assert not log.exists(), "environment provisioning must not require Docker at all"


def test_guard_messages_point_at_the_zero_setup_launcher() -> None:
    """Every `${VAR:?…}` failure message must name the one-command path."""
    messages = REQUIRED_MESSAGE.findall("\n".join(_compose_code_lines()))
    assert messages, "docker-compose.yml no longer guards any variable"
    for message in messages:
        assert "scripts/docker-up.sh" in message, (
            f"guard message does not tell the operator about the launcher: {message!r}"
        )

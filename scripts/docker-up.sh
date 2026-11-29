#!/usr/bin/env bash
# scripts/docker-up.sh — one-command local stack for NEXUS AGENT OS.
#
#   ./scripts/docker-up.sh            # generate .env (if missing) + build + run
#   ./scripts/docker-up.sh -d         # same, detached
#   ./scripts/docker-up.sh --init-only  # only materialize .env, then exit
#
# What it does, in order:
#   1. Materializes `.env` from `.env.example` when it does not exist yet,
#      filling the three guarded credentials with FRESH RANDOM values
#      (`openssl rand` / `python3 secrets`). An existing `.env` is NEVER
#      touched: secrets are not rotated behind the operator's back.
#      The file is written with umask 077 (mode 600) and stays git- and
#      docker-ignored (`.gitignore` / `.dockerignore`).
#   2. Runs `docker compose up --build` from the repository root, forwarding
#      every extra argument (`-d`, `--force-recreate`, service names, …).
#      `docker-compose.yml` brings up PostgreSQL 16 + backend + frontend with
#      health-gated start order — no manual database setup, ever.
#
# Why this script exists instead of default values in docker-compose.yml:
# the compose file demands `POSTGRES_PASSWORD`, `NEXUS_JWT_SECRET` and
# `NEXUS_ENCRYPTION_KEY` via `${VAR:?…}` so a missing secret FAILS the start
# (see tests/acceptance/test_container_config.py). This wrapper is the
# zero-manual-setup path that keeps that guarantee: it provisions strong
# secrets automatically instead of falling back to a known default.
#
# Extra environment knobs (mainly for tests):
#   NEXUS_ENV_FILE   where to write/read the environment file (default: <repo>/.env)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

ENV_FILE="${NEXUS_ENV_FILE:-$REPO_ROOT/.env}"
TEMPLATE="$REPO_ROOT/.env.example"

die() {
  echo "docker-up: error: $*" >&2
  exit 1
}

usage() {
  sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
}

INIT_ONLY=0
FORWARD=()
for arg in "$@"; do
  case "$arg" in
    --init-only) INIT_ONLY=1 ;;
    -h | --help)
      usage
      exit 0
      ;;
    *) FORWARD+=("$arg") ;;
  esac
done

# --- Secret generation (no dependency beyond openssl OR python3) -------------

gen_hex() {
  # 32 random bytes as 64 hex chars.
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c 'import secrets; print(secrets.token_hex(32))'
  else
    die "need openssl or python3 to generate secrets"
  fi
}

gen_fernet_key() {
  # urlsafe-base64 of 32 random bytes: exactly a Fernet key
  # (backend/app/core/security.py accepts it directly).
  if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'
  elif command -v openssl >/dev/null 2>&1; then
    openssl rand -base64 32 | tr '+/' '-_'
  else
    die "need python3 or openssl to generate the encryption key"
  fi
}

# --- 1. Environment file ----------------------------------------------------

init_env() {
  if [[ -f "$ENV_FILE" ]]; then
    echo "[docker-up] $ENV_FILE already exists — keeping its values (secrets are never rotated automatically)"
    return
  fi
  [[ -f "$TEMPLATE" ]] || die "template $TEMPLATE is missing"
  umask 077
  while IFS= read -r line || [[ -n "$line" ]]; do
    case "$line" in
      POSTGRES_PASSWORD=) printf 'POSTGRES_PASSWORD=%s\n' "$(gen_hex)" ;;
      NEXUS_JWT_SECRET=) printf 'NEXUS_JWT_SECRET=%s\n' "$(gen_hex)" ;;
      NEXUS_ENCRYPTION_KEY=) printf 'NEXUS_ENCRYPTION_KEY=%s\n' "$(gen_fernet_key)" ;;
      *) printf '%s\n' "$line" ;;
    esac
  done <"$TEMPLATE" >"$ENV_FILE"
  echo "[docker-up] wrote $ENV_FILE from .env.example with freshly generated random secrets"
}

init_env

if [[ "$INIT_ONLY" -eq 1 ]]; then
  echo "[docker-up] --init-only: environment is ready, compose not started"
  exit 0
fi

# --- 2. The one command -----------------------------------------------------

command -v docker >/dev/null 2>&1 ||
  die "docker is not installed — install Docker Engine with Compose v2, then re-run"
docker compose version >/dev/null 2>&1 ||
  die "the docker CLI has no 'compose' subcommand — install Docker Compose v2"

echo "[docker-up] docker compose up --build ${FORWARD[*]-}"
exec docker compose up --build ${FORWARD[@]+"${FORWARD[@]}"}

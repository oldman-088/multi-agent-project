#!/usr/bin/env bash
# scripts/check.sh — integrated project quality gate (docs/SPEC.md §9).
#
# Verifies all Python slices in the NEXUS AGENT OS repository:
#   style   — ruff check + ruff format --check (orchestrator, backend, integrations, tests)
#   types   — mypy strict (orchestrator, backend, integrations)
#   tests   — pytest (tests/orchestrator + tests/acceptance, including Alembic reversibility)
#
# Usage:
#   scripts/check.sh            # style + types + tests
#   scripts/check.sh style      # lint + format only
#   scripts/check.sh types      # mypy only
#   scripts/check.sh tests      # pytest only
#
# Environment:
#   PYTHON   interpreter to use (default: python3, or .venv when present)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PYTHON="${PYTHON:-python3}"
if [[ -x ".venv/bin/python" ]]; then PYTHON="$REPO_ROOT/.venv/bin/python"; fi

MODE="${1:-all}"
case "$MODE" in
  all|style|types|tests) ;;
  *)
    echo "usage: scripts/check.sh [all|style|types|tests]" >&2
    exit 2
    ;;
esac

run() {
  local label="$1"; shift
  echo "── ${label} ─────────────────────────────────────────────"
  "$PYTHON" -m "$@"
}

if [[ "$MODE" == "all" || "$MODE" == "style" ]]; then
  run "ruff check (orchestrator, backend, integrations, tests)" ruff check orchestrator backend integrations tests
  run "ruff format --check (orchestrator, backend, integrations, tests)" ruff format --check orchestrator backend integrations tests
fi

if [[ "$MODE" == "all" || "$MODE" == "types" ]]; then
  run "mypy strict (orchestrator, backend, integrations)" mypy orchestrator backend integrations
fi

if [[ "$MODE" == "all" || "$MODE" == "tests" ]]; then
  run "pytest (orchestrator + full-flow acceptance + Alembic cycle)" pytest tests/orchestrator tests/acceptance -q
fi

echo "CHECK PASSED"

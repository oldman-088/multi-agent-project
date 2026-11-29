#!/usr/bin/env bash
# scripts/check.sh — integrated project quality gate (docs/SPEC.md §9).
#
# Verifies all Python slices in the NEXUS AGENT OS repository:
#   style   — ruff check + ruff format --check (orchestrator, backend, integrations, tests)
#   types   — mypy strict (orchestrator, backend, integrations)
#   tests   — pytest (orchestrator, acceptance, spec/deployment conformance, bridge, and black-box API compliance)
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

if [[ -z "${PYTHON:-}" ]]; then
  if [[ -x ".venv/bin/python" ]]; then
    PYTHON="$REPO_ROOT/.venv/bin/python"
  elif command -v python >/dev/null 2>&1; then
    PYTHON="python"
  else
    PYTHON="python3"
  fi
fi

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
  local tmp_log
  tmp_log="$(mktemp)"
  if ! "$PYTHON" -m "$@" >"$tmp_log" 2>&1; then
    cat "$tmp_log"
    if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
      local summary
      summary="$(tail -n 25 "$tmp_log" | tr '\n' ' ' | cut -c1-800)"
      echo "::error title=${label} failed::${summary}"
    fi
    rm -f "$tmp_log"
    exit 1
  fi
  cat "$tmp_log"
  rm -f "$tmp_log"
}

if [[ "$MODE" == "all" || "$MODE" == "style" ]]; then
  run "ruff check (orchestrator, backend, integrations, tests)" ruff check orchestrator backend integrations tests
  run "ruff format --check (orchestrator, backend, integrations, tests)" ruff format --check orchestrator backend integrations tests
fi

if [[ "$MODE" == "all" || "$MODE" == "types" ]]; then
  run "mypy strict (orchestrator, backend, integrations)" mypy orchestrator backend integrations
fi

if [[ "$MODE" == "all" || "$MODE" == "tests" ]]; then
  run "pytest (orchestrator + acceptance + spec/deployment + bridge + black-box compliance + i18n/accessibility)" pytest tests/orchestrator tests/acceptance tests/test_spec_conformance.py tests/test_spec_compliance.py tests/test_deployment_config.py tests/test_browser_bridge_app.py tests/test_i18n_accessibility.py -q
fi

echo "CHECK PASSED"

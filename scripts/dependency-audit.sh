#!/usr/bin/env bash
# scripts/dependency-audit.sh — dependency audit gate (docs/SPEC.md §9).
#
# Runs `scripts/dependency_audit.py`, which:
#   frontend — `npm audit --json` against package-lock.json (the graph `npm ci` installs)
#   backend  — `pip-audit` against pyproject.toml (dependencies + every extra + build reqs)
#
# The run FAILS (non-zero) on any critical/high npm advisory or any Python finding
# that is not covered by a live entry in tests/ci/dependency-audit-baseline.json, and
# also fails when a baseline entry expired. It always writes a record of the audit
# state to build/dependency-audit/report.json + report.md (git-ignored).
#
# Usage:
#   scripts/dependency-audit.sh                # both ecosystems
#   scripts/dependency-audit.sh --skip-node    # backend only
#   scripts/dependency-audit.sh --skip-python  # frontend only
#
# Environment:
#   PYTHON       interpreter that provides pip-audit (default: .venv, then python3)
#   REPORT_DIR   report directory (default: build/dependency-audit)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ -z "${PYTHON:-}" ]]; then
  if [[ -x ".venv/bin/python" ]]; then
    PYTHON="$REPO_ROOT/.venv/bin/python"
  elif command -v python3 >/dev/null 2>&1; then
    PYTHON="python3"
  else
    PYTHON="python"
  fi
fi

REPORT_DIR="${REPORT_DIR:-build/dependency-audit}"

"$PYTHON" scripts/dependency_audit.py --python "$PYTHON" --report-dir "$REPORT_DIR" "$@"

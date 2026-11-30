"""Export the OpenAPI contract from the live FastAPI app to ``backend/openapi.json``.

The contract is generated straight from ``backend.app.main:app`` so it always
reflects the actual routes, schemas, and dependencies of the running
application — never a hand-written copy that can drift out of sync.

Usage:
    python scripts/export_openapi.py
"""

from __future__ import annotations

import json
from pathlib import Path

from backend.app.main import app

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "backend" / "openapi.json"


def main() -> int:
    spec = app.openapi()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(spec, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {OUT} ({len(spec.get('paths', {}))} paths)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

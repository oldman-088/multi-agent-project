"""CLI entry point: ``python -m backend.app.orchestrator`` runs the QA gate.

A dedicated ``__main__`` module avoids the runpy double-import warning that
``python -m backend.app.orchestrator.qa`` triggers (the package ``__init__``
re-exports the ``qa`` module), and gives the merge gate a natural command:
``python -m backend.app.orchestrator --scope orchestrator``.
"""

from __future__ import annotations

import sys

from backend.app.orchestrator.qa import main

if __name__ == "__main__":
    sys.exit(main())

"""Declarative Base export with all ORM models registered."""

from __future__ import annotations

import backend.app.models  # noqa: F401
from backend.app.core.db import Base

__all__ = ["Base"]

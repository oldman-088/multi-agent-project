"""Workflow-engine slice of the AATM backend (``apps/backend`` per docs/SPEC.md §10).

This slice is a **library**, not a second HTTP application: it owns the task-DAG
engine, the atomic task claims and the bounded scheduler
(:mod:`app.workflows`).  The platform surface — the FastAPI app, its schemas,
its models and its Alembic chain — belongs to the backend slice in ``backend/``
and is not touched here.

The slice keeps its own migration chain (``apps/backend/migrations``) with its
own version table, so it can share one database with the platform chain
without either chain reading the other's revisions.
"""

#!/bin/sh
# NEXUS AGENT OS — backend container entrypoint.
#
# Applies pending Alembic migrations, then execs the given command (default:
# uvicorn). `exec` keeps uvicorn as PID 1 so Docker signals reach the app and
# `docker stop` results in a clean shutdown instead of a SIGKILL after 10s.
#
# Why migrations here and not in a separate one-shot service: it is the ordered
# step documented for this stack (`docs/DEPLOYMENT.md` §4.3 of docs/DELIVERY.md),
# it needs no compose-only feature (`service_completed_successfully`), and a
# failed migration must abort the container instead of booting an app against a
# schema it does not have.
#
# Escape hatch for read-only replicas or attach-only deployments:
#   NEXUS_RUN_MIGRATIONS=0   → skip the upgrade step.
set -eu

if [ "${NEXUS_RUN_MIGRATIONS:-1}" = "1" ]; then
    echo "[entrypoint] applying database migrations (alembic upgrade head)"
    # -c points at the checked-in ini; its `script_location` is %(here)s/alembic,
    # so it resolves inside the image regardless of the working directory.
    # The URL itself comes from NEXUS_DATABASE_URL (backend/alembic/env.py).
    alembic -c backend/alembic.ini upgrade head
    echo "[entrypoint] migrations are at head"
else
    echo "[entrypoint] NEXUS_RUN_MIGRATIONS=0 — skipping migrations"
fi

exec "$@"

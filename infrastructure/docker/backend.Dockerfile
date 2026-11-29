# syntax=docker/dockerfile:1
# =============================================================================
# NEXUS AGENT OS — backend image (FastAPI modular monolith, docs/SPEC.md §4.2)
#
# Build context is the REPOSITORY ROOT, because the installable package is the
# root `pyproject.toml` (`[tool.setuptools.packages.find]` includes
# `orchestrator*`, `backend*`, `integrations*`) and because Alembic resolves
# `script_location = %(here)s/alembic` from `backend/alembic.ini`, which needs
# the migration scripts on disk (they are not part of the wheel).
#
#   docker build -f infrastructure/docker/backend.Dockerfile -t nexus-backend .
#
# NO SECRETS ARE BAKED IN. Every protected setting the backend reads comes from
# the environment (see `backend/app/core/config.py`): `NEXUS_DATABASE_URL`,
# `NEXUS_JWT_SECRET`, `NEXUS_ENCRYPTION_KEY`, `NEXUS_ALLOWED_ORIGINS`,
# `NEXUS_ENV`, `NEXUS_DEFAULT_AUTONOMY_LEVEL`, `NEXUS_OLLAMA_URL`,
# `NEXUS_MIN_USERSCRIPT_VERSION`. The image sets exactly one of them —
# `PYTHONPATH=/app`, which is import-path plumbing, not configuration — so it
# can never silently supply a development value that `config.py` would accept
# as a default. `docker-compose.yml` is what makes the credential variables
# required (`${VAR:?}`), so an unset secret fails the start instead of
# silently using the ephemeral development key.
# =============================================================================

FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app

# Unprivileged runtime account: uvicorn never runs as root inside the image.
RUN groupadd --system --gid 10001 nexus \
    && useradd --system --uid 10001 --gid nexus --home-dir /home/nexus --create-home nexus

WORKDIR /app

# `.dockerignore` keeps `.git`, `.env`, `node_modules`, `.venv`, `*.db`, caches
# and test/browser output out of the build context, so neither secrets nor the
# local database can be copied into an image layer by accident.
COPY . .

# `[postgres]` adds `asyncpg`, the driver `backend/app/core/db.py` selects when
# `NEXUS_DATABASE_URL` uses the `postgresql://` / `postgresql+asyncpg://` form
# (`normalize_async_database_url`). SQLite stays the default for local-first
# runs, so the extra is what makes the compose PostgreSQL path work.
RUN pip install --no-cache-dir ".[postgres]"

# `/app/data` is the mount point for operators who override
# `NEXUS_DATABASE_URL` to `sqlite+aiosqlite:////app/data/nexus.db`.
RUN mkdir -p /app/data && chown -R nexus:nexus /app/data /home/nexus \
    && chmod +x /app/infrastructure/docker/backend-entrypoint.sh

USER nexus
EXPOSE 8000

# Readiness = the documented health page. `GET /api/health` runs `SELECT 1` and
# the emergency-stop lookup before answering (`backend/app/main.py`), so a 200
# with `status: ok` proves the process is serving AND the database is reachable.
# Python stdlib only: the slim base image has no curl/wget to install.
HEALTHCHECK --interval=10s --timeout=5s --start-period=45s --retries=12 \
    CMD ["python", "-c", "import json,sys,urllib.request as u; r=u.urlopen('http://127.0.0.1:8000/api/health', timeout=4); sys.exit(0 if r.status == 200 and json.load(r).get('status') == 'ok' else 1)"]

ENTRYPOINT ["/app/infrastructure/docker/backend-entrypoint.sh"]
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]

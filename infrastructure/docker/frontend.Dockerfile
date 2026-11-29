# syntax=docker/dockerfile:1
# =============================================================================
# NEXUS AGENT OS — frontend image (React + Vite + TypeScript)
#
# Build context is the REPOSITORY ROOT: the locked dependency manifest
# (`package.json` + `package-lock.json`), `tsconfig.json` and `vite.config.ts`
# all live there, and `vite.config.ts` sets `root: 'frontend'`.
#
#   docker build -f infrastructure/docker/frontend.Dockerfile -t nexus-frontend .
#
# The runtime stage serves the ALREADY-BUILT bundle with `vite preview`
# (`vite.config.ts` → `preview`), which also proxies `/api` and `/ws` to
# `API_BASE_URL`. That is what lets the frontend keep using relative API URLs
# (AGENTS.md §6) instead of hard-coding a host. It is a preview server, not a
# hardened static host: TLS, compression and rate limiting belong in front of it.
#
# No secret is read at build time: the frontend has no API-key path, and the
# only build-time value is the default proxy target, overridable at runtime.
# =============================================================================

# --- Stage 1: install + production build -----------------------------------
FROM node:20-alpine AS build

WORKDIR /src

# The devDependency tree contains Playwright, whose npm postinstall downloads
# browsers. This image only needs `vite` (to build, then to serve), and the
# Playwright suite runs on the host/CI runner — never inside this image — so the
# download is skipped: a faster build with one less external dependency to
# reach at build time.
ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1

# Manifests first, so a source-only edit reuses the cached node_modules layer.
COPY package.json package-lock.json ./
RUN npm ci

COPY tsconfig.json vite.config.ts ./
COPY frontend/ ./frontend/

# `vite build` fails the build on a broken bundle, so an image that ships is a
# image whose frontend actually compiles (same command as CI `npm run build`).
RUN npm run build

# --- Stage 2: runtime -------------------------------------------------------
FROM node:20-alpine AS runtime

ENV NODE_ENV=production \
    HOME=/tmp \
    API_BASE_URL=http://backend:8000

# The workdir has to belong to `node` too, not just the copied trees: when the
# config is TypeScript, Vite transpiles it and writes the temporary
# `vite.config.ts.timestamp-*.mjs` NEXT TO `vite.config.ts`, i.e. into `/src`.
# A root-owned `/src` makes `vite preview` die with
# `EACCES: permission denied, open '/src/vite.config.ts.timestamp-….mjs'`
# (exactly what the first `containers` CI run showed).
RUN mkdir -p /src && chown node:node /src
WORKDIR /src

# `--chown` is not cosmetic: Vite writes its dep-cache under
# `<root>/node_modules/.vite` (root = `frontend`), so a root-owned tree would
# make `vite preview` die with EACCES on the first request. Chowning during the
# copy keeps it a single layer (a `RUN chown -R` would duplicate the tree).
COPY --chown=node:node --from=build /src/package.json /src/package-lock.json ./
COPY --chown=node:node --from=build /src/vite.config.ts /src/tsconfig.json ./
# `vite` itself is a devDependency (it is the server being run), so the runtime
# stage keeps the installed tree instead of re-resolving anything.
COPY --chown=node:node --from=build /src/node_modules ./node_modules
COPY --chown=node:node --from=build /src/frontend ./frontend

# `node` is the unprivileged account the official node images already define.
USER node

EXPOSE 3000

# The page is served from the image, so the health check asks the container
# itself for its own root document: proves the static bundle is being served.
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=12 \
    CMD ["sh", "-c", "wget -q -O /dev/null http://127.0.0.1:3000/ || exit 1"]

CMD ["node", "node_modules/vite/bin/vite.js", "preview", "--host", "0.0.0.0", "--port", "3000"]

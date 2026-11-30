#!/usr/bin/env bash
# Integration smoke checks for PostgreSQL backup/restore and TLS termination.
# Runs only in the containers CI job, against its disposable compose stack.
set -euo pipefail

: "${TLS_PROXY_IMAGE:=nginx:alpine}"
backup="$(mktemp "${TMPDIR:-/tmp}/nexus-pg-XXXXXX.dump")"
cert_dir="$(mktemp -d "${TMPDIR:-/tmp}/nexus-tls-XXXXXX")"
restore_db="nexus_restore_check"
tls_container="nexus-ci-tls-proxy"
cleanup() {
  docker rm -f "$tls_container" >/dev/null 2>&1 || true
  docker compose exec -T db dropdb -U nexus --if-exists "$restore_db" >/dev/null 2>&1 || true
  rm -f "$backup"
  rm -rf "$cert_dir"
}
trap cleanup EXIT

# Seed one durable record into the migrated PostgreSQL schema; dump it and restore
# into a separate database to prove that data as well as schema survives the cycle.
marker="ci-restore-$(date +%s)-${RANDOM}"
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U nexus -d nexus \
  -c "INSERT INTO organizations (id, name, slug, autonomy_level, created_at) VALUES ('$marker', 'CI restore probe', '$marker', 3, '2026-11-30T00:00:00Z')"
docker compose exec -T db pg_dump -U nexus -Fc nexus > "$backup"
test -s "$backup"
docker compose exec -T db createdb -U nexus "$restore_db"
docker compose exec -T db pg_restore -U nexus -d "$restore_db" < "$backup"
restored="$(docker compose exec -T db psql -v ON_ERROR_STOP=1 -U nexus -d "$restore_db" -tA \
  -c "SELECT count(*) FROM organizations WHERE id = '$marker'")"
[[ "$restored" == "1" ]]
echo ":: PostgreSQL custom-format dump/restore: restored seeded row in $restore_db"

# Run the shipped backend entrypoint against the restored, populated database.
# Its default behavior is `alembic upgrade head`; `true` replaces only the
# long-running web server command. This proves the migration command completes
# against the restored data and leaves the seeded record intact.
backend_container="$(docker compose ps -q backend)"
database_url="$(docker inspect "$backend_container" --format '{{range .Config.Env}}{{println .}}{{end}}' \
  | sed -n 's/^NEXUS_DATABASE_URL=//p')"
[[ "$database_url" == */nexus ]]
restore_url="${database_url%/nexus}/${restore_db}"
docker compose run --rm --no-deps -e NEXUS_DATABASE_URL="$restore_url" backend true
restored_after_migration="$(docker compose exec -T db psql -v ON_ERROR_STOP=1 -U nexus -d "$restore_db" -tA \
  -c "SELECT count(*) FROM organizations WHERE id = '$marker'")"
[[ "$restored_after_migration" == "1" ]]
revision="$(docker compose exec -T db psql -v ON_ERROR_STOP=1 -U nexus -d "$restore_db" -tA \
  -c 'SELECT version_num FROM alembic_version')"
[[ "$revision" == "0001_initial_schema" ]]
echo ":: Alembic upgrade head on populated restored database: revision $revision; seeded row retained"

# Terminate TLS in an ephemeral Nginx proxy on the compose network and request
# the real frontend->backend health route through it. The self-signed certificate
# is test-only and never trusted or used outside this CI job.
openssl req -x509 -newkey rsa:2048 -nodes -days 1 \
  -keyout "$cert_dir/key.pem" -out "$cert_dir/cert.pem" \
  -subj '/CN=localhost' >/dev/null 2>&1
cat > "$cert_dir/default.conf" <<'NGINX'
server {
  listen 443 ssl;
  ssl_certificate /etc/nginx/cert.pem;
  ssl_certificate_key /etc/nginx/key.pem;
  location / { proxy_pass http://frontend:3000; }
}
NGINX
network="$(docker inspect "$(docker compose ps -q frontend)" \
  --format '{{range $name, $config := .NetworkSettings.Networks}}{{$name}}{{end}}')"
test -n "$network"
docker run -d --name "$tls_container" --network "$network" \
  -p 127.0.0.1:8443:443 \
  -v "$cert_dir/default.conf:/etc/nginx/conf.d/default.conf:ro" \
  -v "$cert_dir/cert.pem:/etc/nginx/cert.pem:ro" \
  -v "$cert_dir/key.pem:/etc/nginx/key.pem:ro" \
  "$TLS_PROXY_IMAGE" >/dev/null
for attempt in $(seq 1 30); do
  if curl --insecure --fail --silent https://127.0.0.1:8443/api/health > "$cert_dir/health.json"; then
    break
  fi
  sleep 1
done
python - "$cert_dir/health.json" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as stream:
    health = json.load(stream)
assert health.get("status") == "ok", health
assert health.get("database") == "ok", health
PY
echo ':: TLS reverse-proxy request to /api/health: HTTPS 200, backend and PostgreSQL healthy'

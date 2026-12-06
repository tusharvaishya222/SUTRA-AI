#!/bin/sh
# Container entrypoint for the M3 single-origin image.
set -eu

# Fresh, seeded SQLite on every start (pending actions, audit log and telemetry reset).
cp /app/seed/sutra.db /tmp/sutra.db
mkdir -p /tmp/artifacts

# Mock enterprise services: loopback only, never reachable from outside the container.
uv run --directory /app/mock-services --no-sync \
  uvicorn app.main:app --host 127.0.0.1 --port 8010 --log-level warning &

# Wait (max ~10 s) until the mocks answer, so the first tool call cannot race them.
i=0
until python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/inspection/state', timeout=1)" 2>/dev/null; do
  i=$((i + 1)); [ "$i" -ge 20 ] && break; sleep 0.5
done

exec uv run --directory /app/backend --no-sync \
  uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8080}" --proxy-headers --forwarded-allow-ips='*'

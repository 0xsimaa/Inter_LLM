#!/bin/sh
# Start the API on loopback only. Usage: AGENT_PROJECT_ROOTS=/path/to/projects scripts/run_local.sh
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
: "${AGENT_PROJECT_ROOTS:?set AGENT_PROJECT_ROOTS to the directory that contains the projects you want to register}"
export AGENT_COOKIE_SECURE="${AGENT_COOKIE_SECURE:-0}"   # plain http on loopback; use 1 behind TLS
cd "$ROOT/backend"
exec "$ROOT/.venv/bin/python" -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port "${AGENT_PORT:-8100}" --no-server-header

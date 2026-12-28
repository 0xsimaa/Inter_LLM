#!/bin/sh
# InterLLM installer entry point. Runs as YOUR user (it refuses root); no sudo, no system packages, nothing piped from the network.
set -eu
cd "$(dirname "$0")"
PY=""
for c in python3.14 python3.13 python3.12 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then PY="$(command -v "$c")"; break; fi
done
[ -n "$PY" ] || { echo "InterLLM needs Python 3.12 or newer on your PATH (no other system change is required)." >&2; exit 2; }
exec "$PY" -I -B scripts/install/install.py "$@"

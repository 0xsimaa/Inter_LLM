#!/bin/sh
# llama-server in ROUTER mode on loopback: one model resident at most, unloadable on demand (POST /models/unload)
# so the runner's memory admission can evict it. Conservative CPU settings: 1 slot, 4096 ctx.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; D="${AGENT_DATA_DIR:-$ROOT/data}"
BIN="$D/runtime/llama.cpp/src/build/bin"
LD_LIBRARY_PATH="$BIN" exec "$BIN/llama-server" --models-dir "$D/models" --models-max 1 \
  --host 127.0.0.1 --port 8089 -c 4096 -np 1 -t 4 --no-webui

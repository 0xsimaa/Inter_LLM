#!/bin/sh
# Build llama-server from a pinned llama.cpp commit into data/runtime (repo-local, no system changes).
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
COMMIT=7b923e60af99239b876f33c192b736623ab573cf   # tag v1.2.0
DEST="${AGENT_DATA_DIR:-$ROOT/data}/runtime/llama.cpp"
mkdir -p "$DEST"; cd "$DEST"
if [ ! -d src/.git ]; then git init --quiet src; git -C src remote add origin https://github.com/ggml-org/llama.cpp; fi
cd src
git fetch --quiet --depth 1 origin "$COMMIT"
git checkout --quiet FETCH_HEAD
[ "$(git rev-parse HEAD)" = "$COMMIT" ] || { echo "commit mismatch" >&2; exit 1; }
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=ON -DLLAMA_CURL=OFF -DLLAMA_BUILD_UI=OFF -DLLAMA_SERVER_WEBUI=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=ON >/dev/null
nice -n 10 cmake --build build --target llama-server -j3
echo "built: $DEST/src/build/bin/llama-server"

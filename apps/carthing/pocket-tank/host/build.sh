#!/bin/bash
# Build the Car Thing Pocket Tank helper (Linux / Pi).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here"
if ! command -v gcc >/dev/null 2>&1; then
  echo "gcc is required to build tankhost" >&2
  exit 1
fi
if ! command -v make >/dev/null 2>&1; then
  echo "make is required to build tankhost" >&2
  exit 1
fi
make -j"$(nproc 2>/dev/null || echo 2)"
echo "built $here/tankhost"

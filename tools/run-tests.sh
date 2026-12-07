#!/bin/sh
# Run the host test suites. Python needs Pillow (see requirements-dev.txt).
# Usage: tools/run-tests.sh [python]      e.g. tools/run-tests.sh .venv/bin/python
# Native tests run in Docker on macOS (tools/Dockerfile.build); the playback service tests need
# `tools/build.sh host` first.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PY=${1:-${PYTHON:-python3}}
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$ROOT/app:$ROOT/backend"
status=0
echo "== Python tests (app, engine, backend)"
"$PY" -m unittest discover -s "$ROOT/tests/python" -t "$ROOT/tests/python" || status=1
if [ "${SKIP_NATIVE:-0}" != 1 ] && [ -x "$ROOT/tests/native/run.sh" ]; then   # SKIP_NATIVE=1: CI runs them separately
  echo "== Native tests"; "$ROOT/tests/native/run.sh" || status=1
fi
if [ -x "$ROOT/loader/tests/run-all.sh" ]; then
  echo "== Loader tests"; sh "$ROOT/loader/tests/run-all.sh" || status=1
fi
exit $status

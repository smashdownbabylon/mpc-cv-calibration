#!/bin/sh
# Run the host test suites. Python needs Pillow (see requirements-dev.txt).
# Usage: tools/run-tests.sh [python]      e.g. tools/run-tests.sh .venv/bin/python
# Native tests run in Docker on macOS (tools/Dockerfile.build); the correction table tests need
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
echo "== Setup for Hooky"; sh "$ROOT/tests/hooks/run.sh" || status=1
exit $status

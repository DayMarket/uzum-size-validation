#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ -x "$ROOT/.venv/bin/python" ]; then
    PYTHON="$ROOT/.venv/bin/python"
else
    PYTHON=${PYTHON:-$(command -v python3.12 || command -v python3)}
fi
export PYTHONPATH="$ROOT/src"
exec "$PYTHON" -B -m size_validation "$@"

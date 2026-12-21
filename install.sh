#!/bin/sh
set -eu
cd "$(dirname "$0")"
PYTHON=${PYTHON:-$(command -v python3.12 || command -v python3)}
if [ -x .venv/bin/python ]; then PYTHON=.venv/bin/python; fi
"$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3,12) else "Python 3.12+ required")'
export PYTHONPATH="$PWD/src"
case "${1:---check}" in
 --install)
   if [ ! -x .venv/bin/python ]; then "$PYTHON" -m venv .venv; fi
   .venv/bin/python -m pip install -e '.[dwh]'
   .venv/bin/python -m size_validation doctor ;;
 --test) "$PYTHON" -B -m unittest discover -s tests -v ;;
 --check) "$PYTHON" -B -m size_validation doctor ;;
 --demo) shift; "$PYTHON" -B -m size_validation demo "$@" ;;
 *) echo "sh install.sh [--install|--check|--test|--demo]" >&2; exit 2 ;;
esac

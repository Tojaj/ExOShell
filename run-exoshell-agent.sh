#!/usr/bin/bash
# Development and compatibility entry point: runs the launcher from this
# checkout without installing it. The installed command is `exoshell`.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m exoshell agent "$@"

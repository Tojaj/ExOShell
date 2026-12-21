#!/usr/bin/bash
# Build the base image from this checkout and the machine-local ownership layer.
# Development convenience; installed users run `exoshell image build`.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
exec "$ROOT/bin/exoshell" image build --from-checkout "$@"

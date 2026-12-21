#!/usr/bin/bash
# Build the base image from this checkout. Development convenience; installed
# users run `exoshell image pull`. Select the result with
# `--image localhost/exoshell-base:latest`.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
exec podman build --tag localhost/exoshell-base:latest "$ROOT/sandboxes/exoshell-base" "$@"

#!/usr/bin/env bash
# Everything that CI checks. Tests that need a database or the models say so if they are skipped.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
ruff format --check .
ruff check .
mypy
pytest "$@"

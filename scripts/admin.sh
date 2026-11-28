#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ "$#" -eq 0 ]]; then set -- create-admin; fi
exec python3 scripts/cli.py "$@"

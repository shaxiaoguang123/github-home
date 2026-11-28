#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $# -eq 1 && "$1" != --* ]]; then
  exec python3 scripts/cli.py restore --file "$1"
fi
exec python3 scripts/cli.py restore "$@"

#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
node -e 'if (Number(process.versions.node.split(".")[0]) < 20) throw new Error("Node.js 20.19+ required; 22/24 recommended")'
command -v pnpm >/dev/null || { echo 'Install pnpm 10 first: corepack enable && corepack prepare pnpm@10.11.0 --activate'; exit 1; }
uv sync --locked
pnpm --dir frontend install --frozen-lockfile
uv run --locked python scripts/cli.py init-db
printf '\nSetup complete. Run scripts/dev.sh or scripts/build.sh followed by scripts/start.sh.\nCreate your administrator in the first-run page; no default password is configured.\n'

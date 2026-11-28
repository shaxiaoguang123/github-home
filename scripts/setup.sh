#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -c 'import sys; assert (3,11) <= sys.version_info < (3,14), "Use Python 3.11–3.13; Python 3.12 is tested"'
node -e 'if (Number(process.versions.node.split(".")[0]) < 20) throw new Error("Node.js 20.19+ required; 22/24 recommended")'
command -v pnpm >/dev/null || { echo 'Install pnpm 10 first: corepack enable && corepack prepare pnpm@10.11.0 --activate'; exit 1; }
if command -v uv >/dev/null; then
  [[ -x .venv/bin/python ]] || uv venv --python python3 .venv
  uv pip install --python .venv/bin/python -r backend/requirements.lock
else
  [[ -x .venv/bin/python ]] || python3 -m venv .venv
  .venv/bin/python -m pip install -r backend/requirements.lock
fi
pnpm --dir frontend install --frozen-lockfile
.venv/bin/alembic -c backend/alembic.ini upgrade head
printf '\nSetup complete. Run scripts/dev.sh or scripts/build.sh followed by scripts/start.sh.\nCreate your administrator in the first-run page; no default password is configured.\n'

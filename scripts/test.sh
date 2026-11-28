#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/ruff check backend
OCR_WORKER_ENABLED=0 .venv/bin/pytest backend/tests -m 'not ocr' -q
pnpm --dir frontend typecheck
pnpm --dir frontend lint
pnpm --dir frontend test
pnpm --dir frontend build
if [[ "${1:-}" == '--e2e' ]]; then
  pnpm --dir frontend exec playwright test
fi
if [[ "${1:-}" == '--ocr' ]]; then
  OCR_WORKER_ENABLED=0 .venv/bin/pytest backend/tests -m ocr -v
fi

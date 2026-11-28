#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/python - <<'PY'
from rapidocr_onnxruntime import RapidOCR
RapidOCR()
print('CPU OCR detector, direction classifier and Chinese/English recognizer loaded locally.')
PY

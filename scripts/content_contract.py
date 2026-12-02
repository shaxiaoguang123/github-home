"""Regenerate the editor and search TypeScript contracts from FastAPI's OpenAPI.

Run with uv from the repository root; --check verifies drift without a download.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "frontend/src/lib/content-contract.d.ts"


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--check", action="store_true")
    check = args.parse_args().check
    with tempfile.TemporaryDirectory(prefix="margin-contract-") as temporary:
        os.environ["WORKSPACE_DATA_DIR"] = temporary
        os.environ["DATABASE_URL"] = f"sqlite:///{Path(temporary) / 'schema.sqlite3'}"
        sys.path.insert(0, str(ROOT / "backend"))
        from app.main import app

        spec = app.openapi()
        names = ("ContentIn", "ContentPatch", "SearchHit", "SearchResult")
        data = {
            "openapi": spec["openapi"],
            "info": {"title": "Margin content and search", "version": "1"},
            "paths": {},
            "components": {"schemas": {n: spec["components"]["schemas"][n] for n in names}},
        }
        raw = json.dumps(data, ensure_ascii=False, sort_keys=True)
        stamp = "// OpenAPI SHA-256: " + hashlib.sha256(raw.encode()).hexdigest() + "\n"
        if check:
            if not TARGET.exists() or not TARGET.read_text().startswith(stamp):
                raise SystemExit("Content/search schema changed: uv run python scripts/content_contract.py")
            return
        source = Path(temporary) / "openapi.json"
        generated = Path(temporary) / "content.d.ts"
        source.write_text(raw, encoding="utf-8")
        subprocess.run(
            [
                shutil.which("pnpm") or "pnpm",
                "dlx",
                "openapi-typescript@7.10.1",
                str(source),
                "--output",
                str(generated),
            ],
            cwd=temporary,
            check=True,
        )
        TARGET.write_text(stamp + generated.read_text(), encoding="utf-8")


if __name__ == "__main__":
    main()

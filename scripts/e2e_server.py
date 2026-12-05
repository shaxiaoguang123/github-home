#!/usr/bin/env python3
"""Start an isolated real production app for the Playwright test runner."""
import os
import shutil
import sys
from pathlib import Path

if __name__ == '__main__':
    root=Path(__file__).resolve().parents[1]
    os.chdir(root)
    # Only this hard-coded disposable service directory may be reset. Refuse
    # symbolic links so E2E cleanup can never follow one into personal data.
    data_root=root/'data'
    legacy='--legacy-research' in sys.argv
    isolated=data_root/('e2e-legacy-research' if legacy else 'e2e-service')
    if data_root.is_symlink() or isolated.is_symlink() or isolated.resolve().parent != data_root.resolve():
        raise RuntimeError('Unsafe E2E service directory; refusing cleanup')
    if isolated.exists():
        shutil.rmtree(isolated)
    isolated.mkdir(parents=True)
    environment=os.environ.copy()
    environment["MARGIN_LEGACY_RESEARCH"]="1" if legacy else "0"
    environment['WORKSPACE_DATA_DIR']=str(isolated)
    environment['PYTHONPATH']=str(root/'backend')
    environment['OCR_WORKER_ENABLED']=os.getenv('E2E_OCR_WORKER','1')
    # An explicit URL prevents the user's .env from redirecting tests to their live database.
    environment['DATABASE_URL']=f"sqlite:///{isolated / 'workspace.sqlite3'}"
    os.execve(sys.executable,[sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8141' if legacy else '8137'],environment)

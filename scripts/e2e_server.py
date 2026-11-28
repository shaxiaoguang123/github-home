#!/usr/bin/env python3
"""Start an isolated real production app for the Playwright test runner."""
import os
import subprocess
import sys
from pathlib import Path

if __name__ == '__main__':
    root=Path(__file__).resolve().parents[1]
    os.chdir(root)
    environment=os.environ.copy()
    environment['WORKSPACE_DATA_DIR']=str(root/'data/e2e-service')
    environment['PYTHONPATH']=str(root/'backend')
    environment['OCR_WORKER_ENABLED']=os.getenv('E2E_OCR_WORKER','1')
    environment.pop('DATABASE_URL',None)
    subprocess.run([str(root/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],env=environment,check=True)
    os.execve(sys.executable,[sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8137'],environment)

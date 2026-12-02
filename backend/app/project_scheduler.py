"""Run optional repository version checks in one local process, fenced by restore."""

import os
import subprocess
import sys
from pathlib import Path
from threading import Event

from filelock import FileLock, Timeout

from .config import DATA_DIR
from .projects import scheduled_checks

_process = None


def start_worker():
    global _process
    if os.getenv("WORKSPACE_TESTING") == "1" or (_process and _process.poll() is None):
        return
    _process = subprocess.Popen(
        [sys.executable, "-m", "app.project_scheduler"], cwd=Path(__file__).resolve().parents[1]
    )


def stop_worker():
    global _process
    if _process and _process.poll() is None:
        _process.terminate()
        _process.wait()
    _process = None


if __name__ == "__main__":
    try:
        with FileLock(DATA_DIR / ".version-check.lock", timeout=0):
            scheduled_checks(Event())
    except Timeout:
        pass

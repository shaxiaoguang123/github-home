"""Hold new model admissions while local persistence is unavailable."""

import errno
import logging
import os
import sqlite3
import threading
from time import sleep

from sqlalchemy.exc import DBAPIError

from .config import DATA_DIR

READY = DATA_DIR / ".model-storage-ready"
BLOCKED = DATA_DIR / ".model-storage-blocked"
_lock = threading.Lock()
_waiting = 0


def unavailable(exc):
    if isinstance(exc, DBAPIError):
        exc = exc.orig
    code = getattr(exc, "sqlite_errorcode", 0) or 0
    return (code & 255) in (sqlite3.SQLITE_FULL, sqlite3.SQLITE_IOERR, sqlite3.SQLITE_READONLY) or (
        isinstance(exc, OSError)
        and exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", 122), errno.EROFS, errno.EIO)
    )


def blocked():
    return bool(_waiting) or BLOCKED.exists()


def _signal(waiting):
    # Pre-create an empty marker so the API can see a pause even on a full volume.
    # In-process admission stays closed if even a rename fails.
    try:
        if waiting:
            if not BLOCKED.exists():
                os.replace(READY, BLOCKED)
        elif BLOCKED.exists():
            os.replace(BLOCKED, READY)
        elif not READY.exists():
            READY.touch(mode=0o600)
    except OSError:
        logging.warning("Cannot publish storage status")


def ready():
    # Only the worker owning the process lock may clear a stale status marker.
    with _lock:
        if not _waiting:
            _signal(False)


def retry(operation, *args, **kwargs):
    """Retry only idempotent local operations. Never wrap a provider call."""
    global _waiting
    held = False
    delay = 2
    try:
        while True:
            try:
                return operation(*args, **kwargs)
            except Exception as exc:
                if not unavailable(exc):
                    raise
                if not held:
                    with _lock:
                        held = True
                        _waiting += 1
                        _signal(True)
                    logging.error("Storage unavailable, retaining local work (%s)", type(exc).__name__)
                sleep(delay)
                delay = min(30, delay * 2)
    finally:
        if held:
            with _lock:
                _waiting -= 1
                if not _waiting:
                    _signal(False)

"""Drain in-flight requests (including streamed bodies) before replacing the local database."""

import asyncio
from contextlib import asynccontextmanager

from filelock import FileLock

from .config import DATA_DIR


def service_lock():
    return FileLock(DATA_DIR / ".workspace-service.lock", timeout=0)


class RequestBarrier:
    def __init__(self):
        self.admission = asyncio.Lock()
        self.writes = asyncio.Lock()
        self.empty = asyncio.Event()
        self.empty.set()
        self.active = 0

    @asynccontextmanager
    async def request(self, *, write):
        if write:
            async with self.writes:
                yield
            return
        async with self.admission:
            self.active += 1
            self.empty.clear()
        try:
            yield
        finally:
            self.active -= 1
            if not self.active:
                self.empty.set()

    @asynccontextmanager
    async def drain_readers(self):
        # Called only inside the serialized, authenticated restore POST, after its upload.
        async with self.admission:
            await self.empty.wait()
            yield


class MaintenanceMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api/"):
            return await self.app(scope, receive, send)
        gate = scope["app"].state.request_barrier
        # The prompt catalog lazily creates the first immutable revision on a private GET.
        write = (
            scope["method"] not in ("GET", "HEAD", "OPTIONS")
            or path.rstrip("/") == "/api/ai/prompts"
            or path.startswith("/api/ai/prompts/")
        )
        async with gate.request(write=write):
            await self.app(scope, receive, send)

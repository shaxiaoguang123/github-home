"""Request resource limits also cover chunked bodies without Content-Length."""

import json

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse


class BodyLimitExceeded(HTTPException):
    pass


class BodySizeLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if path.startswith("/api/backup/"):
            limit = 513 * 1024 * 1024
        elif path in ("/api/files", "/api/import", "/api/files/", "/api/import/"):
            limit = 51 * 1024 * 1024
        else:
            limit = 8 * 1024 * 1024
        headers = Headers(scope=scope)
        length = headers.get("content-length")
        if length and (not length.isdigit() or int(length) > limit):
            await JSONResponse(
                {"detail": "请求体超过此接口的容量限制"},
                status_code=413,
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        size = 0
        started = False
        exceeded = False
        replacement_sent = False
        replacement = json.dumps({"detail": "请求体超过此接口的容量限制"}, ensure_ascii=False).encode("utf-8")

        async def bounded_receive():
            nonlocal size, exceeded
            message = await receive()
            if message["type"] == "http.request":
                size += len(message.get("body", b""))
                if size > limit:
                    exceeded = True
                    raise BodyLimitExceeded(status_code=413, detail="请求体超过此接口的容量限制")
            return message

        async def tracked_send(message):
            nonlocal started, replacement_sent
            if message["type"] == "http.response.start":
                started = True
                if exceeded:
                    message = {
                        **message,
                        "status": 413,
                        "headers": [
                            (b"content-type", b"application/json; charset=utf-8"),
                            (b"content-length", str(len(replacement)).encode()),
                            (b"cache-control", b"no-store"),
                        ],
                    }
            elif message["type"] == "http.response.body" and exceeded:
                if replacement_sent:
                    return
                replacement_sent = True
                message = {"type": "http.response.body", "body": replacement, "more_body": False}
            await send(message)

        try:
            await self.app(scope, bounded_receive, tracked_send)
        except BodyLimitExceeded:
            if not started:
                await JSONResponse(
                    {"detail": "请求体超过此接口的容量限制"},
                    status_code=413,
                    headers={"Cache-Control": "no-store"},
                )(scope, receive, send)

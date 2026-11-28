from collections import defaultdict, deque
from threading import Lock
import time
from typing import Dict

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import settings

# ponytail: in-memory per-IP sliding window rate limiter (single-worker ceiling; swap to Redis on multi-replica deploy)
_RATE_BUCKETS: Dict[str, deque] = defaultdict(deque)
_RATE_LOCK = Lock()


def reset_rate_limits_for_tests() -> None:
    with _RATE_LOCK:
        _RATE_BUCKETS.clear()


def _check_rate_limit(bucket_key: str, limit: int, window_sec: int = 60) -> bool:
    if limit <= 0:
        return True
    now = time.time()
    with _RATE_LOCK:
        if len(_RATE_BUCKETS) > 10000:
            stale = [k for k, v in _RATE_BUCKETS.items() if not v or now - v[-1] > window_sec]
            for k in stale:
                del _RATE_BUCKETS[k]
        q = _RATE_BUCKETS[bucket_key]
        while q and now - q[0] > window_sec:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
    return True


class SecurityMiddleware:
    """Pure ASGI middleware enforcing body-size limits, route rate limits, and baseline HTTP security headers."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "GET").upper()
        headers = Headers(scope=scope)
        client = scope.get("client")
        ip = client[0] if client else "unknown"

        # 1. Rate limiting on sensitive auth and chat routes
        if method == "POST":
            if path.endswith("/auth/login") or path.endswith("/admin/login"):
                if not _check_rate_limit(f"auth:{ip}:{path}", settings.AUTH_RATE_LIMIT_PER_MIN):
                    resp = JSONResponse(
                        status_code=429,
                        content={"detail": "Rate limit exceeded. Please wait before retrying."},
                        headers={"Retry-After": "60"},
                    )
                    await resp(scope, receive, send)
                    return
            elif path.endswith("/messages") or path.endswith("/feedback"):
                if not _check_rate_limit(f"chat:{ip}", settings.CHAT_RATE_LIMIT_PER_MIN):
                    resp = JSONResponse(
                        status_code=429,
                        content={"detail": "Chat rate limit exceeded. Please slow down."},
                        headers={"Retry-After": "60"},
                    )
                    await resp(scope, receive, send)
                    return

        # 2. Body size guard on write methods (header pre-check + streaming chunk counter)
        wrapped_receive = receive
        if method in {"POST", "PUT", "PATCH"}:
            is_sensitive = (
                "/auth/" in path
                or path.endswith("/admin/login")
                or path.endswith("/messages")
                or path.endswith("/feedback")
            )
            max_bytes = settings.MAX_CHAT_BODY_BYTES if is_sensitive else settings.MAX_REQUEST_BODY_BYTES

            content_len = headers.get("content-length")
            if content_len:
                try:
                    if int(content_len) > max_bytes:
                        resp = JSONResponse(
                            status_code=413,
                            content={"detail": f"Request body exceeds limit of {max_bytes} bytes."},
                        )
                        await resp(scope, receive, send)
                        return
                except ValueError:
                    resp = JSONResponse(status_code=400, content={"detail": "Invalid Content-Length header."})
                    await resp(scope, receive, send)
                    return

            seen_bytes = 0

            async def limited_receive() -> Message:
                nonlocal seen_bytes
                msg = await receive()
                if msg["type"] == "http.request":
                    seen_bytes += len(msg.get("body", b""))
                    if seen_bytes > max_bytes:
                        raise _BodyTooLargeError(max_bytes)
                return msg

            wrapped_receive = limited_receive

        async def send_with_security_headers(message: Message):
            if message["type"] == "http.response.start":
                resp_headers = MutableHeaders(scope=message)
                resp_headers.setdefault("X-Content-Type-Options", "nosniff")
                resp_headers.setdefault("X-Frame-Options", "DENY")
                resp_headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            await send(message)

        try:
            await self.app(scope, wrapped_receive, send_with_security_headers)
        except _BodyTooLargeError as exc:
            resp = JSONResponse(
                status_code=413,
                content={"detail": f"Request body exceeds limit of {exc.max_bytes} bytes."},
            )
            await resp(scope, receive, send)


class _BodyTooLargeError(Exception):
    def __init__(self, max_bytes: int):
        self.max_bytes = max_bytes

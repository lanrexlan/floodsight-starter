"""Bound public request sizes and per-process traffic; database limits guard SMS."""
import ipaddress
import os
from collections import OrderedDict, deque
from threading import Lock
from time import monotonic

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

# The lab's own website. It reads this API from the browser and embeds the
# public flood map, so both CORS and the frame policy must allow it.
SITE_ORIGINS = ("https://rankineinnovationlab.com", "https://www.rankineinnovationlab.com")


def frame_ancestors(path: str) -> str:
    """Only the public flood map may be embedded, and only by our own website."""
    is_public_map = path.startswith("/dashboard") and not path.startswith("/dashboard/health")
    return " ".join(("'self'", *SITE_ORIGINS)) if is_public_map else "'self'"


def client_address(request) -> str:
    """The visitor's address, so that limits count people and not the host's proxy.

    On Render every visitor arrives through Cloudflare, which writes the real address
    in CF-Connecting-IP and replaces anything the visitor put there. Render sets
    RENDER itself; anywhere else the header could be forged, so it is ignored.
    X-Forwarded-For is not used: a visitor can add to it.
    """
    address = request.client.host if request.client else "unknown"
    if os.getenv("RENDER"):
        address = request.headers.get("cf-connecting-ip", "").strip() or address
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address
    # One home or phone gets a whole IPv6 /64, so count that as one visitor.
    return str(ipaddress.ip_network(f"{parsed}/64", strict=False)) if parsed.version == 6 else address


class RequestProtection(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self.windows = OrderedDict()
        self.lock = Lock()

    async def dispatch(self, request, call_next):
        ip = client_address(request)
        now = monotonic()
        with self.lock:
            bucket = self.windows.setdefault(ip, deque())
            while bucket and now - bucket[0] >= 60:
                bucket.popleft()
            self.windows.move_to_end(ip)
            if len(bucket) >= 120:
                return JSONResponse({"detail": "Too many requests."}, 429, headers={"Retry-After": "60"})
            bucket.append(now)
            while len(self.windows) > 10000:
                self.windows.popitem(last=False)
        if request.method in ("POST", "PUT", "PATCH"):
            chunks, size = [], 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > 65536:
                    return JSONResponse({"detail": "Request body exceeds 64 KiB."}, 413)
                chunks.append(chunk)
            request._body = b"".join(chunks)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # Allow worker-based MapLibre and the current CDN fonts/scripts, while
        # preventing third-party frames from embedding operator pages.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline' https://unpkg.com https://cdnjs.cloudflare.com https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://unpkg.com https://fonts.googleapis.com https://cdn.jsdelivr.net; "
            "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob: https:; "
            "connect-src 'self' http://localhost:8000 https://*.cartocdn.com https://*.supabase.co https://floodsight-starter.onrender.com; "
            "worker-src 'self' blob:; frame-src 'self' https://floodsight-starter.onrender.com; "
            "object-src 'none'; base-uri 'self'; frame-ancestors " + frame_ancestors(request.url.path)
        )
        return response

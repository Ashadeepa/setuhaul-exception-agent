"""Protection for a hosted demo: a shared password and a cap on chat messages.

Both are off unless configured, so local development is unchanged.

  DEMO_PASSWORD            turns on HTTP Basic auth for every page and API call except /health.
                           The browser shows its own login box; any user name works.
  CHAT_LIMIT_PER_IP        chat messages one visitor may send per 10 minutes (default 30)
  CHAT_LIMIT_PER_DAY       chat messages across all visitors per day (default 600): a ceiling on
                           the Bedrock bill if the link leaks
"""
from __future__ import annotations

import base64
import os
import secrets
import threading
import time
from collections import deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

OPEN_PATHS = {"/health"}
WINDOW_SECONDS = 600


class PasswordGate(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        password = os.environ.get("DEMO_PASSWORD")
        # /internal/agent/* is called by the AgentCore runtime and checks its own bearer token.
        if not password or request.url.path in OPEN_PATHS or request.url.path.startswith("/internal/agent/"):
            return await call_next(request)
        header = request.headers.get("authorization", "")
        if header.lower().startswith("basic "):
            try:
                _user, _, given = base64.b64decode(header[6:]).decode().partition(":")
            except Exception:
                given = ""
            if secrets.compare_digest(given.encode(), password.encode()):
                return await call_next(request)
        return Response("Password required", status_code=401,
                        headers={"WWW-Authenticate": 'Basic realm="SetuHaul demo", charset="UTF-8"'})


class ChatLimiter:
    def __init__(self):
        self._lock = threading.Lock()
        self._per_ip: dict[str, deque] = {}
        self._day = time.strftime("%Y-%m-%d")
        self._today = 0

    def check(self, ip: str) -> str | None:
        """None if allowed, else the reason it is refused."""
        per_ip = int(os.environ.get("CHAT_LIMIT_PER_IP", "30"))
        per_day = int(os.environ.get("CHAT_LIMIT_PER_DAY", "600"))
        now = time.time()
        with self._lock:
            day = time.strftime("%Y-%m-%d")
            if day != self._day:
                self._day, self._today = day, 0
            if self._today >= per_day:
                return "The demo has reached today's message limit. Please try again tomorrow."
            q = self._per_ip.setdefault(ip, deque())
            while q and q[0] < now - WINDOW_SECONDS:
                q.popleft()
            if len(q) >= per_ip:
                return "Too many messages from you in the last 10 minutes. Please wait a few minutes."
            q.append(now)
            self._today += 1
        return None


limiter = ChatLimiter()


def client_ip(request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def limited(reason: str) -> JSONResponse:
    return JSONResponse({"detail": reason}, status_code=429)

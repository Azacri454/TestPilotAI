"""Outer ASGI guard covering NiceGUI, Socket.IO, assets and downloads."""
import secrets
import time
from collections import deque
from urllib.parse import parse_qs

from starlette.requests import HTTPConnection, Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

LOGIN = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TestPilot AI | Jury</title><body style="font:18px system-ui;margin:10%;background:#102039;color:white">
<h2>TestPilot AI</h2><form method="post" action="/login">
<label>Jury password<br><input required type="password" name="password" autocomplete="current-password"></label>
<button>Sign in</button></form>"""


class Guard:
    def __init__(self, app, password, local, host_file, *, direct=False):
        self.direct = direct
        if len(password) < 24:
            raise ValueError("Use a freshly generated jury password")
        self.app, self.password = app, password.encode()
        self.local, self.host_file = local, host_file
        self.sessions = {}
        self.requests, self.attempts = deque(), deque()

    @staticmethod
    def allowed(queue, limit):
        now = time.monotonic()
        while queue and now - queue[0] > 60:
            queue.popleft()
        if len(queue) >= limit:
            return False
        queue.append(now)
        return True

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        ws = scope["type"] == "websocket"
        conn = HTTPConnection(scope)
        headers = conn.headers
        host = headers.get("host", "")
        local = host == self.local and not any(k in headers for k in
                    ("cf-ray", "cf-connecting-ip", "x-forwarded-for", "x-forwarded-proto"))
        public = self.host_file.read_text().strip() if self.host_file.exists() else ""
        origin = ("http://" if local else "https://") + host
        cookie = "jury" if local else "__Host-jury"

        async def protected(message):
            if message["type"] == "http.response.start":
                from starlette.datastructures import MutableHeaders
                out = MutableHeaders(scope=message)
                out["Cache-Control"] = "private, no-store"
                out["X-Frame-Options"] = "DENY"
                out["X-Content-Type-Options"] = "nosniff"
                out["Referrer-Policy"] = "same-origin"
            await send(message)

        async def deny(status=403):
            if ws:
                return await send({"type": "websocket.close", "code": 1008})
            return await Response(status_code=status)(scope, receive, protected)

        if not local and (not public or host != public or headers.get("x-forwarded-proto") != "https"):
            return await deny()
        if not self.allowed(self.requests, 900):
            return await deny(429)
        method = scope.get("method")
        if ws or method != "GET" or "origin" in headers:
            if headers.get("origin") != origin:
                return await deny()
        if self.direct and not ws and scope["path"] == "/login":
            return await deny(404)
        if not ws and scope["path"] == "/login":
            if method == "GET":
                return await HTMLResponse(LOGIN)(scope, receive, protected)
            if method != "POST" or not self.allowed(self.attempts, 8):
                return await deny(429)
            body = bytearray()
            async for part in Request(scope, receive).stream():
                body.extend(part)
                if len(body) > 512:
                    return await deny(413)
            password = parse_qs(body.decode(errors="replace")).get("password", [""])[0]
            if not secrets.compare_digest(password.encode(), self.password):
                return await deny(401)
            token = secrets.token_urlsafe(32)
            if len(self.sessions) >= 32:
                self.sessions.pop(next(iter(self.sessions)))
            self.sessions[token] = (origin, time.monotonic() + 3600)
            response = RedirectResponse("/", 303)
            response.set_cookie(cookie, token, httponly=True, secure=not local, samesite="strict", max_age=3600)
            return await response(scope, receive, protected)
        token = conn.cookies.get(cookie, "")
        site, expiry = self.sessions.get(token, ("", 0))
        if site != origin or expiry <= time.monotonic():
            if method == "GET" and scope["path"] == "/":
                if self.direct:
                    if not self.allowed(self.attempts, 30):
                        return await deny(429)
                    token = secrets.token_urlsafe(32)
                    if len(self.sessions) >= 64:
                        self.sessions.pop(next(iter(self.sessions)))
                    self.sessions[token] = (origin, time.monotonic() + 3600)

                    async def begin(message):
                        if message["type"] == "http.response.start":
                            response = Response()
                            response.set_cookie(cookie, token, httponly=True, secure=not local,
                                                samesite="strict", max_age=3600)
                            message["headers"] = list(message["headers"]) + [
                                (b"set-cookie", response.headers["set-cookie"].encode("ascii"))]
                        await protected(message)
                    return await self.app(scope, receive, begin)
                return await RedirectResponse("/login")(scope, receive, protected)
            return await deny(401)
        if ws:
            frames = deque()

            async def checked():
                frame = await receive()
                if (time.monotonic() >= expiry or token not in self.sessions
                        or not self.allowed(frames, 600)):
                    await send({"type": "websocket.close", "code": 1008})
                    return {"type": "websocket.disconnect", "code": 1008}
                return frame
            return await self.app(scope, checked, send)
        if method != "GET":
            return await deny()
        await self.app(scope, receive, protected)

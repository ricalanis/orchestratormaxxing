"""Opt-in, path-scoped browser access from the other task dashboard."""
import os
import re
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import Response

METHODS = "GET, POST, PATCH, PUT"
HEADERS = "Content-Type, If-Match, If-None-Match, Idempotency-Key, X-Hermes-CSRF"
_ALLOWED_HEADERS = frozenset(value.lower() for value in HEADERS.split(", "))


def peer_origin(value):
    """Fail closed for malformed configuration; retain the configured authority exactly."""
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None):
            return None
        parsed.port  # Validate the port without normalizing an explicitly written default port.
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if any(ord(char) <= 32 or ord(char) >= 127 for char in origin) or "\\" in origin:
            return None
        return origin
    except ValueError:
        return None


def task_path(path):
    return (any(path == base or path.startswith(base + "/")
                for base in ("/api/v1/outline", "/api/v1/tasks", "/api/v1/topics",
                             "/api/v1/proposals", "/api/v1/task-batches"))
            or path == "/api/v1/current-focus"
            or re.fullmatch(r"/api/tasks/[^/]+/(project|comments)", path) is not None)


def allowed_methods(path):
    if re.fullmatch(r"/api/comments/[^/]+", path):
        return "DELETE"
    return METHODS if task_path(path) else ""


class PeerAccessMiddleware:
    def __init__(self, app):
        self.app = app
        self.origin = peer_origin(os.environ.get("HERMES_OUTLINE_PEER_URL", ""))

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http' and scope['method'] == 'POST' and (
                scope['path'] == '/api/v1/outline/tasks/batch'
                or re.fullmatch(r'/api/v1/task-batches/[^/]+/(apply|dismiss)', scope['path'])):
            from . import bridge, proposals
            headers = Headers(scope=scope)
            supplied = headers.get('authorization', '')
            token = supplied[7:].strip() if supplied.startswith('Bearer ') else ''
            if proposals.member_for_token(bridge.agent_token_path(), token):
                from starlette.responses import JSONResponse
                return await JSONResponse({'detail': 'Solo el operador puede crear tareas.'}, status_code=403)(
                    scope, receive, send)
        if scope['type'] == 'http' and scope['path'] in (
                '/api/v1/outline/capture', '/api/v1/outline/capture/similar'):
            from . import bridge, proposals
            headers = Headers(scope=scope)
            supplied = headers.get('authorization', '')
            token = supplied[7:].strip() if supplied.startswith('Bearer ') else ''
            if proposals.member_for_token(bridge.agent_token_path(), token):
                from starlette.responses import JSONResponse
                return await JSONResponse({'detail':'Solo el operador puede capturar tareas.'},status_code=403)(
                    scope, receive, send)
        if scope["type"] != "http" or not self.origin:
            return await self.app(scope, receive, send)
        methods = allowed_methods(scope["path"])
        if not methods:
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        if headers.getlist("origin") != [self.origin]:
            return await self.app(scope, receive, send)
        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            requested = headers.get("access-control-request-method")
            requested_headers = {v.strip().lower() for v in headers.get("access-control-request-headers", "").split(",")
                                 if v.strip()}
            if requested not in methods.split(", ") or not requested_headers <= _ALLOWED_HEADERS:
                return await Response(status_code=400, headers={"Vary": "Origin"})(scope, receive, send)
            return await Response(status_code=204, headers={
                "Access-Control-Allow-Origin": self.origin,
                "Access-Control-Allow-Credentials": "true",
                "Access-Control-Allow-Methods": methods,
                "Access-Control-Allow-Headers": HEADERS,
                "Access-Control-Max-Age": "600",
                "Vary": "Origin",
            })(scope, receive, send)
        async def send_peer(message):
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                if scope["method"] in methods.split(", "):
                    response_headers["Access-Control-Allow-Origin"] = self.origin
                    response_headers["Access-Control-Allow-Credentials"] = "true"
                    response_headers["Access-Control-Expose-Headers"] = "ETag"
                response_headers.add_vary_header("Origin")
            await send(message)

        await self.app(scope, receive, send_peer)

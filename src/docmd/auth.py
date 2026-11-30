"""Optional HTTP Basic auth, applied to every route except the health check."""

from __future__ import annotations

import base64
import binascii
import secrets

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from docmd.errors import DocmdError, ErrorCode

EXEMPT_PATHS = frozenset({"/healthz"})


class BasicAuthMiddleware:
    """Pure-ASGI middleware, so streaming request bodies are untouched."""

    def __init__(self, app: ASGIApp, *, user: str, password: str) -> None:
        self.app = app
        self._user = user.encode("utf-8")
        self._password = password.encode("utf-8")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        if self._authorised(headers.get(b"authorization", b"").decode("latin-1")):
            await self.app(scope, receive, send)
            return
        error = DocmdError(ErrorCode.UNAUTHORIZED, "Sign in with the username and password.")
        response = JSONResponse(
            error.to_dict(),
            status_code=error.status_code,
            headers={"WWW-Authenticate": 'Basic realm="docmd", charset="UTF-8"'},
        )
        await response(scope, receive, send)

    def _authorised(self, header: str) -> bool:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "basic":
            return False
        try:
            user, sep, password = base64.b64decode(token.strip(), validate=True).partition(b":")
        except (binascii.Error, ValueError):
            return False
        if not sep:
            return False
        # Constant-time comparisons; `&` (not `and`) so both always run.
        return secrets.compare_digest(user, self._user) & secrets.compare_digest(
            password, self._password
        )

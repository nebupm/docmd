"""Request ids: one per request, returned in a header and written to every log line.

A user can quote the id shown with an error ("Reference: 1b8d9629c77f") and an admin can
find that request's log lines. The id is random, so it carries no information about the
document or the user.
"""

from __future__ import annotations

import re

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HEADER = "X-Request-Id"
# A proxy in front of docmd may already have assigned an id. Accept it only if it looks
# like one, so a client cannot inject odd characters into the logs.
_ACCEPTABLE = re.compile(r"[A-Za-z0-9._-]{8,64}")


class RequestIdMiddleware:
    """Pure-ASGI so streaming request and response bodies are untouched."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        from docmd.logs import new_request_id

        incoming = Headers(scope=scope).get(HEADER, "")
        request_id = incoming if _ACCEPTABLE.fullmatch(incoming) else new_request_id()
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[HEADER] = request_id
            await send(message)

        await self.app(scope, receive, send_with_id)

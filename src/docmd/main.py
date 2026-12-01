"""FastAPI application factory.

Run natively with:
``uv run uvicorn docmd.main:create_app --factory --port 8080``
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from docmd import __version__
from docmd.api import AppState, router
from docmd.assets import build_router
from docmd.auth import BasicAuthMiddleware
from docmd.config import Settings
from docmd.engines.registry import Registry
from docmd.errors import DocmdError, ErrorCode, error_body
from docmd.logs import configure_logging, log_event
from docmd.requestid import RequestIdMiddleware
from docmd.runner import Runner
from docmd.security import SecurityHeadersMiddleware


def create_app(
    settings: Settings | None = None,
    *,
    runner: Runner | None = None,
    registry: Registry | None = None,
) -> FastAPI:
    """Build the app. ``runner`` and ``registry`` can be injected for tests."""
    settings = settings or Settings.from_env()
    configure_logging(settings.log_level)

    # /docs and /redoc load Swagger UI/ReDoc from a public CDN, which breaks the offline
    # guarantee, so they are off. The machine-readable spec stays at /openapi.json.
    app = FastAPI(title="docmd", version=__version__, docs_url=None, redoc_url=None)
    registry = registry or Registry(settings.default_pdf_engine)
    app.state.docmd = AppState(
        settings=settings,
        registry=registry,
        runner=runner or Runner(settings, suggest_docling="docling" in registry.available),
    )
    app.include_router(router)
    app.include_router(build_router())

    if settings.auth_enabled:
        assert settings.auth_user and settings.auth_password
        app.add_middleware(
            BasicAuthMiddleware, user=settings.auth_user, password=settings.auth_password
        )

    # Added last, so they are outermost and also cover 401 responses.
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestIdMiddleware)

    @app.exception_handler(DocmdError)
    async def _docmd_error(request: Request, exc: DocmdError) -> JSONResponse:
        # Metadata only: never the message (which could echo a file type) or any content.
        log_event(
            "request_failed",
            request_id=getattr(request.state, "request_id", None),
            method=request.method,
            path=request.url.path,
            status=exc.status_code,
            code=exc.code.value,
        )
        headers = {"Retry-After": "10"} if exc.code is ErrorCode.BUSY else None
        return JSONResponse(exc.to_dict(), status_code=exc.status_code, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _invalid_request(_: Request, __: RequestValidationError) -> JSONResponse:
        body = error_body(ErrorCode.BAD_REQUEST, "The request wasn't in the expected format.")
        return JSONResponse(body, status_code=400)

    return app

"""Serves the packaged UI: ``/`` and ``/static/...`` (DESIGN §4, §10).

Files are read through ``importlib.resources`` rather than a filesystem path or
``StaticFiles``, so this works from a source checkout, inside the container, and
from a zipped or bundled package. Only files present in the allowlist (built at
startup from the package's ``static/`` directory) can be served, so a request
like ``/static/../x`` can never match anything.
"""

from __future__ import annotations

from importlib import resources
from importlib.resources.abc import Traversable

from fastapi import APIRouter, HTTPException, Response

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}
_CODE_CACHE = "no-cache"  # always revalidate, so a new version shows up on reload
_FONT_CACHE = "public, max-age=86400"
INDEX = "index.html"


def _static_root() -> Traversable:
    return resources.files("docmd") / "static"


def _discover() -> dict[str, Traversable]:
    """Map URL-relative names (``app.js``, ``fonts/x.woff2``) to package resources."""
    found: dict[str, Traversable] = {}
    root = _static_root()
    for entry in root.iterdir():
        if entry.is_file():
            found[entry.name] = entry
        elif entry.is_dir() and entry.name == "fonts":
            for font in entry.iterdir():
                if font.is_file():
                    found[f"fonts/{font.name}"] = font
    return {
        name: res
        for name, res in found.items()
        if not name.rsplit("/", 1)[-1].startswith(".")
        and "." + name.rsplit(".", 1)[-1].lower() in CONTENT_TYPES
    }


def _serve(name: str, resource: Traversable) -> Response:
    suffix = "." + name.rsplit(".", 1)[-1].lower()
    cache = _FONT_CACHE if suffix == ".woff2" else _CODE_CACHE
    return Response(
        content=resource.read_bytes(),
        media_type=CONTENT_TYPES[suffix],
        headers={"Cache-Control": cache},
    )


def build_router() -> APIRouter:
    allowed = _discover()
    router = APIRouter(include_in_schema=False)

    @router.get("/")
    async def index() -> Response:
        return _serve(INDEX, allowed[INDEX])

    @router.get("/static/{name:path}")
    async def static_file(name: str) -> Response:
        resource = allowed.get(name)
        if resource is None:
            raise HTTPException(status_code=404, detail="Not found")
        return _serve(name, resource)

    return router

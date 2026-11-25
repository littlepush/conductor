"""The conductor site pages (design doc §4 address table; designs/web "S4 系列").

The five static pages — home, login, register, services and the device
authorization confirmation — are served straight from this package's
``site`` directory so the wheel carries them with the code. ``/`` is the
product home, ``/login`` / ``/register`` the account pages, ``/services``
the signed-in list and ``/activate`` the podium login confirmation; the
page assets live under ``/site/``. Every page is public HTML: the browser
decides what to show after calling the account APIs, so the server never
needs per-page session logic (design doc §8: expired sessions jump to
``/login`` from the page itself).

Usage examples:
    register_site_routes(app)   # called from server.create_app
"""

from __future__ import annotations

from pathlib import Path

from aiohttp import web

SITE_DIR = Path(__file__).parent / "site"

# Page path -> the HTML file that renders it. The services and activate
# pages do their own session check in the browser and redirect to
# /login?next=... when the cookie is missing or expired (design doc §8).
PAGE_ROUTES: dict[str, str] = {
    "/": "index.html",
    "/login": "login.html",
    "/register": "register.html",
    "/services": "services.html",
    "/activate": "activate.html",
}


def _page_handler(filename: str):
    """The async handler for one page (a factory keeps the filename binding explicit)."""

    async def handler(request: web.Request) -> web.FileResponse:
        # no-cache: the pages are tiny and a fix must be visible on the next reload.
        response = web.FileResponse(SITE_DIR / filename)
        response.headers["Cache-Control"] = "no-cache"
        if filename == "login.html":
            response.headers["Referrer-Policy"] = "no-referrer"
        return response

    return handler


# Media types of the site's own assets, served explicitly: the runtime's
# mime registry varies across Python versions and OS images (an older
# image answers application/octet-stream for .woff2 and .js), and a wrong
# type stops the browser from loading the stylesheet, the page script or
# the fonts. Anything outside this map falls back to the runtime's guess.
ASSET_CONTENT_TYPES = {
    ".css": "text/css",
    ".js": "text/javascript",
    ".png": "image/png",
    ".woff2": "font/woff2",
}


async def _site_asset(request: web.Request) -> web.FileResponse:
    """One /site/ asset (css, js, fonts); aiohttp's static route does the rest of the work."""
    tail = request.match_info["tail"]
    target = (SITE_DIR / tail).resolve()
    if SITE_DIR.resolve() not in target.parents:
        raise web.HTTPNotFound()
    if not target.is_file():
        raise web.HTTPNotFound()
    response = web.FileResponse(target)
    if explicit := ASSET_CONTENT_TYPES.get(target.suffix.lower()):
        response.content_type = explicit
    response.headers["Cache-Control"] = "no-cache"
    return response


def register_site_routes(app: web.Application) -> None:
    """Add the site pages and their asset prefix."""
    router = app.router
    for path, filename in PAGE_ROUTES.items():
        router.add_get(path, _page_handler(filename))
    router.add_get("/site/{tail:.*}", _site_asset)

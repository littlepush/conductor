"""Site page tests (design doc §4 address table; designs/web "S4 系列").

The five pages are public HTML served by the same app as the APIs; the
tests cover the routes, the content type, the asset prefix and the fact
that unknown paths keep the uniform JSON error shape. Page behavior
(login form, services rendering, activation) is browser-side and is
walked through in the browser per the task's verification requirements.
"""

from __future__ import annotations

import mimetypes

import pytest
from aiohttp.test_utils import TestClient

PAGE_EXPECTS = {
    "/": "Your podium, anywhere.",
    "/login": "Sign in",
    "/register": "Create account",
    "/services": "Services",
    "/activate": "Authorize device",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("path,marker", sorted(PAGE_EXPECTS.items()))
async def test_page_serves_html(client: TestClient, path: str, marker: str) -> None:
    """Each page answers 200 text/html and carries its board marker text."""
    response = await client.get(path)
    assert response.status == 200
    assert response.content_type == "text/html"
    body = await response.text()
    assert marker in body


@pytest.mark.asyncio
async def test_site_assets_are_served(client: TestClient) -> None:
    """The css, the page script and a font come through the /site/ prefix.

    The exact media type is the runtime mime registry's answer for the
    extension (aiohttp serves the file with it), and that registry differs
    across Python versions and OS images — older images answer
    ``application/javascript`` and ``application/octet-stream`` for .js and
    .woff2 where newer ones know the precise types. The assertion therefore
    compares against the same registry the server used, not a fixed table.
    """
    for tail in ("site.css", "site.js", "fonts/inter-latin-400-normal.woff2"):
        response = await client.get(f"/site/{tail}")
        assert response.status == 200, tail
        guessed = mimetypes.guess_type(tail)[0]
        if guessed is not None:
            assert response.content_type == guessed, tail
        assert len(await response.read()) > 0, tail


@pytest.mark.asyncio
async def test_site_asset_traversal_is_refused(client: TestClient) -> None:
    """A ../ tail cannot escape the site directory."""
    response = await client.get("/site/..%2Fsite_pages.py")
    assert response.status == 404


@pytest.mark.asyncio
async def test_unknown_page_keeps_error_shape(client: TestClient) -> None:
    """Paths without a page answer the uniform JSON error, not an HTML fallback."""
    response = await client.get("/no-such-page")
    assert response.status == 404
    body = await response.json()
    assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_page_responses_are_cache_guarded(client: TestClient) -> None:
    """HTML answers carry no-cache so a fix is visible on the next reload."""
    response = await client.get("/")
    assert response.headers["Cache-Control"] == "no-cache"

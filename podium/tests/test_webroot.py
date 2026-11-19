"""Work item #271 verification: the in-process webroot state (path + startup_path).

The served directory lives in a WebrootState: `path` is the directory static
requests read at request start (replaceable at runtime, validated at the
settings API write entrance), `startup_path` is the startup directory and
never changes in this process. Both live only in memory; a restart restores
the startup configuration.

Coverage:

- initialization: both `path` and `startup_path` hold the resolved startup
  directory;
- `startup_path` stays fixed when `path` is replaced (the reset operation
  writes `startup_path` back into `path`, no separate endpoint);
- route registration: the static routes are always registered, even when the
  startup directory does not exist;
- the redirect (GET / and /web) follows the current directory: 302 while it
  exists, the unified 404 once it stops existing;
- per-request reading: replacing `path` switches the served build for later
  requests without a restart (the settings API writes `path` directly after
  validation, so the tests do the same).

Run: uv run pytest podium/tests/test_webroot.py
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web

from conftest import running_podium
from podium.appkeys import KEY_WEBROOT_STATE
from podium.server import _register_static_routes
from podium.webroot import WebrootState
from test_web_static import WEB_INDEX, bare_server, make_webroot


def test_webroot_state_holds_resolved_startup_dir(tmp_path: Path) -> None:
    """Both `path` and `startup_path` hold the resolved startup directory."""
    webroot = tmp_path / "web-dist"
    webroot.mkdir()
    state = WebrootState(webroot)
    assert state.path == webroot.resolve()
    assert state.startup_path == webroot.resolve()


def test_webroot_state_startup_path_stays_fixed(tmp_path: Path) -> None:
    """Replacing `path` does not move `startup_path` — the value a restart would serve again."""
    startup = tmp_path / "startup"
    startup.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    state = WebrootState(startup)
    state.path = other.resolve()
    assert state.path == other.resolve()
    assert state.startup_path == startup.resolve()


def test_static_routes_registered_when_webroot_missing(podium_config, monkeypatch) -> None:
    """The static routes are always registered: with the startup directory missing the route table still holds /, /web and /web/{tail}."""
    monkeypatch.setattr("podium.config.musical_webroot", lambda: None)
    assert not podium_config.effective_webroot.is_dir()
    app = _bare_static_app(podium_config)
    canonical = [resource.canonical for resource in app.router.resources()]
    assert "/" in canonical
    assert "/web" in canonical
    assert "/web/{tail}" in canonical


def _bare_static_app(config) -> web.Application:
    """A bare app with only the static routes registered (no lifecycle, no middleware)."""
    app = web.Application()
    _register_static_routes(app, config)
    return app


@pytest.mark.asyncio
async def test_redirect_follows_current_directory(podium_config, tmp_path) -> None:
    """GET / and /web redirect only while the current directory exists; setting a missing or valid directory flips the answer without a restart."""
    webroot = make_webroot(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    (other / "index.html").write_text("OTHER-INDEX", encoding="utf-8")
    config = replace(podium_config, webroot=webroot)
    app = _bare_static_app(config)
    state = app[KEY_WEBROOT_STATE]
    async with bare_server(app) as client:
        async with client.get("/", allow_redirects=False) as resp:
            assert resp.status == 302
        async with client.get("/web", allow_redirects=False) as resp:
            assert resp.status == 302
        # Point at a directory that does not exist: the redirect turns into the unified 404
        state.path = tmp_path / "no-such-dir"
        async with client.get("/", allow_redirects=False) as resp:
            assert resp.status == 404
            body = await resp.json()
            assert body["error"]["code"] == "not_found"
        async with client.get("/web", allow_redirects=False) as resp:
            assert resp.status == 404
        # Point at another valid directory: the redirect works again and /web/ serves it
        state.path = other.resolve()
        async with client.get("/", allow_redirects=False) as resp:
            assert resp.status == 302
            assert resp.headers["Location"] == "/web/"
        async with client.get("/web/") as resp:
            assert resp.status == 200
            assert await resp.text() == "OTHER-INDEX"


@pytest.mark.asyncio
async def test_static_serving_switches_with_path(podium_config, tmp_path) -> None:
    """A running process serves the directory `path` points at: switching to another build and back to the startup directory takes effect from the next request."""
    webroot_a = make_webroot(tmp_path)
    webroot_b = tmp_path / "build-b"
    webroot_b.mkdir()
    (webroot_b / "index.html").write_text("BUILD-B-INDEX", encoding="utf-8")
    config = replace(podium_config, webroot=webroot_a)
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        state = pod.app[KEY_WEBROOT_STATE]
        assert state.path == webroot_a.resolve()
        assert state.startup_path == webroot_a.resolve()

        async with session.get(f"{pod.base_url}/web/") as resp:
            assert resp.status == 200
            assert await resp.text() == WEB_INDEX

        # The settings API validates before assigning; here the assignment stands in for it
        state.path = webroot_b.resolve()
        async with session.get(f"{pod.base_url}/web/") as resp:
            assert resp.status == 200
            assert await resp.text() == "BUILD-B-INDEX"

        # Reset: write the startup directory back into path
        state.path = state.startup_path
        async with session.get(f"{pod.base_url}/web/") as resp:
            assert resp.status == 200
            assert await resp.text() == WEB_INDEX


@pytest.mark.asyncio
async def test_static_serving_404_while_directory_missing(podium_config, tmp_path) -> None:
    """While `path` points at a missing directory the static requests keep the unified 404 shape; a valid directory recovers them in the same process."""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot)
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        state = pod.app[KEY_WEBROOT_STATE]
        state.path = tmp_path / "no-such-dir"
        async with session.get(f"{pod.base_url}/web/") as resp:
            assert resp.status == 404
            body = await resp.json()
            assert body["error"]["code"] == "not_found"
        # Recovery without a restart: point back at the startup directory
        state.path = state.startup_path
        async with session.get(f"{pod.base_url}/web/") as resp:
            assert resp.status == 200
            assert await resp.text() == WEB_INDEX

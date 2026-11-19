"""W4 / W12 verification (Web static hosting + development CORS + musical probe).

W12 (musical integration): static assets live uniformly under the /web/ path
prefix — GET / and GET /web (no trailing slash) 302-redirect to /web/; the
webroot lookup order is explicit config > $home/share/web (if it exists) >
musical probe (scan sys.path for a conductor/musical containing index.html).

Coverage:

- Config matrix: --webroot / PODIUM_WEBROOT, --cors-origin / PODIUM_CORS_ORIGIN
  follow argument > environment variable > default (default webroot derivation
  is $home/share/web, CORS off by default);
- musical probe: hits the first conductor/musical containing index.html, skips
  empty directories and zip entries, returns None when nothing hits; priority
  explicit > $home/share/web > probe;
- webroot present: GET / and /web 302 -> /web/, /web/ returns index.html,
  subpath files, directory index.html, 404 on miss, symlink escaping the
  webroot 404;
- webroot missing: the routes are still registered (a note lands in the
  log), GET / and /web and /web/ answer the unified 404, the API keeps
  working;
- Order constraint: the static wildcard route is registered after all API / WS
  routes (registry assertion); the unified 404 fallback wildcard is the last
  resource in the route table;
- Unified 404 fallback: unknown root-level paths (e.g. /no-such-page, not
  covered by the /web/ prefix wildcard) also get the unified error shape; holds
  in both mounted and unmounted forms;
- Double protection: api / ws same-named files inside the webroot do not
  shadow the endpoints; the handler returns 404 explicitly for /api and /ws
  prefixes instead of serving files;
- Existing endpoints reachable: after static mounting all API and WS
  (/ws/client handshake) endpoints still work;
- Auth: static assets (including redirects and 404 misses) are not authed,
  the API is authed as before;
- CORS: no CORS headers by default, simple requests get
  Access-Control-Allow-Origin, preflight 204 (not blocked by auth when
  credentials are configured), applies to /api/* only;
- CLI subprocess: with --webroot, / and /web 302 -> /web/ serves index.html
  and the startup info contains the Web UI line; with --webroot pointing at a
  missing directory nothing is mounted and the API still works.

Run: uv run pytest podium/tests/test_web_static.py
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from conftest import TEST_SUBMIT_GRACE_SECONDS, podium_env_vars, running_podium
from podium.appkeys import KEY_CONFIG, KEY_WEBROOT_STATE
from podium.config import load_config, musical_webroot
from podium.logging_setup import configure_logging
from podium.server import _register_static_routes, _static_file, create_app
from podium.webroot import WebrootState

WEB_INDEX = "<!doctype html><title>conductor</title><body>W4-INDEX-MARKER</body>"


def make_webroot(tmp_path: Path, *, with_decoys: bool = False) -> Path:
    """Build a webroot containing index.html and static files; with_decoys additionally places files named like the API endpoints."""
    webroot = tmp_path / "web-dist"
    (webroot / "assets").mkdir(parents=True)
    (webroot / "index.html").write_text(WEB_INDEX, encoding="utf-8")
    (webroot / "assets" / "app.js").write_text("console.log('w4');", encoding="utf-8")
    (webroot / "sub").mkdir()
    (webroot / "sub" / "index.html").write_text("<title>sub</title>", encoding="utf-8")
    if with_decoys:
        (webroot / "api").mkdir(exist_ok=True)
        (webroot / "ws").mkdir(exist_ok=True)
        (webroot / "api" / "health").write_text("FAKE-API-FILE", encoding="utf-8")
        (webroot / "ws" / "client").write_text("FAKE-WS-FILE", encoding="utf-8")
    return webroot


@asynccontextmanager
async def bare_server(app: web.Application) -> AsyncIterator[TestClient]:
    """Serve a hand-assembled bare Application in a test client (no lifecycle, no middleware)."""
    async with TestClient(TestServer(app)) as client:
        yield client


def _flush_log_handlers() -> None:
    """Flush the log handlers' buffers into the file (call before asserting log content)."""
    for handler in logging.getLogger("podium").handlers:
        handler.flush()


# ---- Config matrix ----


def test_config_webroot_and_cors_priority(podium_config, monkeypatch, tmp_path) -> None:
    """webroot / cors_origin merge order: default < environment variable < command-line argument."""
    # This repo installs musical in editable mode (conductor/musical is on
    # sys.path), so the "default derivation" assertion needs the probe turned
    # off here; the derivation chain and the probe each get their own cases.
    monkeypatch.setattr("podium.config.musical_webroot", lambda: None)

    # 1) Default: webroot not configured (effective derives to $home/share/web), CORS off
    assert podium_config.webroot is None
    assert podium_config.cors_origin is None
    assert podium_config.effective_webroot == podium_config.home / "share" / "web"

    # 2) Environment variable overrides the default
    monkeypatch.setenv("PODIUM_WEBROOT", str(tmp_path / "env-web"))
    monkeypatch.setenv("PODIUM_CORS_ORIGIN", "http://localhost:5173")
    config = load_config(cli_home=str(tmp_path / "podium"))
    assert config.webroot == tmp_path / "env-web"
    assert config.cors_origin == "http://localhost:5173"

    # 3) Command-line argument overrides the environment variable
    config = load_config(
        cli_home=str(tmp_path / "podium"),
        cli_webroot=str(tmp_path / "cli-web"),
        cli_cors_origin="http://example.com:9999",
    )
    assert config.webroot == tmp_path / "cli-web"
    assert config.cors_origin == "http://example.com:9999"


def test_effective_webroot_fallback_chain(podium_config, monkeypatch, tmp_path) -> None:
    """webroot derivation chain: explicit config > $home/share/web (if it exists) > musical probe (sys.path scan)."""
    # musical probe: inject a conductor/musical containing index.html into sys.path
    # (simulating an installed musical)
    probe_entry = tmp_path / "probe-entry"
    probe_dir = probe_entry / "conductor" / "musical"
    probe_dir.mkdir(parents=True)
    (probe_dir / "index.html").write_text("PROBE", encoding="utf-8")
    monkeypatch.syspath_prepend(str(probe_entry))

    # $home/share/web missing: the probe directory hits
    assert podium_config.effective_webroot == probe_dir

    # $home/share/web present: takes priority over the probe
    home_web = podium_config.home / "share" / "web"
    home_web.mkdir(parents=True)
    (home_web / "index.html").write_text("HOME-WEB", encoding="utf-8")
    assert podium_config.effective_webroot == home_web

    # Explicit config always wins
    explicit = tmp_path / "explicit-web"
    explicit.mkdir()
    config = replace(podium_config, webroot=explicit)
    assert config.effective_webroot == explicit


# ---- musical probe (sys.path scan) ----


def test_musical_webroot_skips_empty_dir_and_zip_entry(monkeypatch, tmp_path) -> None:
    """musical_webroot() hits the first conductor/musical containing index.html; skips empty directories and zip entries."""
    # Empty-directory shape: a conductor/musical without index.html must not hit
    empty_entry = tmp_path / "empty-entry"
    (empty_entry / "conductor" / "musical").mkdir(parents=True)
    # Zip-entry shape: sys.path points at a zip file (PyInstaller's base_library.zip);
    # path joining does not yield a directory, so the check naturally fails
    zip_entry = tmp_path / "base_library.zip"
    with zipfile.ZipFile(zip_entry, "w") as zf:
        zf.writestr("conductor/musical/index.html", "ZIP-INDEX")
    # Normal shape: a build directory containing index.html
    good_entry = tmp_path / "good-entry"
    musical_dir = good_entry / "conductor" / "musical"
    musical_dir.mkdir(parents=True)
    (musical_dir / "index.html").write_text("PROBE-INDEX", encoding="utf-8")

    # Prepend in order: final sys.path order is [good, zip, empty, ...original entries]
    monkeypatch.syspath_prepend(str(empty_entry))
    monkeypatch.syspath_prepend(str(zip_entry))
    monkeypatch.syspath_prepend(str(good_entry))

    assert musical_webroot() == musical_dir


def test_musical_webroot_none_when_no_index_anywhere(monkeypatch, tmp_path) -> None:
    """No conductor/musical containing index.html anywhere on sys.path: return None."""
    bare_entry = tmp_path / "bare-entry"
    (bare_entry / "conductor" / "musical").mkdir(
        parents=True
    )  # a same-named empty directory does not hit either
    monkeypatch.setattr(sys, "path", [str(bare_entry)])
    assert musical_webroot() is None


# ---- webroot present: static serving ----


@pytest.mark.asyncio
async def test_static_serves_index_and_files(podium_config, tmp_path) -> None:
    """GET / and /web (no trailing slash) 302 -> /web/; /web/ returns index.html; subpath files and directory index work."""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot)
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        # GET / 302-redirects to /web/
        async with session.get(f"{pod.base_url}/", allow_redirects=False) as resp:
            assert resp.status == 302
            assert resp.headers["Location"] == "/web/"

        # GET /web (no trailing slash) explicitly normalizes 302 -> /web/ (the aiohttp
        # wildcard route requires a literal slash)
        async with session.get(f"{pod.base_url}/web", allow_redirects=False) as resp:
            assert resp.status == 302
            assert resp.headers["Location"] == "/web/"

        # Following the redirect, GET / ultimately gets index.html
        async with session.get(f"{pod.base_url}/") as resp:
            assert resp.status == 200
            assert resp.url.path == "/web/"
            assert resp.headers["Content-Type"].startswith("text/html")
            assert await resp.text() == WEB_INDEX

        async with session.get(f"{pod.base_url}/web/assets/app.js") as resp:
            assert resp.status == 200
            assert "console.log" in (await resp.text())

        async with session.get(f"{pod.base_url}/web/sub/") as resp:
            assert resp.status == 200
            assert await resp.text() == "<title>sub</title>"

        # Missed path: unified 404 error shape, no single-page-app path fallback
        async with session.get(f"{pod.base_url}/web/no-such-page") as resp:
            assert resp.status == 404
            body = await resp.json()
            assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_static_symlink_escape_rejected(podium_config, tmp_path) -> None:
    """A symlink inside the webroot pointing outside it resolves out of bounds: rejected (404)."""
    webroot = make_webroot(tmp_path)
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET", encoding="utf-8")
    (webroot / "link.txt").symlink_to(secret)
    config = replace(podium_config, webroot=webroot)
    async with (
        running_podium(config) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/web/link.txt") as resp,
    ):
        assert resp.status == 404


# ---- webroot missing: routes registered, entry points 404 ----


@pytest.mark.asyncio
async def test_webroot_missing_entry_points_answer_404(podium_config, monkeypatch) -> None:
    """Default $home/share/web missing and no probe hit: the static routes are still registered but the Web UI entry points answer the unified 404; the API unaffected."""
    # This repo installs musical in editable mode; turn the probe off to cover the
    # "no probe hit" branch
    monkeypatch.setattr("podium.config.musical_webroot", lambda: None)
    assert not podium_config.effective_webroot.is_dir()
    configure_logging(podium_config)
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/") as resp,
    ):
        # GET / goes through the redirect route; with the webroot missing it
        # answers the unified 404 error shape instead of the 302
        assert resp.status == 404
        body = await resp.json()
        assert body["error"]["code"] == "not_found"
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/web") as resp,
    ):
        assert resp.status == 404
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/web/") as resp,
    ):
        assert resp.status == 404
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/health") as resp,
    ):
        assert resp.status == 200
    _flush_log_handlers()
    content = podium_config.log_file.read_text(encoding="utf-8")
    assert "answers 404 until a valid directory" in content


# ---- Order constraints and double protection ----


def test_static_route_registered_after_all_api_and_ws_routes(podium_config, tmp_path) -> None:
    """Order constraint: the static wildcard route comes after all API / WS routes; the unified 404 fallback wildcard is last."""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot)
    app = create_app(config)
    resources = list(app.router.resources())
    # DynamicResource.canonical keeps only the field name ("/web/{tail:.*}" -> "/web/{tail}")
    tail_index = next(i for i, r in enumerate(resources) if r.canonical == "/web/{tail}")
    # All /api and /ws resources come before the static wildcard route
    for i, resource in enumerate(resources):
        canonical = resource.canonical
        if canonical.startswith("/api") or canonical.startswith("/ws"):
            assert i < tail_index, f"{canonical} is registered after the static wildcard route"
    # The unified 404 fallback wildcard immediately follows the static wildcard
    # (the last resource in the route table)
    assert tail_index == len(resources) - 2
    assert resources[-1].canonical == "/{tail}"


@pytest.mark.asyncio
async def test_unknown_root_path_returns_unified_404(podium_config, tmp_path) -> None:
    """Unknown root-level path: the static wildcard only covers the /web/ prefix, the fallback wildcard returns the unified 404."""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot)
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        for path in ("/no-such-page", "/deep/nested/no-such-page"):
            async with session.get(f"{pod.base_url}{path}") as resp:
                assert resp.status == 404
                body = await resp.json()
                assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_static_does_not_shadow_api_and_ws(podium_config, tmp_path) -> None:
    """Double protection #1 (with normal registration order): api/ws same-named files inside the webroot do not shadow the endpoints."""
    webroot = make_webroot(tmp_path, with_decoys=True)
    config = replace(podium_config, webroot=webroot)
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        # /api/health goes to the API (JSON health info), not the same-named file in the webroot
        async with session.get(f"{pod.base_url}/api/health") as resp:
            assert resp.status == 200
            body = await resp.json()
            assert body["status"] == "ok"
        # Unknown /api paths still return the unified 404 error shape
        async with session.get(f"{pod.base_url}/api/no-such-endpoint") as resp:
            assert resp.status == 404
            body = await resp.json()
            assert body["error"]["code"] == "not_found"
        # /ws/client goes to the WS handshake (hello frame), not the same-named file
        async with session.ws_connect(f"{pod.base_url}/ws/client") as ws:
            hello = await ws.receive_json(timeout=5)
            assert hello["frame"] == "hello"


class _BareRequest:
    """Minimal request stand-in: implements only the attributes _static_file reads (path / app / route params)."""

    def __init__(self, path: str, app: web.Application) -> None:
        self.path = path
        self.app = app
        self.match_info: dict[str, str] = {}


@pytest.mark.asyncio
async def test_static_handler_excludes_api_ws_prefix(podium_config, tmp_path) -> None:
    """Double protection #2: the handler explicitly excludes /api and /ws prefixes — requests reaching it still do not serve same-named files."""
    webroot = make_webroot(tmp_path, with_decoys=True)
    config = replace(podium_config, webroot=webroot)
    app = web.Application()
    app[KEY_CONFIG] = config
    app[KEY_WEBROOT_STATE] = WebrootState(webroot)
    for path in ("/api/health", "/ws/client"):
        resp = await _static_file(_BareRequest(path, app))
        assert resp.status == 404
        body = json.loads(resp.text)
        assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_static_only_app_redirects_and_serves(podium_config, tmp_path) -> None:
    """Bare app with only static routes: / and /web redirect to /web/ which serves files; /api and /ws are not matched by the wildcard."""
    webroot = make_webroot(tmp_path, with_decoys=True)
    config = replace(podium_config, webroot=webroot)
    app = web.Application()
    app[KEY_CONFIG] = config
    _register_static_routes(app, config)
    async with bare_server(app) as client:
        # /api and /ws prefixes do not match the /web/{tail:.*} wildcard (and the bare app
        # has no API routes): 404
        async with client.get("/api/health") as resp:
            assert resp.status == 404
        async with client.get("/ws/client") as resp:
            assert resp.status == 404
        # Normalization redirects keep working
        async with client.get("/", allow_redirects=False) as resp:
            assert resp.status == 302
            assert resp.headers["Location"] == "/web/"
        async with client.get("/web", allow_redirects=False) as resp:
            assert resp.status == 302
            assert resp.headers["Location"] == "/web/"
        # Non-prefix paths keep being served as static files
        async with client.get("/web/") as resp:
            assert resp.status == 200
            assert await resp.text() == WEB_INDEX
        async with client.get("/api/health", params={"x": "1"}) as resp:
            assert resp.status == 404


# ---- Auth: static is not authed, the API is ----


@pytest.mark.asyncio
async def test_static_no_auth_but_api_auth(podium_config, tmp_path) -> None:
    """With credentials configured: static assets (including redirects and 404 misses) need no credentials; the API returns 401 without them."""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot, api_token="tok-w4")
    headers = {"Authorization": "Bearer tok-w4"}
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        async with session.get(f"{pod.base_url}/", allow_redirects=False) as resp:
            assert resp.status == 302  # redirects are not authed
        async with session.get(f"{pod.base_url}/web/") as resp:
            assert resp.status == 200  # static is not authed
        async with session.get(f"{pod.base_url}/web/no-such-page") as resp:
            assert resp.status == 404  # a miss is not a 401 either
        async with session.get(f"{pod.base_url}/api/sessions") as resp:
            assert resp.status == 401  # the API is authed as before
        async with session.get(f"{pod.base_url}/api/sessions", headers=headers) as resp:
            assert resp.status == 200


# ---- Development CORS ----


@pytest.mark.asyncio
async def test_cors_disabled_by_default(podium_config, tmp_path) -> None:
    """Off by default: requests with an Origin to /api/* get no CORS headers."""
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession() as session,
        session.get(
            f"{pod.base_url}/api/health", headers={"Origin": "http://localhost:5173"}
        ) as resp,
    ):
        assert resp.status == 200
        assert "Access-Control-Allow-Origin" not in resp.headers


@pytest.mark.asyncio
async def test_cors_simple_request_header(podium_config, tmp_path) -> None:
    """With cors_origin configured: simple requests to /api/* carry Access-Control-Allow-Origin; static assets do not."""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot, cors_origin="http://localhost:5173")
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        async with session.get(
            f"{pod.base_url}/api/health", headers={"Origin": "http://localhost:5173"}
        ) as resp:
            assert resp.status == 200
            assert resp.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
        # Static assets are same-origin with the UI: no CORS header
        async with session.get(f"{pod.base_url}/web/") as resp:
            assert resp.status == 200
            assert "Access-Control-Allow-Origin" not in resp.headers


@pytest.mark.asyncio
async def test_cors_preflight(podium_config, tmp_path) -> None:
    """Preflight OPTIONS /api/* -> 204: allowed origin / method / echoed request headers."""
    config = replace(podium_config, cors_origin="http://localhost:5173")
    async with (
        running_podium(config) as pod,
        aiohttp.ClientSession() as session,
        session.options(
            f"{pod.base_url}/api/sessions",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type, authorization",
            },
        ) as resp,
    ):
        assert resp.status == 204
        assert resp.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
        assert "POST" in resp.headers["Access-Control-Allow-Methods"]
        assert "content-type" in resp.headers["Access-Control-Allow-Headers"]


@pytest.mark.asyncio
async def test_cors_preflight_not_blocked_by_auth(podium_config) -> None:
    """With credentials configured, preflight is still not blocked by auth (preflight carries no user credentials; answered in the outermost middleware)."""
    config = replace(podium_config, cors_origin="http://localhost:5173", api_token="tok-w4")
    async with (
        running_podium(config) as pod,
        aiohttp.ClientSession() as session,
        session.options(
            f"{pod.base_url}/api/sessions",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
            },
        ) as resp,
    ):
        assert resp.status == 204


@pytest.mark.asyncio
async def test_cors_header_on_api_error_responses(podium_config) -> None:
    """The CORS header also lands on API error responses (e.g. 401) so the frontend can read the failure reason."""
    config = replace(podium_config, cors_origin="http://localhost:5173", api_token="tok-w4")
    async with (
        running_podium(config) as pod,
        aiohttp.ClientSession() as session,
        session.get(
            f"{pod.base_url}/api/sessions", headers={"Origin": "http://localhost:5173"}
        ) as resp,
    ):
        assert resp.status == 401
        assert resp.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"


# ---- CLI subprocess: --webroot startup shapes ----


def _free_port() -> int:
    """Ask the system for a free port (for subprocess tests)."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_url(url: str, timeout: float = 15.0) -> str:
    """Poll a URL until it returns 200 (for subprocess tests, without the async client)."""
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                return resp.read().decode("utf-8")
        except OSError as exc:  # connection refused while the server is not ready yet
            last_error = exc
            time.sleep(0.1)
    raise AssertionError(f"{url} did not become ready within {timeout}s: {last_error}")


def _http_status(port: int, path: str) -> tuple[int, str | None]:
    """Issue one bare HTTP GET and return (status, Location header) (no redirect following)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", path)
    resp = conn.getresponse()
    status, location = resp.status, resp.getheader("Location")
    resp.read()
    conn.close()
    return status, location


def test_cli_serve_with_webroot(podium_config, tmp_path) -> None:
    """Subprocess shape: with --webroot, / and /web 302 -> /web/ and the startup info contains the Web UI line."""
    webroot = make_webroot(tmp_path)
    home = tmp_path / "podium-home"
    port = _free_port()
    env = dict(os.environ)
    for name in podium_env_vars():
        env.pop(name, None)
    # 前缀清理会顺带清掉提交等待窗口的测试钩子，子进程保持继承缩短后的值
    env["PODIUM_SUBMIT_GRACE_SECONDS"] = TEST_SUBMIT_GRACE_SECONDS
    env["HOME"] = str(tmp_path / "home")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "podium",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--home",
            str(home),
            "--webroot",
            str(webroot),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    try:
        body = _wait_url(
            f"http://127.0.0.1:{port}/"
        )  # urllib follows the 302 to /web/ automatically
    except BaseException:
        proc.kill()
        proc.communicate()
        raise
    assert WEB_INDEX in body
    # / and /web (no trailing slash) explicitly 302-normalize to /web/
    for path in ("/", "/web"):
        status, location = _http_status(port, path)
        assert status == 302, f"GET {path} should return 302"
        assert location == "/web/"
    # /web/ is 200 directly; missed paths 404
    assert _http_status(port, "/web/")[0] == 200
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/web/no-such-page", timeout=5)
        raise AssertionError("a missed path should return 404")
    except urllib.error.HTTPError as exc:
        assert exc.code == 404
    proc.send_signal(signal.SIGTERM)
    output, _ = proc.communicate(timeout=15)
    assert proc.returncode == 0
    assert "Web UI" in output
    assert "/web/" in output


def test_cli_serve_with_missing_webroot_entry_points_404(podium_config, tmp_path) -> None:
    """Subprocess shape: with --webroot pointing at a missing directory the Web UI entry points answer 404 (no Web UI line) and the API works.

    An explicit missing directory is given for determinism: this repo installs
    musical in editable mode, so starting without --webroot would legitimately
    serve the Web UI via the probe (the missing-directory branch of the
    default derivation chain is covered by in-process cases).
    """
    home = tmp_path / "podium-home"
    missing = tmp_path / "no-such-webroot"
    port = _free_port()
    env = dict(os.environ)
    for name in podium_env_vars():
        env.pop(name, None)
    # 前缀清理会顺带清掉提交等待窗口的测试钩子，子进程保持继承缩短后的值
    env["PODIUM_SUBMIT_GRACE_SECONDS"] = TEST_SUBMIT_GRACE_SECONDS
    env["HOME"] = str(tmp_path / "home")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "podium",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--home",
            str(home),
            "--webroot",
            str(missing),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    try:
        body = _wait_url(f"http://127.0.0.1:{port}/api/health")
    except BaseException:
        proc.kill()
        proc.communicate()
        raise
    assert '"status": "ok"' in body
    assert _http_status(port, "/")[0] == 404
    assert _http_status(port, "/web/")[0] == 404
    proc.send_signal(signal.SIGTERM)
    output, _ = proc.communicate(timeout=15)
    assert proc.returncode == 0
    assert "Web UI" not in output

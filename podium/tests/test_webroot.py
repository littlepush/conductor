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
  validation, so the tests do the same);
- the settings API: GET /api/settings/webroot returns the current and the
  startup directory; PUT validates the new directory at the write entrance
  (non-empty string, `~` expansion, absolute resolution against the process
  working directory for relative paths, existing directory) and only then
  replaces `path`; invalid input keeps the current value and answers the
  uniform 400; switching back is a plain PUT of `startup_path`;
- restart: a real CLI process restarted with the same arguments serves the
  startup directory again (the state never leaves memory);
- symlinks: a symlink pointing at a directory counts (the resolved target
  is stored), a symlink pointing at a file fails the directory check.

Run: uv run pytest podium/tests/test_webroot.py
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web

from conftest import TEST_SUBMIT_GRACE_SECONDS, podium_env_vars, running_podium
from podium.appkeys import KEY_WEBROOT_STATE
from podium.server import _register_static_routes
from podium.webroot import WebrootState
from test_web_static import WEB_INDEX, _free_port, _wait_url, bare_server, make_webroot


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


# ---- The settings API (GET / PUT /api/settings/webroot) ----


@pytest.mark.asyncio
async def test_settings_api_get_returns_current_and_startup(podium_config, tmp_path) -> None:
    """GET /api/settings/webroot returns both the current directory and the startup directory (equal at startup)."""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot)
    async with (
        running_podium(config) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/settings/webroot") as resp,
    ):
        assert resp.status == 200
        body = await resp.json()
        assert body == {"path": str(webroot.resolve()), "startup_path": str(webroot.resolve())}


@pytest.mark.asyncio
async def test_settings_api_put_switches_directory(podium_config, tmp_path) -> None:
    """PUT replaces `path` after validation and the new directory serves the next request; a PUT of `startup_path` switches back."""
    webroot_a = make_webroot(tmp_path)
    webroot_b = tmp_path / "build-b"
    webroot_b.mkdir()
    (webroot_b / "index.html").write_text("BUILD-B-INDEX", encoding="utf-8")
    config = replace(podium_config, webroot=webroot_a)
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        async with session.put(
            f"{pod.base_url}/api/settings/webroot", json={"path": str(webroot_b)}
        ) as resp:
            assert resp.status == 200
            body = await resp.json()
            assert body == {
                "path": str(webroot_b.resolve()),
                "startup_path": str(webroot_a.resolve()),
            }

        # The static handler follows the new directory from the next request on
        async with session.get(f"{pod.base_url}/web/") as resp:
            assert resp.status == 200
            assert await resp.text() == "BUILD-B-INDEX"

        # Switching back to the startup directory is a plain PUT of startup_path (the reset operation)
        async with session.put(
            f"{pod.base_url}/api/settings/webroot", json={"path": str(webroot_a.resolve())}
        ) as resp:
            assert resp.status == 200
            body = await resp.json()
            assert body == {
                "path": str(webroot_a.resolve()),
                "startup_path": str(webroot_a.resolve()),
            }
        async with session.get(f"{pod.base_url}/web/") as resp:
            assert resp.status == 200
            assert await resp.text() == WEB_INDEX


@pytest.mark.asyncio
async def test_settings_api_put_normalizes_tilde_and_relative_paths(
    podium_config, tmp_path, monkeypatch
) -> None:
    """`~` expands against HOME; a relative path resolves against the process working directory."""
    tilde_dir = tmp_path / "home" / "web-tilde"
    tilde_dir.mkdir(parents=True)
    rel_dir = tmp_path / "web-rel"
    rel_dir.mkdir()
    config = replace(podium_config, webroot=make_webroot(tmp_path))
    monkeypatch.chdir(tmp_path)
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        async with session.put(
            f"{pod.base_url}/api/settings/webroot", json={"path": "~/web-tilde"}
        ) as resp:
            assert resp.status == 200
            body = await resp.json()
            assert body["path"] == str(tilde_dir.resolve())
        async with session.put(
            f"{pod.base_url}/api/settings/webroot", json={"path": "web-rel"}
        ) as resp:
            assert resp.status == 200
            body = await resp.json()
            assert body["path"] == str(rel_dir.resolve())


@pytest.mark.asyncio
async def test_settings_api_put_accepts_directory_without_index(podium_config, tmp_path) -> None:
    """A directory without index.html is still a valid webroot: the write check only requires an existing directory."""
    empty_dir = tmp_path / "empty-build"
    empty_dir.mkdir()
    config = replace(podium_config, webroot=make_webroot(tmp_path))
    async with (
        running_podium(config) as pod,
        aiohttp.ClientSession() as session,
        session.put(f"{pod.base_url}/api/settings/webroot", json={"path": str(empty_dir)}) as resp,
    ):
        assert resp.status == 200
        body = await resp.json()
        assert body["path"] == str(empty_dir.resolve())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"path": ""},
        {"path": 42},
        {"path": None},
        {"path": ["not", "a", "string"]},
    ],
    ids=["missing-key", "empty-string", "number", "null", "array"],
)
async def test_settings_api_put_rejects_non_string_paths(podium_config, tmp_path, payload) -> None:
    """A missing / empty / non-string `path` answers the uniform 400 and leaves the current value unchanged."""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot)
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        async with session.put(f"{pod.base_url}/api/settings/webroot", json=payload) as resp:
            assert resp.status == 400
            body = await resp.json()
            assert body["error"]["code"] == "bad_request"
        async with session.get(f"{pod.base_url}/api/settings/webroot") as resp:
            assert (await resp.json())["path"] == str(webroot.resolve())


def _cli_env(tmp_path: Path) -> dict[str, str]:
    """Environment for a CLI subprocess test: no inherited PODIUM_* variables, an isolated HOME, and the shortened submit grace window."""
    env = dict(os.environ)
    for name in podium_env_vars():
        env.pop(name, None)
    env["PODIUM_SUBMIT_GRACE_SECONDS"] = TEST_SUBMIT_GRACE_SECONDS
    env["HOME"] = str(tmp_path / "home")
    return env


def _request_json(
    port: int, method: str, path: str, payload: dict | None = None
) -> tuple[int, dict]:
    """One JSON request against a CLI subprocess; the unified 400 body comes back as JSON too."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_restart_restores_startup_directory(podium_config, tmp_path) -> None:
    """The state lives only in memory: a real podium process restarted with the same arguments serves the startup directory again, no matter what the previous process switched to."""
    webroot_a = make_webroot(tmp_path)
    webroot_b = tmp_path / "build-b"
    webroot_b.mkdir()
    (webroot_b / "index.html").write_text("BUILD-B-INDEX", encoding="utf-8")
    home = tmp_path / "podium-home"
    port = _free_port()
    env = _cli_env(tmp_path)
    args = [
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
        str(webroot_a),
    ]

    def start() -> subprocess.Popen[str]:
        return subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env
        )

    proc = start()
    try:
        _wait_url(f"http://127.0.0.1:{port}/api/health")
        status, body = _request_json(port, "PUT", "/api/settings/webroot", {"path": str(webroot_b)})
        assert status == 200
        assert body["path"] == str(webroot_b.resolve())
        status, body = _request_json(port, "GET", "/api/settings/webroot")
        assert status == 200
        assert body["path"] == str(webroot_b.resolve())
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=15)
        assert proc.returncode == 0
    except BaseException:
        proc.kill()
        proc.communicate()
        raise

    # Restart with the same arguments: the in-memory switch is gone
    proc = start()
    try:
        _wait_url(f"http://127.0.0.1:{port}/api/health")
        status, body = _request_json(port, "GET", "/api/settings/webroot")
        assert status == 200
        assert body == {
            "path": str(webroot_a.resolve()),
            "startup_path": str(webroot_a.resolve()),
        }
        assert WEB_INDEX in _wait_url(f"http://127.0.0.1:{port}/web/")
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=15)
        assert proc.returncode == 0
    except BaseException:
        proc.kill()
        proc.communicate()
        raise


@pytest.mark.asyncio
async def test_settings_api_put_accepts_symlink_to_directory(podium_config, tmp_path) -> None:
    """A symlink pointing at a directory counts: the PUT stores the resolved target, a symlink pointing at a file fails the directory check."""
    real = tmp_path / "real-build"
    real.mkdir()
    dir_link = tmp_path / "dir-link"
    dir_link.symlink_to(real, target_is_directory=True)
    a_file = tmp_path / "a-file"
    a_file.write_text("not a directory", encoding="utf-8")
    file_link = tmp_path / "file-link"
    file_link.symlink_to(a_file)
    config = replace(podium_config, webroot=make_webroot(tmp_path))
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        async with session.put(
            f"{pod.base_url}/api/settings/webroot", json={"path": str(dir_link)}
        ) as resp:
            assert resp.status == 200
            assert (await resp.json())["path"] == str(real.resolve())
        async with session.put(
            f"{pod.base_url}/api/settings/webroot", json={"path": str(file_link)}
        ) as resp:
            assert resp.status == 400
            assert (await resp.json())["error"]["code"] == "bad_request"


@pytest.mark.asyncio
async def test_settings_api_put_rejects_missing_directory_and_file(podium_config, tmp_path) -> None:
    """A nonexistent path and a regular file both fail the existing-directory check; the current value stays unchanged."""
    webroot = make_webroot(tmp_path)
    a_file = tmp_path / "a-file"
    a_file.write_text("not a directory", encoding="utf-8")
    config = replace(podium_config, webroot=webroot)
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        for raw in (str(tmp_path / "no-such-dir"), str(a_file)):
            async with session.put(
                f"{pod.base_url}/api/settings/webroot", json={"path": raw}
            ) as resp:
                assert resp.status == 400
                body = await resp.json()
                assert body["error"]["code"] == "bad_request"
                assert raw in body["error"]["message"]
        async with session.get(f"{pod.base_url}/api/settings/webroot") as resp:
            assert (await resp.json())["path"] == str(webroot.resolve())

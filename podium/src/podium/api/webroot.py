"""The webroot settings endpoints (work item #271, api.md §12.5).

The desktop Debug page reads and replaces the Web UI static directory while
the process is running. Both values live in the in-process WebrootState
(podium/webroot.py): `path` is the directory static requests currently read,
`startup_path` is the startup directory (never changes in this process; a
restart serves the startup configuration again).

Endpoints:

- GET /api/settings/webroot — the current values
  {"path": "...", "startup_path": "..."};
- PUT /api/settings/webroot — body {"path": "..."} replaces the current
  directory. The new directory is validated here, at the write entrance
  (normalize_webroot_dir): `path` must be a non-empty string, `~` is expanded,
  the result is resolved to an absolute path (a relative path resolves against
  the process working directory) and must be an existing directory. Any
  failure returns the uniform 400 and the current value stays unchanged.
  There is no index.html or build artifact check, and no dedicated reset
  endpoint: switching back to the startup directory is a plain PUT of
  `startup_path` (the Debug page's Reset button does exactly that).
"""

from __future__ import annotations

from aiohttp import web

from podium.api.errors import bad_request, parse_json_body
from podium.appkeys import KEY_WEBROOT_STATE
from podium.webroot import WebrootState, normalize_webroot_dir


def _payload(state: WebrootState) -> dict[str, str]:
    """The response body: the current directory and the startup directory."""
    return {"path": str(state.path), "startup_path": str(state.startup_path)}


async def get_webroot(request: web.Request) -> web.Response:
    """GET /api/settings/webroot: the current directory and the startup directory."""
    state: WebrootState = request.app[KEY_WEBROOT_STATE]
    return web.json_response(_payload(state))


async def put_webroot(request: web.Request) -> web.Response:
    """PUT /api/settings/webroot: replace the current directory after validation (a 400 keeps the current value)."""
    body = await parse_json_body(request)
    if body is None:
        return bad_request("request body must be a JSON object")
    try:
        target = normalize_webroot_dir(body.get("path"))
    except ValueError as exc:
        return bad_request(str(exc))
    state: WebrootState = request.app[KEY_WEBROOT_STATE]
    state.path = target
    return web.json_response(_payload(state))


def register_routes(app: web.Application) -> None:
    """Mount the webroot settings routes (GET / PUT /api/settings/webroot)."""
    app.router.add_get("/api/settings/webroot", get_webroot)
    app.router.add_put("/api/settings/webroot", put_webroot)

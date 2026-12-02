"""The loopback-only conductor account management endpoints (design doc §6).

These endpoints are how stand and the `podium account` CLI drive the remote
feature; they are served by the existing podium listener and never exposed
through the tunnel (the conductor's proxy excludes `/api/conductor/*`, and
the connector's path validation rejects it too).

Security order (design doc §6): the loopback check happens in a middleware
that runs BEFORE the general `/api/*` credential check, so a request from a
non-local address cannot call them even when it carries the local Basic/API
credential. The check reads only the transport-layer peer address.

Endpoints:
    GET    /api/conductor/account       -> the status snapshot
    PUT    /api/conductor/remote        -> validate + persist the settings, rewire
    POST   /api/conductor/account/login -> start a device authorization
    DELETE /api/conductor/account       -> sign out (503 keeps the authorization)

Usage examples (local only):
    curl http://127.0.0.1:4099/api/conductor/account
    curl -X PUT -d '{"remote_enabled": true, "conductor_url": "https://conductor.example"}' \
         http://127.0.0.1:4099/api/conductor/remote
"""

from __future__ import annotations

from aiohttp import web

from podium.api.errors import bad_request, parse_json_body
from podium.appkeys import KEY_REMOTE
from podium.auth import is_loopback
from podium.remote.manager import RemoteError, RemoteManager

MANAGEMENT_API_PREFIX = "/api/conductor"


@web.middleware
async def local_only_guard(request: web.Request, handler) -> web.StreamResponse:
    """Reject non-loopback callers of /api/conductor/* before any credential check (§6)."""
    path = request.path
    if (
        path == MANAGEMENT_API_PREFIX or path.startswith(MANAGEMENT_API_PREFIX + "/")
    ) and not is_loopback(request.remote or ""):
        return web.json_response(
            {
                "error": {
                    "code": "forbidden",
                    "message": "this endpoint accepts local connections only",
                }
            },
            status=403,
        )
    return await handler(request)


async def get_account(request: web.Request) -> web.Response:
    """GET /api/conductor/account: the current status snapshot (§6)."""
    manager: RemoteManager = request.app[KEY_REMOTE]
    return web.json_response(manager.status())


async def put_remote(request: web.Request) -> web.Response:
    """PUT /api/conductor/remote: validate + persist the settings and rewire (§6)."""
    body = await parse_json_body(request)
    if body is None:
        return bad_request("request body must be a JSON object")
    manager: RemoteManager = request.app[KEY_REMOTE]
    try:
        status = await manager.apply_remote_settings(
            body.get("remote_enabled"),
            body.get("conductor_url"),
            body.get("device_name"),
            configuration_saved=body.get("configuration_saved", False),
        )
    except RemoteError as exc:
        return web.json_response(
            {"error": {"code": exc.code, "message": exc.message}}, status=exc.status
        )
    return web.json_response(status)


async def post_login(request: web.Request) -> web.Response:
    """POST /api/conductor/account/login: start a device authorization (§6)."""
    body = await parse_json_body(request)
    if body is None:
        return bad_request("request body must be a JSON object")
    manager: RemoteManager = request.app[KEY_REMOTE]
    try:
        payload = await manager.begin_login(body.get("device_name"), body.get("site_url"))
    except RemoteError as exc:
        return web.json_response(
            {"error": {"code": exc.code, "message": exc.message}}, status=exc.status
        )
    return web.json_response(payload, status=201)


async def delete_account(request: web.Request) -> web.Response:
    """DELETE /api/conductor/account: sign out after the conductor confirmed (§6)."""
    manager: RemoteManager = request.app[KEY_REMOTE]
    try:
        await manager.sign_out()
    except RemoteError as exc:
        return web.json_response(
            {"error": {"code": exc.code, "message": exc.message}}, status=exc.status
        )
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """Mount the four management endpoints (before the /api catch-all fallback)."""
    app.router.add_get("/api/conductor/account", get_account)
    app.router.add_put("/api/conductor/remote", put_remote)
    app.router.add_post("/api/conductor/account/login", post_login)
    app.router.add_delete("/api/conductor/account", delete_account)

"""The aiohttp application assembly and process entry (design doc §4, §6).

One middleware turns every error into the uniform JSON shape (design doc
§4), the second enforces the browser Origin rule: state-changing requests
that carry cookies must come from the conductor site's own origin (design
doc §4; iOS and podium requests authenticate with bearer tokens and carry no
cookies, so they are unaffected). The persistence context opens the SQLite
database, runs schema creation / migrations, and wires the store, the rate
limiter and the presence registry into the app.

Usage examples:
    app = create_app(load_config())
    web.run_app(app, host=..., port=...)
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

from aiohttp import web

from conductor_service.api import register_api_routes
from conductor_service.config import Config, same_origin
from conductor_service.db import Database
from conductor_service.errors import error_code_for_status, error_response
from conductor_service.keys import (
    KEY_CONFIG,
    KEY_PRESENCE,
    KEY_RATE_LIMITER,
    KEY_STORE,
)
from conductor_service.presence import ServicePresence
from conductor_service.proxy import register_proxy_routes
from conductor_service.proxy.protocol import raw_path_problem
from conductor_service.proxy.tunnel import KEY_TUNNELS
from conductor_service.ratelimit import RateLimiter
from conductor_service.site_pages import register_site_routes
from conductor_service.store import Store

logger = logging.getLogger(__name__)

_API_SCOPE = "/api/conductor/"
_SERVICE_PREFIX = "/p/"
_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "DELETE", "PATCH"})


@web.middleware
async def error_shape_middleware(request: web.Request, handler) -> web.StreamResponse:
    """Render every error (router, handler or unexpected) in the uniform JSON shape."""
    try:
        return await handler(request)
    except web.HTTPException as exc:
        if exc.status < 400:
            raise  # redirects and other 2xx/3xx answers pass through untouched
        return error_response(
            exc.status, error_code_for_status(exc.status), exc.reason or "request failed"
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(
            "unhandled error while serving %s %s",
            request.method,
            redact_path_for_logs(request.path),
        )
        return error_response(500, "internal_error", "internal server error")


def redact_path_for_logs(path: str) -> str:
    """A log-safe request path: query strings dropped, short codes redacted (design doc §6, §9).

    Credentials must never enter logs. The device confirmation read carries
    the user code as its last path segment, so that segment is replaced with
    a placeholder; everything else in the path is structural and stays.
    """
    path = path.split("?", 1)[0]
    prefix = f"{_API_SCOPE}device-codes/"
    if path.startswith(prefix) and len(path) > len(prefix):
        return f"{prefix}{{redacted}}"
    return path


@web.middleware
async def proxy_path_middleware(request: web.Request, handler) -> web.StreamResponse:
    """Reject proxied request targets that hide path trickery (design doc §4).

    An encoded slash, a backslash, an empty path segment or a `.` / `..`
    segment answers 400 before routing touches the request; the connector
    re-checks the decoded path it receives.
    """
    if request.path.startswith(_SERVICE_PREFIX):
        problem = raw_path_problem(request.raw_path)
        if problem is not None:
            return error_response(400, "bad_request", f"malformed request path: {problem}")
    return await handler(request)


@web.middleware
async def browser_origin_middleware(request: web.Request, handler) -> web.StreamResponse:
    """Reject state-changing cookie requests whose Origin is not the conductor site.

    The rule covers the account APIs and the proxied service paths alike
    (design doc §4); iOS and podium requests authenticate with bearer tokens
    and carry no cookies, so they are unaffected.
    """
    if (
        request.method in _STATE_CHANGING_METHODS
        and (request.path.startswith(_API_SCOPE) or request.path.startswith(_SERVICE_PREFIX))
        and request.headers.get("Cookie")
    ):
        origin = request.headers.get("Origin")
        if origin is None or not same_origin(origin, request.app[KEY_CONFIG].public_url):
            return error_response(
                403,
                "forbidden",
                "browser requests that change data must come from the conductor site",
            )
    return await handler(request)


async def _persistence(app: web.Application) -> AsyncIterator[None]:
    """Open the database and wire the storage objects; close everything on shutdown."""
    config = app[KEY_CONFIG]
    config.home.mkdir(parents=True, exist_ok=True)
    db = Database(config.db_path)
    await db.connect()
    try:
        await db.init_schema()
    except BaseException:
        await db.close()
        raise
    store = Store(db)
    app[KEY_STORE] = store
    app[KEY_RATE_LIMITER] = RateLimiter(store)
    yield
    await db.close()


def create_app(config: Config, presence: ServicePresence | None = None) -> web.Application:
    """Assemble the aiohttp application (route table + middlewares + lifecycle)."""
    app = web.Application(
        middlewares=[
            error_shape_middleware,
            proxy_path_middleware,
            browser_origin_middleware,
        ]
    )
    app[KEY_CONFIG] = config
    app[KEY_PRESENCE] = presence if presence is not None else ServicePresence()
    app[KEY_TUNNELS] = {}
    app.cleanup_ctx.append(_persistence)
    register_api_routes(app)
    register_proxy_routes(app)
    register_site_routes(app)
    return app


async def serve(config: Config, presence: ServicePresence | None = None) -> None:
    """Run the service until cancelled (the CLI's process body)."""
    app = create_app(config, presence)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host=config.host, port=config.port)
    await site.start()
    logger.info(
        "conductor service listening on %s:%s (public url %s)",
        config.host,
        config.port,
        config.public_url,
    )
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()

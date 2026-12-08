"""podium server assembly (design doc §5.2 server.py / §6.7 startup and shutdown).

S1 routing: /api/health (public, no auth) + /ws/baton + binding HTTP
(internal endpoints, double-protected by the auth middleware); the public
/api/* session endpoints arrived in S2.

W4 follow-up: Web static hosting (--webroot; routes registered after all API /
WS routes, the handler explicitly excludes the /api and /ws prefixes) and
development CORS (--cors-origin, applies to /api/* only).

W12 follow-up (musical integration): static assets live under the /web/ path
prefix — GET / and GET /web answer 302 redirecting to /web/, the wildcard
route is /web/{tail:.*}; webroot lookup goes through $home/share/web first,
then scans sys.path via musical_webroot() for the musical build under
conductor/musical (solution req-musical-web-framework §4.5); with the static
mount only covering the /web/ prefix, other unmatched root-level paths are
covered by a final catch-all 404 route (/{tail:.*}) so the "uniform error
shape" semantics hold.

W7 follow-up: GET /api/stats token and task timing statistics (read-only
aggregation, see api.md §14).

W11 follow-up: POST /api/uploads attachment upload (multipart -> staging
area, see api.md §15); the request body limit is raised to 50 MiB + 1 MiB
(the transport-layer prerequisite for the upload endpoint; the aiohttp
default of 1 MiB would 413 at the transport layer); a periodic staging
cleanup runs in the lifecycle (once at startup, then daily).

W9 follow-up: WS /ws/terminal server terminal channel (PTY subprocess, see
api.md §16). On by default, no terminal-specific security restriction
(follows the global auth); when started without credentials, a
terminal-specific risk notice is logged in addition to the existing
"auth disabled" warning (duty of disclosure, full wording in api.md §16).

Work item #271: the served directory lives in an in-process WebrootState
(current `path` plus the fixed `startup_path`); the static routes are always
registered and each request reads the current `path`, so the settings API
can switch the directory without a restart and a restart restores the
startup directory.

Startup order (§6.7): create directories -> logging -> app startup hook
(open database and create tables -> assemble store/bus/turn_manager ->
**startup recovery**) -> probe baton (failure only logs a warning, never
blocks) -> start listening -> console startup info;
Shutdown (SIGTERM / SIGINT): stop accepting new connections -> SIGTERM
in-flight baton processes (reap within 10s) -> close the database -> exit.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import sys
from uuid import UUID

from aiohttp import web

from podium import __version__, mcp_server, terminal, ws_client
from podium.api import agents_md as api_agents_md
from podium.api import custom_skins as api_custom_skins
from podium.api import fs as api_fs
from podium.api import last_selected as api_last_selected
from podium.api import managed as api_managed
from podium.api import mcp as api_mcp
from podium.api import opened_sessions as api_opened_sessions
from podium.api import providers as api_providers
from podium.api import queue as api_queue
from podium.api import sessions as api_sessions
from podium.api import skills as api_skills
from podium.api import stats as api_stats
from podium.api import sync as api_sync
from podium.api import templates as api_templates
from podium.api import turns as api_turns
from podium.api import uploads as api_uploads
from podium.api import webroot as api_webroot
from podium.appkeys import (
    KEY_BATON_LIMITER,
    KEY_BATON_VERSION,
    KEY_BUS,
    KEY_CONFIG,
    KEY_DB,
    KEY_EXTENSIONS,
    KEY_MANAGED_SERVICE,
    KEY_METADATA,
    KEY_METADATA_REFRESHER,
    KEY_PROVISIONING,
    KEY_QUEUE_MANAGER,
    KEY_REMOTE,
    KEY_SPAWN_ENV,
    KEY_STORE,
    KEY_TERMINAL,
    KEY_TITLE_TASKS,
    KEY_TURN_MANAGER,
    KEY_WEBROOT_STATE,
    KEY_WS_BATON_CONNS,
    KEY_WS_CLIENTS,
)
from podium.auth import access_control, is_api_or_ws_path
from podium.baton_limiter import BatonProcessLimiter
from podium.bus import Bus
from podium.conductor.artifacts import configure_artifact_byte_limit
from podium.conductor.llm_extract import configure_request_timeout
from podium.conductor.renderer import configure_prompt_byte_limit
from podium.config import Config
from podium.db import Database
from podium.extensions import ExtensionStore
from podium.ids import now_ts
from podium.internal import baton_ws, binding
from podium.logging_setup import (
    AccessLogger,
    configure_logging,
    print_shutdown_info,
    print_startup_info,
    print_stopping_info,
)
from podium.managed_service import ManagedService
from podium.managed_store import ManagedIdentity, ManagedStore
from podium.metadata_refresher import MetadataRefresher
from podium.metadata_service import MetadataService
from podium.postgres_store import PostgresDatabase
from podium.provider_auth import ManagedProviderAuth
from podium.provider_checkpoint import ProviderCheckpointManager
from podium.provider_monitor import ProviderMonitor
from podium.provisioning import ProvisioningService
from podium.remote import api as remote_api
from podium.remote.manager import RemoteManager
from podium.store import Store
from podium.turn_manager import TurnManager
from podium.uploads import CLEANUP_INTERVAL_SECONDS, UploadStore
from podium.webroot import WebrootState

PROTOCOL_VERSION = 1
BATON_PROBE_TIMEOUT_SECONDS = 5.0
# AppRunner.shutdown_timeout: the cap of the two connection-drain waits of server.shutdown (§4.3)
HTTP_SHUTDOWN_TIMEOUT_SECONDS = 5.0
# The total shutdown budget of serve(): a cleanup exceeding it logs critical and forces the exit (§4.3)
SHUTDOWN_TOTAL_BUDGET_SECONDS = 45.0

_logger = logging.getLogger("podium")


async def probe_baton(
    baton_exec: str, baton_limiter: BatonProcessLimiter | None = None
) -> str | None:
    """Probe the baton version (`<baton_exec> --version`, hard kill on timeout).

    A probe failure only logs a warning and returns None; it never blocks
    startup (design doc D12 / §6.7).
    """
    try:
        limiter = baton_limiter or BatonProcessLimiter()
        proc = await limiter.spawn(
            "startup-version-probe",
            baton_exec,
            "--version",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        _logger.warning(
            "baton probe failed (%s): baton is required to publish turns; set --baton-exec to specify a path",
            exc,
        )
        return None
    output_complete = False
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), BATON_PROBE_TIMEOUT_SECONDS)
        output_complete = True
    except TimeoutError:
        proc.kill()
        await proc.communicate()
        output_complete = True
        _logger.warning(
            "baton --version timed out after %.0f seconds, skipping the version probe",
            BATON_PROBE_TIMEOUT_SECONDS,
        )
        return None
    finally:
        await limiter.complete(proc, output_complete=output_complete)
    if proc.returncode != 0:
        _logger.warning(
            "baton --version exited with code %s, skipping the version probe", proc.returncode
        )
        return None
    text = stdout.decode("utf-8", errors="replace").strip()
    # The output looks like "baton 1.0.0"; take the last segment as the version.
    return text.split()[-1] if text else None


async def handle_health(request: web.Request) -> web.Response:
    """GET /api/health: health check (never authed; read-only version info, nothing sensitive)."""
    return web.json_response(
        {
            "status": "ok",
            "version": __version__,
            "protocol": PROTOCOL_VERSION,
            "baton_version": request.app[KEY_BATON_VERSION],
        }
    )


async def _shutdown_hook(app: web.Application) -> None:
    """The on_shutdown active-close chain: client subscriptions -> terminal sessions -> baton reconcile -> leftover baton connections.

    aiohttp fires on_shutdown right after the listening socket closes and before
    the connection drain and the cleanup context: this is the earliest point
    where the long-lived connections can be closed actively, so the two
    server.shutdown drain waits (capped by HTTP_SHUTDOWN_TIMEOUT_SECONDS) get
    nothing left to wait for. Every step is wrapped in its own try/except — an
    on_shutdown exception propagates into runner.cleanup() and would break the
    whole chain, so a single failing step is logged and skipped. All components
    are taken with app.get(...): when startup did not finish, whichever is
    missing is skipped. The order matters: the client / terminal connections
    carry no data to save (history and state live in the database), so they
    close first and give the "stopping" feedback early; the baton channel
    carries the in-flight event uplink and must close only after the data is
    confirmed saved.
    """
    if KEY_WS_CLIENTS in app:
        try:
            await ws_client.close_all(app)
        except Exception:
            _logger.exception("shutdown: closing the client subscription connections failed")
    if KEY_TERMINAL in app:
        try:
            await app[KEY_TERMINAL].close_all()
        except Exception:
            _logger.exception("shutdown: closing the terminal sessions failed")
    if KEY_PROVISIONING in app:
        try:
            await app[KEY_PROVISIONING].wait_idle()
        except Exception:
            _logger.exception("shutdown: waiting for the in-flight sync round failed")
    if KEY_TURN_MANAGER in app:
        try:
            await app[KEY_TURN_MANAGER].shutdown_gracefully()
        except Exception:
            _logger.exception("shutdown: the baton reconciliation failed")
    if KEY_WS_BATON_CONNS in app:
        try:
            await baton_ws.close_all(app)
        except Exception:
            _logger.exception("shutdown: closing the leftover baton connections failed")


async def _lifecycle(app: web.Application) -> None:
    """App lifecycle: create directories, open the database and create tables, assemble the core components, startup recovery; reap children and close the database on exit."""
    config: Config = app[KEY_CONFIG]
    configure_prompt_byte_limit(config.max_prompt_bytes)
    configure_artifact_byte_limit(config.max_artifact_bytes)
    configure_request_timeout(config.llm_request_timeout_seconds)
    config.ensure_dirs()
    if config.managed_mode:
        db = PostgresDatabase(
            config.managed_database_url or "",
            UUID(config.managed_enterprise_id or ""),
            UUID(config.managed_instance_id or ""),
            UUID(config.managed_boot_id or ""),
        )
    else:
        db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    assert db.connection is not None
    store = Store(db.connection, db.txn_connection)
    bus = Bus()
    baton_limiter = app[KEY_BATON_LIMITER]
    metadata_service = MetadataService(
        store=store,
        baton_exec=config.baton_exec,
        bus=bus,
        baton_limiter=baton_limiter,
    )
    extensions = ExtensionStore(config.home)
    extensions.ensure_dirs()

    cleaned = extensions.cleanup_staging()
    if cleaned:
        _logger.info("startup: removed %s leftover sync staging directories", cleaned)
    provisioning = ProvisioningService(
        store=store,
        metadata_service=metadata_service,
        extensions=extensions,
        baton_exec=config.baton_exec,
        spawn_env=app[KEY_SPAWN_ENV],
        baton_limiter=baton_limiter,
    )
    turn_manager = TurnManager(
        store=store,
        bus=bus,
        baton_exec=config.baton_exec,
        spawn_env=app[KEY_SPAWN_ENV],
        uploads_home=config.home / "uploads",
        llm_home=config.home,
        startup_timeout_seconds=config.job_startup_timeout_seconds,
        submit_grace_seconds=config.submit_grace_seconds,
        baton_limiter=baton_limiter,
    )
    app[KEY_DB] = db
    app[KEY_STORE] = store
    app[KEY_BUS] = bus
    app[KEY_METADATA] = metadata_service
    # Remote access (work item 288): settings + credentials load, tunnel start.
    # A no-op unless remote_enabled is set in $home/stand.json; a corrupt
    # settings file logs a warning and keeps the local-only behavior.
    remote_manager = RemoteManager(config)
    if not config.managed_mode:
        try:
            await remote_manager.start()
        except ValueError as exc:
            _logger.warning("remote access disabled: the remote settings are unreadable (%s)", exc)
    app[KEY_REMOTE] = remote_manager

    metadata_refresher = MetadataRefresher(
        service=metadata_service,
        store=store,
        patrol_enabled=config.metadata_refresher_enabled,
    )
    app[KEY_METADATA_REFRESHER] = metadata_refresher
    app[KEY_TITLE_TASKS] = set()
    app[KEY_EXTENSIONS] = extensions
    app[KEY_PROVISIONING] = provisioning
    app[KEY_TURN_MANAGER] = turn_manager
    app[KEY_QUEUE_MANAGER] = turn_manager.queue_manager
    managed_service = None
    if config.managed_mode:
        managed_store = await ManagedStore.connect(
            config.managed_database_url or "",
            ManagedIdentity(
                enterprise_id=UUID(config.managed_enterprise_id or ""),
                instance_id=UUID(config.managed_instance_id or ""),
                boot_id=UUID(config.managed_boot_id or ""),
            ),
            config.max_baton_processes,
        )
        managed_service = ManagedService(
            app,
            managed_store,
            provider_state=ProviderCheckpointManager(),
            provider_auth=ManagedProviderAuth(),
        )
        await managed_service.recover()
        app[KEY_MANAGED_SERVICE] = managed_service
    if not config.has_auth():
        _logger.warning(
            "no credentials configured (Basic and API token are both empty); auth is disabled, all requests are allowed"
        )
        _logger.warning(
            "terminal channel risk notice: /ws/terminal on %s:%s allows arbitrary command execution; "
            "production deployments must configure credentials or restrict access to this endpoint via an external ingress layer",
            config.host,
            config.port,
        )
    # Startup recovery (D14) must finish before listening starts (runner.setup
    # runs before site.start) so no new attach / request can arrive mid-recovery.
    if not config.managed_mode:
        await turn_manager.recover_on_startup()
    # Protocol v3 one-shot migration (#134): bodies still carrying the removed
    # top-level transitions are migrated to the Result-centric form before any
    # request can read them; every drop (status rules / max_loops / to:"failed"
    # / message) is logged for the author
    await _migrate_templates_v3(store)
    skipped_human_migrations = await store.migrate_human_input_prompts(updated_at=now_ts())
    for template_name in skipped_human_migrations:
        _logger.warning(
            "template %s: legacy Human follow-up fields could not be converted; edit and save the template",
            template_name,
        )
    # W11 staging cleanup: run once at startup, then on a daily timer (cancelled and awaited below on shutdown)
    upload_store = UploadStore(config.home / "uploads")
    cleanup_task = asyncio.create_task(_staging_cleanup_loop(upload_store))

    monitor: ProviderMonitor | None = None
    if config.provider_monitor_enabled and not config.managed_mode:
        monitor = ProviderMonitor(
            baton_exec=config.baton_exec,
            bus=bus,
            on_snapshot=metadata_refresher.observe_snapshot,
            baton_limiter=baton_limiter,
        )
        metadata_refresher.start()
        monitor.start()
    elif not config.managed_mode:
        metadata_refresher.start()
    yield
    # Shutdown order (§6.7): reap baton children first (SIGTERM + reap within 10s), then close the database
    cleanup_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await cleanup_task
    if monitor is not None:
        await monitor.stop()
    await metadata_refresher.stop()
    if KEY_REMOTE in app:
        await app[KEY_REMOTE].stop()
    await turn_manager.shutdown_gracefully()
    await baton_limiter.close()
    if managed_service is not None:
        await managed_service.close()
    await db.close()


def create_app(
    config: Config,
    *,
    baton_version: str | None = None,
    spawn_env: dict[str, str] | None = None,
    baton_limiter: BatonProcessLimiter | None = None,
) -> web.Application:
    """Assemble the aiohttp Application (route table + middleware + lifecycle).

    baton_version is probed by serve() at startup and passed in; in-process
    tests may inject a fixed value instead. spawn_env holds extra environment
    variables for spawned baton subprocesses (test isolation, e.g. HOME override).
    """
    app = web.Application(
        # local_only_guard runs before the credential middleware: the /api/conductor
        # management endpoints accept loopback connections only (design doc §6),
        # even when the caller presents a valid local Basic/API credential
        middlewares=[managed_mode_guard, remote_api.local_only_guard, cors_dev, access_control],
        # 50 MiB per-file upload limit: the aiohttp request body default of
        # 1 MiB would 413 at the transport layer; the extra 1 MiB leaves room
        # for multipart boundaries and form fields
        client_max_size=config.http_max_body_bytes or 0,
    )
    app[KEY_CONFIG] = config
    app[KEY_BATON_VERSION] = baton_version
    app[KEY_BATON_LIMITER] = baton_limiter or BatonProcessLimiter(config.max_baton_processes)
    app[KEY_SPAWN_ENV] = dict(spawn_env or {})
    app.cleanup_ctx.append(_lifecycle)

    app.on_shutdown.append(_shutdown_hook)
    app.router.add_get("/api/health", handle_health)
    if config.managed_mode:
        api_managed.register_routes(app)
    # /api/turns does not exist (review decision 8): any /api/turns* answers an explicit 404 (uniform error shape)
    app.router.add_route("*", "/api/turns{tail:.*}", _api_turns_not_found)
    api_sessions.register_routes(app)
    api_opened_sessions.register_routes(app)
    api_custom_skins.register_routes(app)
    api_last_selected.register_routes(app)
    api_uploads.register_routes(app)
    api_fs.register_routes(app)
    api_turns.register_routes(app)
    api_queue.register_routes(app)
    api_providers.register_routes(app)
    api_mcp.register_routes(app)
    api_agents_md.register_routes(app)
    api_skills.register_routes(app)
    api_sync.register_routes(app)
    api_templates.register_routes(app)
    api_stats.register_routes(app)
    api_webroot.register_routes(app)
    remote_api.register_routes(app)
    ws_client.register_routes(app)
    terminal.register_routes(app)
    baton_ws.register_routes(app)
    binding.register_routes(app)
    mcp_server.register_routes(app)
    # Catch-all 404 fallback for unknown /api and /ws paths (registered after all API / WS routes, before static)
    app.router.add_route("*", "/api{tail:.*}", _api_or_ws_not_found)
    app.router.add_route("*", "/ws{tail:.*}", _api_or_ws_not_found)
    # Static hosting is registered last (ordering constraint documented on _register_static_routes)
    _register_static_routes(app, config)
    # Final catch-all wildcard at the end of the route table: unknown /api and
    # /ws paths already have explicit fallbacks (above); with the static
    # wildcard only covering the /web/ prefix, other unmatched root-level
    # paths (like /no-such-page) hit this fallback to keep the uniform 404
    # error shape (no falling back to aiohttp's default plain-text 404)
    app.router.add_route("*", "/{tail:.*}", _fallback_not_found)
    return app


async def _migrate_templates_v3(store: Store) -> None:
    """The one-shot v2→v3 migration of stored template bodies (#134).

    A body still carrying the removed top-level `transitions` is migrated by
    conductor.templates.migrate_template_body and written back; every dropped
    piece (status conditions / max_loops / to:"failed" / message) is logged so
    the author knows what to review. Idempotent: v3 bodies pass through
    untouched (migrate returns the body itself).
    """
    import json as _json

    from podium.conductor.templates import migrate_template_body
    from podium.ids import now_ts

    rows, _total = await store.list_templates(limit=1000, offset=0)
    for row in rows:
        try:
            body = _json.loads(row["body_json"])
        except (ValueError, TypeError):
            _logger.warning("template %s: body is not JSON, migration skipped", row["name"])
            continue
        migrated, notes = migrate_template_body(body)
        if migrated is body:
            continue
        await store.update_template(
            name=row["name"],
            body_json=_json.dumps(migrated, ensure_ascii=False),
            updated_at=now_ts(),
        )
        _logger.info("template %s: migrated to protocol v3 (Result routing)", row["name"])
        for note in notes:
            _logger.warning("template %s migration note: %s", row["name"], note)


async def _staging_cleanup_loop(store: UploadStore) -> None:
    """Periodic staging cleanup (W11): run once at startup, then every 24 hours.

    Cancelled and awaited by the lifecycle context on shutdown (see
    _lifecycle). An exception inside one cleanup round must not kill the
    loop (cleanup_staging already swallows OSError per entry; this guard
    keeps the periodic task alive no matter what).
    """
    while True:
        try:
            removed = store.cleanup_staging()
            if removed:
                _logger.info(
                    "staging cleanup: removed %s staged entries older than 24 hours", removed
                )
        except Exception:  # pragma: no cover — exception guard, the normal path never reaches this
            _logger.exception("periodic staging cleanup failed; the next round will retry")
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)


def _not_found(message: str) -> web.Response:
    """The uniform 404 error shape (consistent with the public error structure in api/errors.py)."""
    return web.json_response(
        {"error": {"code": "not_found", "message": message}},
        status=404,
    )


async def _api_or_ws_not_found(request: web.Request) -> web.Response:
    """Catch-all 404 fallback for unknown /api and /ws paths.

    With the static wildcard route only covering the /web/ prefix, unknown
    /api and /ws paths no longer pass through the static handler's prefix
    exclusion; this explicit fallback keeps the uniform 404 error shape
    (convention of api/errors.py).
    """
    return _not_found("path not found")


async def _fallback_not_found(request: web.Request) -> web.Response:
    """Final catch-all 404 wildcard at the end of the route table: with static
    only covering the /web/ prefix, other unmatched root-level paths (like
    /no-such-page) get the uniform 404 error shape from this fallback."""
    return _not_found("path not found")


@web.middleware
async def cors_dev(request: web.Request, handler) -> web.StreamResponse:
    """Development CORS middleware (W4): answer CORS headers on /api/* when --cors-origin is set.

    - Active only when cors_origin is configured; off by default. In
      production the UI and the API are same-origin and this middleware is
      not needed;
    - preflight requests (OPTIONS /api/*) are answered here with 204 (before
      the auth middleware — the browser sends no user credentials on
      preflight, so it must not get a 401 from the auth check);
    - simple requests and business errors (including 401) always carry
      Access-Control-Allow-Origin;
    - applies to /api/* only: static assets are same-origin with the UI and
      need no CORS headers; WebSocket is not restricted by the browser
      same-origin policy (pair it with ?token=) and is out of scope here.
    """
    config: Config = request.app[KEY_CONFIG]
    origin = config.cors_origin
    if origin is None:
        return await handler(request)
    if request.method == "OPTIONS" and request.path.startswith("/api/"):
        response = web.Response(status=204)
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        requested_headers = request.headers.get("Access-Control-Request-Headers")
        response.headers["Access-Control-Allow-Headers"] = requested_headers or "*"
        return response
    response = await handler(request)
    if request.path.startswith("/api/"):
        response.headers["Access-Control-Allow-Origin"] = origin
    return response


@web.middleware
async def managed_mode_guard(request: web.Request, handler) -> web.StreamResponse:
    """Prevent public task mutation when Site owns managed scheduling."""
    config: Config = request.app[KEY_CONFIG]
    if not config.managed_mode:
        return await handler(request)
    raw_path = request.raw_path.split("?", 1)[0]
    if raw_path.startswith("/api/managed/v1/"):
        return await handler(request)
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and (
        raw_path == "/mcp" or raw_path.startswith("/api/sessions")
    ):
        return web.json_response(
            {
                "error": {
                    "code": "managed_mode_required",
                    "message": "task writes must use the private managed API",
                }
            },
            status=403,
        )
    return await handler(request)


def _register_static_routes(app: web.Application, config: Config) -> None:
    """Mount the Web static hosting (/web prefix): must be called after all API / WS routes are registered.

    The ordering constraint is a double safeguard:

    - aiohttp matches resources in registration order; if this wildcard
      route (/web/{tail:.*}) were registered before the API, it would match
      API requests for the same path — so it must be registered last;
    - the handler additionally excludes the /api and /ws prefixes, so even
      if the registration order were changed by mistake, the worst case is
      a 404 instead of serving API paths as static files.

    Mounting registers three routes: GET / and GET /web answer a 302
    redirect to /web/ when the current webroot directory exists (the
    unified 404 otherwise), and GET /web/{tail:.*} serves static files (an
    empty tail for /web/ serves the directory index.html).

    The routes are always registered, even when the startup webroot
    directory does not exist: the Web UI entry points then answer 404 until
    a valid directory is set at runtime, and the running process can serve
    the Web UI without a restart.
    """
    webroot = config.effective_webroot
    if not webroot.is_dir():
        _logger.info(
            "webroot directory does not exist (%s); /web/ answers 404 until a valid directory is created or set at runtime",
            webroot,
        )
    else:
        _logger.info("Web static assets mounted: %s", webroot)
    app[KEY_WEBROOT_STATE] = WebrootState(webroot)
    app.router.add_get("/", _redirect_to_web)
    app.router.add_get("/web", _redirect_to_web)
    app.router.add_get("/web/{tail:.*}", _static_file)


async def _redirect_to_web(request: web.Request) -> web.Response:
    """GET / and GET /web (no trailing slash): 302 Found, Location: /web/ when the current webroot directory exists; the unified 404 otherwise."""
    state: WebrootState = request.app[KEY_WEBROOT_STATE]
    if not state.path.is_dir():
        return _not_found("path not found")
    raise web.HTTPFound("/web/")


async def _static_file(request: web.Request) -> web.StreamResponse:
    """Static asset handler for /web/{tail}: serve files from the webroot; /api and /ws prefixes are explicitly excluded (one of the two safeguards).

    /web/ (empty tail) serves index.html; directory paths automatically try
    the index.html inside the directory; misses (including path traversal
    outside the webroot) return the uniform 404 error shape, with no
    single-page-application fallback (the frontend uses hash routing, so the
    server needs no fallback).

    The current directory is read once at request start: a directory switch
    takes effect from the next request on, an in-flight request keeps the
    directory it started with.
    """
    if is_api_or_ws_path(request.path):
        return _not_found("path not found")
    state: WebrootState = request.app[KEY_WEBROOT_STATE]
    webroot = state.path
    rel = request.match_info.get("tail", "")
    target = (webroot / rel).resolve()
    if not target.is_relative_to(webroot):
        return _not_found("path not found")
    if target.is_dir():
        target = target / "index.html"
    if not target.is_file():
        return _not_found("path not found")
    return web.FileResponse(target)


async def _api_turns_not_found(request: web.Request) -> web.Response:
    """/api/turns* is always 404: turns are not read or written individually; everything goes through the /api/sessions/{sid}/turns hierarchy."""
    return web.json_response(
        {
            "error": {
                "code": "not_found",
                "message": "/api/turns path not found (use /api/sessions/{sid}/turns)",
            }
        },
        status=404,
    )


async def serve(config: Config) -> None:
    """Start the podium server and block until an exit signal (SIGTERM / SIGINT), then shut down gracefully.

    Signal handling uses a self-installed stop event (a signal sets the event
    and the unified shutdown path runs) instead of AppRunner's GracefulExit
    exception mechanism — an exception propagating from the event loop layer
    would not pass through this coroutine, so the "print shutdown info first,
    then reap children and close the database" order could not be guaranteed.
    """
    config.ensure_dirs()
    log_path = configure_logging(config)
    baton_limiter = BatonProcessLimiter(config.max_baton_processes)
    baton_version = await probe_baton(config.baton_exec, baton_limiter)
    app = create_app(config, baton_version=baton_version, baton_limiter=baton_limiter)
    runner = web.AppRunner(
        app,
        access_log_class=AccessLogger,
        access_log=logging.getLogger("podium.access"),
        handle_signals=False,  # signal handlers are installed below instead
        shutdown_timeout=HTTP_SHUTDOWN_TIMEOUT_SECONDS,
    )
    await runner.setup()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    if (
        sys.platform == "win32"
    ):  # add_signal_handler is unavailable on Windows; fall back to signal.signal
        import signal as signal_module

        for sig in (signal_module.SIGTERM, signal_module.SIGINT):
            signal_module.signal(sig, lambda *_: stop_event.set())
    else:
        import signal as signal_module

        for sig in (signal_module.SIGTERM, signal_module.SIGINT):
            loop.add_signal_handler(sig, stop_event.set)
    site = web.TCPSite(runner, config.host, config.port)
    await site.start()
    # The server-url passed to spawned baton processes uses the actual bound port (runner.addresses is available after site.start)
    turn_manager: TurnManager = app[KEY_TURN_MANAGER]
    turn_manager.server_base_url = f"http://127.0.0.1:{runner.addresses[0][1]}"
    # Startup drain (design §4.4-3): after a restart, the head of the queue of
    # every session that is "queued with nothing in flight" starts automatically.
    # Runs after server_base_url is ready — a dequeued turn publishes through
    # the normal path, and the bridge payload needs it.
    if not config.managed_mode:
        await turn_manager.drain_startup_queues()
    # Startup auto-continue (Issue #225): every session the restart interrupted
    # gets one explicit "continue" turn. Runs after the startup drain so the
    # skip decision (busy session / queue rows) sees the drained state; the
    # PODIUM_AUTO_CONTINUE environment variable turns it off.
    if config.auto_continue_restarted:
        await turn_manager.auto_continue_restarted()

    provisioning = app[KEY_PROVISIONING]
    startup_sync_task = asyncio.create_task(provisioning.run_now("startup"))
    startup_sync_task.add_done_callback(
        lambda task: task.exception() and _logger.error("startup sync failed: %s", task.exception())
    )
    print_startup_info(config, log_path=log_path, baton_version=baton_version)
    try:
        await stop_event.wait()
    finally:
        # The stopping notice goes out before the cleanup starts (the user sees
        # what the pause is for); "podium stopped" prints only after the cleanup
        # actually completes. The total budget bounds the whole cleanup: on
        # timeout the process forces exit with code 1 (a service manager reads
        # a non-zero exit as an abnormal stop)
        print_stopping_info(turn_manager.active_turn_count)
        try:
            async with asyncio.timeout(SHUTDOWN_TOTAL_BUDGET_SECONDS):
                await runner.cleanup()
        except TimeoutError:
            _logger.critical(
                "shutdown exceeded the total budget of %.0fs; forcing exit",
                SHUTDOWN_TOTAL_BUDGET_SECONDS,
            )
            print(
                f"podium shutdown timed out after {SHUTDOWN_TOTAL_BUDGET_SECONDS:.0f}s; forcing exit",
                flush=True,
            )
            logging.shutdown()
            os._exit(1)
        print_shutdown_info()

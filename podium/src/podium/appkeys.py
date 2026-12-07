"""The single definition point of the application-level state keys (aiohttp web.AppKey; the whole repository takes keys from here).

A separate module to avoid circular imports: both the route modules
(internal/, auth) and the assembler (server) need the same batch of key
objects, and the keys themselves do not depend on any business types.
"""

from __future__ import annotations

from pathlib import Path

from aiohttp import web

from podium.baton_limiter import BatonProcessLimiter
from podium.config import Config
from podium.db import Database
from podium.webroot import WebrootState

KEY_CONFIG: web.AppKey[Config] = web.AppKey("podium.config", Config)
KEY_BATON_VERSION: web.AppKey[str | None] = web.AppKey("podium.baton_version", str | None)
KEY_BATON_LIMITER: web.AppKey[BatonProcessLimiter] = web.AppKey(
    "podium.baton_limiter", BatonProcessLimiter
)
KEY_DB: web.AppKey[Database] = web.AppKey("podium.db", Database)
KEY_STORE: web.AppKey = web.AppKey("podium.store", object)
KEY_BUS: web.AppKey = web.AppKey("podium.bus", object)
KEY_TURN_MANAGER: web.AppKey = web.AppKey("podium.turn_manager", object)
KEY_QUEUE_MANAGER: web.AppKey = web.AppKey("podium.queue_manager", object)
KEY_TURN_CTX: web.AppKey = web.AppKey("podium.turn_ctx", object)
KEY_SPAWN_ENV: web.AppKey[dict[str, str]] = web.AppKey("podium.spawn_env", dict[str, str])
KEY_METADATA: web.AppKey = web.AppKey("podium.metadata", object)
KEY_MANAGED_SERVICE: web.AppKey = web.AppKey("podium.managed_service", object)

KEY_METADATA_REFRESHER: web.AppKey = web.AppKey("podium.metadata_refresher", object)


KEY_TITLE_TASKS: web.AppKey = web.AppKey("podium.title_tasks", set)
KEY_WEBROOT_STATE: web.AppKey[WebrootState] = web.AppKey("podium.webroot_state", WebrootState)
KEY_TERMINAL: web.AppKey = web.AppKey("podium.terminal", object)

KEY_EXTENSIONS: web.AppKey = web.AppKey("podium.extensions", object)
KEY_PROVISIONING: web.AppKey = web.AppKey("podium.provisioning", object)
# The optional conductor-service integration (remote access): manager + tunnel
KEY_REMOTE: web.AppKey = web.AppKey("podium.remote", object)

# The active WebSocket connection registries: shutdown walks them to close every
# connection; each handler adds itself once ws.prepare() succeeds and removes itself
# in the finally. The type is a plain set on purpose (not the business types), so
# appkeys does not depend on the route modules and no circular import appears.
KEY_WS_CLIENTS: web.AppKey = web.AppKey("podium.ws_clients", set)
KEY_WS_BATON_CONNS: web.AppKey = web.AppKey("podium.ws_baton_conns", set)

# Request-level state keys (auth middleware -> the turn context pre-associated by /ws/baton)
REQUEST_TURN_CTX: web.RequestKey = web.RequestKey("podium.turn_ctx", object)

# Short-lived, single-use file download grants; values contain no file bytes.
KEY_DOWNLOAD_GRANTS: web.AppKey[dict[str, tuple[float, Path]]] = web.AppKey(
    "podium.download_grants", dict
)
REQUEST_DOWNLOAD_PATH: web.RequestKey = web.RequestKey("podium.download_path", Path)

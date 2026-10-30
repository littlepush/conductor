"""The single definition point of the application-level state keys (aiohttp web.AppKey; the whole repository takes keys from here).

A separate module to avoid circular imports: both the route modules
(internal/, auth) and the assembler (server) need the same batch of key
objects, and the keys themselves do not depend on any business types.
"""

from __future__ import annotations

from pathlib import Path

from aiohttp import web

from podium.config import Config
from podium.db import Database

KEY_CONFIG: web.AppKey[Config] = web.AppKey("podium.config", Config)
KEY_BATON_VERSION: web.AppKey[str | None] = web.AppKey("podium.baton_version", str | None)
KEY_DB: web.AppKey[Database] = web.AppKey("podium.db", Database)
KEY_STORE: web.AppKey = web.AppKey("podium.store", object)
KEY_BUS: web.AppKey = web.AppKey("podium.bus", object)
KEY_TURN_MANAGER: web.AppKey = web.AppKey("podium.turn_manager", object)
KEY_QUEUE_MANAGER: web.AppKey = web.AppKey("podium.queue_manager", object)
KEY_TURN_CTX: web.AppKey = web.AppKey("podium.turn_ctx", object)
KEY_SPAWN_ENV: web.AppKey[dict[str, str]] = web.AppKey("podium.spawn_env", dict[str, str])
KEY_METADATA: web.AppKey = web.AppKey("podium.metadata", object)
KEY_WEBROOT: web.AppKey[Path] = web.AppKey("podium.webroot", Path)
KEY_TERMINAL: web.AppKey = web.AppKey("podium.terminal", object)

# 活跃的 WebSocket 连接集合：服务快速关停时靠它们逐个通知并等待收尾，
# handler 在 ws.prepare() 成功后加入，在 finally 中移除。
# 这里刻意用 set 而不是业务类型，避免 appkeys 反向依赖路由模块造成循环导入。
KEY_WS_CLIENTS: web.AppKey = web.AppKey("podium.ws_clients", set)
KEY_WS_BATON_CONNS: web.AppKey = web.AppKey("podium.ws_baton_conns", set)

# Request-level state keys (auth middleware -> the turn context pre-associated by /ws/baton)
REQUEST_TURN_CTX: web.RequestKey = web.RequestKey("podium.turn_ctx", object)

"""podium 服务端组装（设计文档 §5.2 server.py / §6.7 启动与关停）。

S1 阶段路由：/api/health（对外，不鉴权）+ /ws/baton + binding HTTP
（内部端点，受 auth 中间件双层防护）；对外 /api/* 的会话接口随 S2 补齐。

启动顺序（§6.7）：建目录 → 日志 → app 启动钩子（开库建表 → 组装
store/bus/turn_manager → **启动恢复**）→ 探测 baton（失败仅警告不阻断）→
起监听 → 控制台启动信息；
关停（SIGTERM / SIGINT）：停接新连接 → 在途 baton SIGTERM 收尸（≤10s）→
关数据库 → 退出。
"""

from __future__ import annotations

import asyncio
import logging
import sys

from aiohttp import web

from podium import __version__, ws_client
from podium.api import providers as api_providers
from podium.api import queue as api_queue
from podium.api import sessions as api_sessions
from podium.api import templates as api_templates
from podium.api import turns as api_turns
from podium.appkeys import (
    KEY_BATON_VERSION,
    KEY_BUS,
    KEY_CONFIG,
    KEY_DB,
    KEY_METADATA,
    KEY_QUEUE_MANAGER,
    KEY_SPAWN_ENV,
    KEY_STORE,
    KEY_TURN_MANAGER,
)
from podium.auth import access_control
from podium.bus import Bus
from podium.config import Config
from podium.db import Database
from podium.internal import baton_ws, binding
from podium.logging_setup import (
    AccessLogger,
    configure_logging,
    print_shutdown_info,
    print_startup_info,
)
from podium.metadata_service import MetadataService
from podium.store import Store
from podium.turn_manager import TurnManager

PROTOCOL_VERSION = 1
BATON_PROBE_TIMEOUT_SECONDS = 5.0

_logger = logging.getLogger("podium")


async def probe_baton(baton_exec: str) -> str | None:
    """探测 baton 版本（`<baton_exec> --version`，超时硬杀）。

    探测失败只记警告并返回 None，不阻断启动（设计文档 D12 / §6.7）。
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            baton_exec,
            "--version",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        _logger.warning("baton 探测失败（%s）：发布任务需要 baton，可经 --baton-exec 指定路径", exc)
        return None
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), BATON_PROBE_TIMEOUT_SECONDS)
    except TimeoutError:
        proc.kill()
        _logger.warning(
            "baton --version 超时（%.0f 秒），跳过版本探测", BATON_PROBE_TIMEOUT_SECONDS
        )
        return None
    if proc.returncode != 0:
        _logger.warning("baton --version 退出码 %s，跳过版本探测", proc.returncode)
        return None
    text = stdout.decode("utf-8", errors="replace").strip()
    # 输出形如 "baton 1.0.0"，取最后一段作为版本号
    return text.split()[-1] if text else None


async def handle_health(request: web.Request) -> web.Response:
    """GET /api/health：健康检查（永不鉴权，只读版本信息，无敏感内容）。"""
    return web.json_response(
        {
            "status": "ok",
            "version": __version__,
            "protocol": PROTOCOL_VERSION,
            "baton_version": request.app[KEY_BATON_VERSION],
        }
    )


async def _lifecycle(app: web.Application) -> None:
    """app 生命周期：建目录、开库建表、组装核心组件、启动恢复；退出时收尸关库。"""
    config: Config = app[KEY_CONFIG]
    config.ensure_dirs()
    db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    bus = Bus()
    metadata_service = MetadataService(store=store, baton_exec=config.baton_exec)
    turn_manager = TurnManager(
        store=store,
        bus=bus,
        baton_exec=config.baton_exec,
        spawn_env=app[KEY_SPAWN_ENV],
    )
    app[KEY_DB] = db
    app[KEY_STORE] = store
    app[KEY_BUS] = bus
    app[KEY_METADATA] = metadata_service
    app[KEY_TURN_MANAGER] = turn_manager
    app[KEY_QUEUE_MANAGER] = turn_manager.queue_manager
    if not config.has_auth():
        _logger.warning("未配置任何凭证（Basic 与 API Token 均为空），鉴权关闭，所有请求放行")
    # 启动恢复（D14）：必须在起监听之前完成（runner.setup 先于 site.start），
    # 避免恢复期间有新 attach / 请求到达
    await turn_manager.recover_on_startup()
    yield
    # 关停顺序（§6.7）：先收 baton（SIGTERM + ≤10s 收尸），再关数据库
    await turn_manager.shutdown_gracefully()
    await db.close()


def create_app(
    config: Config,
    *,
    baton_version: str | None = None,
    spawn_env: dict[str, str] | None = None,
) -> web.Application:
    """组装 aiohttp Application（路由表 + 中间件 + 生命周期）。

    baton_version 由 serve() 启动时探测后传入；进程内测试也可注入固定值。
    spawn_env 是 spawn baton 子进程时的额外环境变量（测试隔离用，如 HOME 覆盖）。
    """
    app = web.Application(middlewares=[access_control])
    app[KEY_CONFIG] = config
    app[KEY_BATON_VERSION] = baton_version
    app[KEY_SPAWN_ENV] = dict(spawn_env or {})
    app.cleanup_ctx.append(_lifecycle)
    app.router.add_get("/api/health", handle_health)
    # /api/turns 路径不存在（评审决策 8）：任意 /api/turns* 显式 404（统一错误形态）
    app.router.add_route("*", "/api/turns{tail:.*}", _api_turns_not_found)
    api_sessions.register_routes(app)
    api_turns.register_routes(app)
    api_queue.register_routes(app)
    api_providers.register_routes(app)
    api_templates.register_routes(app)
    ws_client.register_routes(app)
    baton_ws.register_routes(app)
    binding.register_routes(app)
    return app


async def _api_turns_not_found(request: web.Request) -> web.Response:
    """/api/turns* 恒 404：turn 不单独读写，一切经 /api/sessions/{sid}/turns 层级。"""
    return web.json_response(
        {
            "error": {
                "code": "not_found",
                "message": "/api/turns 路径不存在（用 /api/sessions/{sid}/turns）",
            }
        },
        status=404,
    )


async def serve(config: Config) -> None:
    """启动 podium 服务端，阻塞到收到退出信号（SIGTERM / SIGINT）后优雅退出。

    信号处理用自装的 stop event（收到信号置位即走统一关停路径），
    不用 AppRunner 自带的 GracefulExit 抛异常方式——异常从事件循环层
    传播时不会经过本协程，无法保证「先打印关停信息、再收尸关库」的顺序。
    """
    config.ensure_dirs()
    log_path = configure_logging(config)
    baton_version = await probe_baton(config.baton_exec)
    app = create_app(config, baton_version=baton_version)
    runner = web.AppRunner(
        app,
        access_log_class=AccessLogger,
        access_log=logging.getLogger("podium.access"),
        handle_signals=False,  # 信号处理器由下面自装
    )
    await runner.setup()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    if sys.platform == "win32":  # add_signal_handler 在 Windows 不可用，退回 signal.signal
        import signal as signal_module

        for sig in (signal_module.SIGTERM, signal_module.SIGINT):
            signal_module.signal(sig, lambda *_: stop_event.set())
    else:
        import signal as signal_module

        for sig in (signal_module.SIGTERM, signal_module.SIGINT):
            loop.add_signal_handler(sig, stop_event.set)
    site = web.TCPSite(runner, config.host, config.port)
    await site.start()
    # spawn 的 server-url 用实际绑定端口（runner.addresses 在 site.start 后可用）
    turn_manager: TurnManager = app[KEY_TURN_MANAGER]
    turn_manager.server_base_url = f"http://127.0.0.1:{runner.addresses[0][1]}"
    # 启动排空（设计 §4.4-3）：重启后「有排队且无在途」的会话队首自动开始。
    # 放在 server_base_url 就绪之后——出队走正常发布流程，桥接载荷需要它。
    await turn_manager.drain_startup_queues()
    print_startup_info(config, log_path=log_path, baton_version=baton_version)
    try:
        await stop_event.wait()
    finally:
        print_shutdown_info()
        await runner.cleanup()

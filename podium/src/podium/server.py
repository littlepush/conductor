"""podium 服务端组装（设计文档 §5.2 server.py / §6.7 启动与关停）。

S0 阶段只有 /api/health 一个路由；后续阶段按模块补齐
（api/ 会话与历史、ws_client 实时订阅、internal/ baton 通道）。

启动顺序（§6.7）：建目录 → 日志 → app 启动钩子里初始化 schema →
探测 baton（失败仅警告不阻断）→ 起监听 → 控制台启动信息；
关停（SIGTERM / SIGINT）：停接新连接 → 关数据库 → 退出。
"""

from __future__ import annotations

import asyncio
import logging
import sys

from aiohttp import web

from podium import __version__
from podium.config import Config
from podium.db import Database
from podium.logging_setup import (
    AccessLogger,
    configure_logging,
    print_shutdown_info,
    print_startup_info,
)

PROTOCOL_VERSION = 1
BATON_PROBE_TIMEOUT_SECONDS = 5.0

# app 状态键用 web.AppKey（aiohttp 推荐，取值有类型提示且不与字符串键冲突）
KEY_CONFIG: web.AppKey[Config] = web.AppKey("podium.config", Config)
KEY_BATON_VERSION: web.AppKey[object] = web.AppKey("podium.baton_version", object)  # str | None
KEY_DB: web.AppKey[Database] = web.AppKey("podium.db", Database)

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
    """app 生命周期：建目录、开库建表、无凭证警告；退出时关库。"""
    config: Config = app[KEY_CONFIG]
    config.ensure_dirs()
    db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    app[KEY_DB] = db
    if not config.has_auth():
        _logger.warning("未配置任何凭证（Basic 与 API Token 均为空），鉴权关闭，所有请求放行")
    yield
    await db.close()


def create_app(config: Config, *, baton_version: str | None = None) -> web.Application:
    """组装 aiohttp Application（路由表 + 生命周期）。

    baton_version 由 serve() 启动时探测后传入；进程内测试也可注入固定值。
    """
    app = web.Application()
    app[KEY_CONFIG] = config
    app[KEY_BATON_VERSION] = baton_version
    app.cleanup_ctx.append(_lifecycle)
    app.router.add_get("/api/health", handle_health)
    return app


async def serve(config: Config) -> None:
    """启动 podium 服务端，阻塞到收到退出信号（SIGTERM / SIGINT）后优雅退出。

    信号处理用自装的 stop event（收到信号置位即走统一关停路径），
    不用 AppRunner 自带的 GracefulExit 抛异常方式——异常从事件循环层
    传播时不会经过本协程，无法保证「先打印关停信息、再关数据库」的顺序。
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
    print_startup_info(config, log_path=log_path, baton_version=baton_version)
    try:
        await stop_event.wait()
    finally:
        print_shutdown_info()
        await runner.cleanup()

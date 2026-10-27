"""podium 服务端组装（设计文档 §5.2 server.py / §6.7 启动与关停）。

S1 阶段路由：/api/health（对外，不鉴权）+ /ws/baton + binding HTTP
（内部端点，受 auth 中间件双层防护）；对外 /api/* 的会话接口随 S2 补齐。

W4 追加：Web 静态托管（--webroot，路由注册在全部 API / WS 之后，handler
显式排除 /api 与 /ws 前缀）与开发跨域（--cors-origin，只作用于 /api/*）。

W12 追加（musical 接入）：静态资源统一位于 /web/ 路径前缀下——GET / 与
GET /web 302 归一到 /web/，通配路由为 /web/{tail:.*}；webroot 查找在
$home/share/web 之后经 musical_webroot() 扫描 sys.path 探测 musical 的
conductor/musical 产物目录（方案 req-musical-web-framework §4.5）；静态
只挂 /web/ 前缀后根层级其余未命中路径不再被任何路由覆盖，路由表最后
追加统一 404 兜底通配（/{tail:.*}），维持「统一错误形态」语义。

W7 追加：GET /api/stats 用量统计（只读聚合，见 api.md §14）。

W11 追加：POST /api/uploads 附件上传（multipart → 暂存区，见 api.md §15）；
请求体上限提到 50 MiB + 1 MiB（上传端点的传输层前提，aiohttp 默认 1 MiB
会在传输层 413）；生命周期里挂暂存区定时清理（启动一次 + 每日）。

W9 追加：WS /ws/terminal 服务器终端通道（PTY 子进程，见 api.md §16）。
默认开启、不做终端专属安全限制（跟随全局鉴权）；未配置凭证启动时除
既有「鉴权关闭」警告外追加一行终端专属风险提示（告知义务，api.md
§16 有完整口径）。

启动顺序（§6.7）：建目录 → 日志 → app 启动钩子（开库建表 → 组装
store/bus/turn_manager → **启动恢复**）→ 探测 baton（失败仅警告不阻断）→
起监听 → 控制台启动信息；
关停（SIGTERM / SIGINT）：停接新连接 → 在途 baton SIGTERM 收尸（≤10s）→
关数据库 → 退出。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
from pathlib import Path

from aiohttp import web

from podium import __version__, terminal, ws_client
from podium.api import fs as api_fs
from podium.api import providers as api_providers
from podium.api import queue as api_queue
from podium.api import sessions as api_sessions
from podium.api import stats as api_stats
from podium.api import templates as api_templates
from podium.api import turns as api_turns
from podium.api import uploads as api_uploads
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
    KEY_WEBROOT,
)
from podium.auth import access_control, is_api_or_ws_path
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
from podium.uploads import CLEANUP_INTERVAL_SECONDS, MAX_UPLOAD_BYTES, UploadStore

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
        uploads_home=config.home / "uploads",
    )
    app[KEY_DB] = db
    app[KEY_STORE] = store
    app[KEY_BUS] = bus
    app[KEY_METADATA] = metadata_service
    app[KEY_TURN_MANAGER] = turn_manager
    app[KEY_QUEUE_MANAGER] = turn_manager.queue_manager
    if not config.has_auth():
        _logger.warning("未配置任何凭证（Basic 与 API Token 均为空），鉴权关闭，所有请求放行")
        _logger.warning(
            "终端通道风险提示：/ws/terminal 已对监听地址 %s:%s 开放任意命令执行；"
            "生产部署必须配置凭证，或经外部接入层（ingress）限制该端点的访问",
            config.host,
            config.port,
        )
    # 启动恢复（D14）：必须在起监听之前完成（runner.setup 先于 site.start），
    # 避免恢复期间有新 attach / 请求到达
    await turn_manager.recover_on_startup()
    # W11 暂存区清理：启动即跑一次，之后每日定时（关停时在下方取消并等待）
    upload_store = UploadStore(config.home / "uploads")
    cleanup_task = asyncio.create_task(_staging_cleanup_loop(upload_store))
    yield
    # 关停顺序（§6.7）：先收 baton（SIGTERM + ≤10s 收尸），再关数据库
    cleanup_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await cleanup_task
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
    app = web.Application(
        middlewares=[cors_dev, access_control],
        # 上传端点单文件上限 50 MiB：aiohttp 请求体默认上限 1 MiB，不改会在
        # 传输层直接 413；余出 1 MiB 给 multipart 边界与表单字段
        client_max_size=MAX_UPLOAD_BYTES + 1024 * 1024,
    )
    app[KEY_CONFIG] = config
    app[KEY_BATON_VERSION] = baton_version
    app[KEY_SPAWN_ENV] = dict(spawn_env or {})
    app.cleanup_ctx.append(_lifecycle)
    app.router.add_get("/api/health", handle_health)
    # /api/turns 路径不存在（评审决策 8）：任意 /api/turns* 显式 404（统一错误形态）
    app.router.add_route("*", "/api/turns{tail:.*}", _api_turns_not_found)
    api_sessions.register_routes(app)
    api_uploads.register_routes(app)
    api_fs.register_routes(app)
    api_turns.register_routes(app)
    api_queue.register_routes(app)
    api_providers.register_routes(app)
    api_templates.register_routes(app)
    api_stats.register_routes(app)
    ws_client.register_routes(app)
    terminal.register_routes(app)
    baton_ws.register_routes(app)
    binding.register_routes(app)
    # 未知 /api、/ws 路径的统一 404 备用路由（注册在全部 API / WS 之后、静态之前）
    app.router.add_route("*", "/api{tail:.*}", _api_or_ws_not_found)
    app.router.add_route("*", "/ws{tail:.*}", _api_or_ws_not_found)
    # 静态托管最后注册（顺序约束见 _register_static_routes 注释）
    _register_static_routes(app, config)
    # 路由表最后的兜底通配：未知 /api、/ws 已有显式备用路由（见上），静态
    # 通配只挂 /web/ 前缀后，根层级其余未命中路径（如 /no-such-page）由本
    # 兜底维持统一 404 错误形态（不回落到 aiohttp 默认纯文本 404）
    app.router.add_route("*", "/{tail:.*}", _fallback_not_found)
    return app


async def _staging_cleanup_loop(store: UploadStore) -> None:
    """暂存区定时清理（W11）：启动即跑一次，之后每 24 小时一次。

    关停时由生命周期上下文取消（cancel + await 收敛，见 _lifecycle）；
    单次清理的内部异常不退出循环（cleanup_staging 对单个条目已吞 OSError，
    这里再加一道异常保护，保证定时任务常驻）。
    """
    while True:
        try:
            removed = store.cleanup_staging()
            if removed:
                _logger.info("暂存区清理：删除 %s 个超过 24 小时的暂存条目", removed)
        except Exception:  # pragma: no cover —— 异常保护，正常路径不会走到
            _logger.exception("暂存区定时清理失败，下一轮继续")
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)


def _not_found(message: str) -> web.Response:
    """统一 404 错误形态（与 api/errors.py 的对外错误结构一致）。"""
    return web.json_response(
        {"error": {"code": "not_found", "message": message}},
        status=404,
    )


async def _api_or_ws_not_found(request: web.Request) -> web.Response:
    """未知 /api、/ws 路径的统一 404 备用路由。

    静态通配路由只挂 /web/ 前缀后，未知 /api、/ws 路径不再经过静态 handler
    的前缀排除，这里用显式备用路由维持统一 404 错误形态（api/errors.py 约定）。
    """
    return _not_found("该路径不存在")


async def _fallback_not_found(request: web.Request) -> web.Response:
    """路由表最后的统一 404 兜底通配：静态只挂 /web/ 前缀后，根层级其余
    未命中路径（如 /no-such-page）由本兜底返回统一 404 错误形态。"""
    return _not_found("该路径不存在")


@web.middleware
async def cors_dev(request: web.Request, handler) -> web.StreamResponse:
    """开发跨域中间件（W4）：配置 --cors-origin 后对 /api/* 应答跨域头。

    - 只在配置了 cors_origin 时生效；缺省关闭。生产部署应让界面与 API
      同源，不需要本中间件；
    - 预检请求（OPTIONS /api/*）在本中间件直接应答 204（在鉴权中间件
      之前——浏览器预检不带用户凭证，不能让它在鉴权处拿到 401）；
    - 简单请求与业务错误（含 401）一律附带 Access-Control-Allow-Origin；
    - 只作用于 /api/*：静态资源与界面同源不需要跨域头；WebSocket 不受
      浏览器同源策略限制（配合 ?token= 即可），不在处理范围。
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


def _register_static_routes(app: web.Application, config: Config) -> None:
    """挂载 Web 静态托管（/web 前缀）：必须在全部 API / WS 路由注册之后调用。

    顺序约束是双保险：

    - aiohttp 按注册顺序匹配资源，本通配路由（/web/{tail:.*}）若注册在
      API 之前会先匹配同路径的 API 请求——所以必须最后注册；
    - handler 内再显式排除 /api 与 /ws 前缀，即使注册顺序被误改，也只会
      返回 404 而不会把接口路径当静态文件服务。

    挂载时注册三条路由：GET / 与 GET /web 302 归一到 /web/（aiohttp 的
    通配模式要求字面斜杠，无尾斜杠的 /web 不命中通配路由，必须显式注册），
    GET /web/{tail:.*} 提供静态文件（/web/ 时 tail 为空，走目录 index.html）。

    webroot 目录不存在时不挂载，打一条日志说明（对未配置 webroot 且未
    安装 musical 的既有部署零影响）。
    """
    webroot = config.effective_webroot
    if not webroot.is_dir():
        _logger.info(
            "webroot 目录不存在（%s），不挂载 Web 静态资源；创建该目录或用 --webroot 指定后重启即提供 Web 界面",
            webroot,
        )
        return
    _logger.info("Web 静态资源挂载：%s", webroot)
    app[KEY_WEBROOT] = webroot.resolve()
    app.router.add_get("/", _redirect_to_web)
    app.router.add_get("/web", _redirect_to_web)
    app.router.add_get("/web/{tail:.*}", _static_file)


async def _redirect_to_web(request: web.Request) -> web.Response:
    """GET / 与 GET /web（无尾斜杠）归一跳转：302 Found，Location: /web/。"""
    raise web.HTTPFound("/web/")


async def _static_file(request: web.Request) -> web.StreamResponse:
    """/web/{tail} 静态资源请求处理：webroot 内取文件；/api、/ws 前缀显式排除（双保险之一）。

    /web/（tail 为空）返回 index.html；目录路径自动尝试目录内的 index.html；
    未命中（含路径穿越到 webroot 之外）返回统一 404 错误形态，不做单页
    应用的路径回退（前端用 hash 路由，服务端无需回退）。
    """
    if is_api_or_ws_path(request.path):
        return _not_found("该路径不存在")
    webroot: Path = request.app[KEY_WEBROOT]
    rel = request.match_info.get("tail", "")
    target = (webroot / rel).resolve()
    if not target.is_relative_to(webroot):
        return _not_found("该路径不存在")
    if target.is_dir():
        target = target / "index.html"
    if not target.is_file():
        return _not_found("该路径不存在")
    return web.FileResponse(target)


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

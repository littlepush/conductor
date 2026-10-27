"""podium 命令行入口（设计文档 §5.2 cli.py）。

用法示例：
    podium serve                        # 默认 0.0.0.0:4099
    podium serve --host 127.0.0.1 --port 8080 --home ~/.conductor/podium-dev
    PODIUM_PORT=8080 podium serve       # 环境变量与参数同义（参数优先）
    podium serve --auth-user alice --auth-password *** --api-token tok123
    podium serve --webroot ./web-dist                 # 托管 Web 界面静态资源
    podium serve --cors-origin http://localhost:5173  # 开发期允许独立前端跨域调 API
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from podium import __version__
from podium.config import DEFAULT_BATON_EXEC, DEFAULT_HOST, DEFAULT_PORT, load_config
from podium.server import serve


def build_parser() -> argparse.ArgumentParser:
    """构建命令行解析器（serve 子命令的参数与环境变量一一对应）。"""
    parser = argparse.ArgumentParser(
        prog="podium",
        description="podium —— conductor 的本地服务端（讲台）：SQLite 存储，HTTP + WebSocket，按 turn spawn baton",
    )
    parser.add_argument("--version", action="version", version=f"podium {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="命令")

    serve_parser = subparsers.add_parser("serve", help="启动 podium 服务端（HTTP + WebSocket）")
    serve_parser.add_argument(
        "--host",
        help=f"监听地址（默认 {DEFAULT_HOST}；环境变量 PODIUM_HOST）",
    )
    serve_parser.add_argument(
        "--port",
        type=int,
        help=f"监听端口（默认 {DEFAULT_PORT}；环境变量 PODIUM_PORT）",
    )
    serve_parser.add_argument(
        "--home",
        help="数据根目录（默认 $HOME/.conductor/podium；环境变量 PODIUM_HOME）",
    )
    serve_parser.add_argument(
        "--auth-user",
        help="Basic 鉴权账号（环境变量 PODIUM_AUTH_USER）",
    )
    serve_parser.add_argument(
        "--auth-password",
        help="Basic 鉴权密码（环境变量 PODIUM_AUTH_PASSWORD）",
    )
    serve_parser.add_argument(
        "--api-token",
        help="API Token（Bearer 鉴权；环境变量 PODIUM_API_TOKEN）",
    )
    serve_parser.add_argument(
        "--baton-exec",
        help=f"baton 可执行文件路径（默认从 PATH 查找 {DEFAULT_BATON_EXEC}；环境变量 PODIUM_BATON_EXEC）",
    )
    serve_parser.add_argument(
        "--webroot",
        help="Web 界面静态资源目录（默认自动推导 $PODIUM_HOME/share/web，缺目录再尝试打包内置；"
        "目录不存在则不挂载；环境变量 PODIUM_WEBROOT）",
    )
    serve_parser.add_argument(
        "--cors-origin",
        help="开发跨域允许的来源（如 http://localhost:5173；缺省关闭；只作用于 /api/*；"
        "环境变量 PODIUM_CORS_ORIGIN）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """命令行入口：解析参数 → 合并配置 → 启动 serve。返回进程退出码。"""
    args = build_parser().parse_args(argv)
    if args.command != "serve":  # pragma: no cover —— 子命令 required=True 已兜底
        build_parser().error(f"未知命令：{args.command}")
    try:
        config = load_config(
            cli_host=args.host,
            cli_port=args.port,
            cli_home=args.home,
            cli_auth_user=args.auth_user,
            cli_auth_password=args.auth_password,
            cli_api_token=args.api_token,
            cli_baton_exec=args.baton_exec,
            cli_webroot=args.webroot,
            cli_cors_origin=args.cors_origin,
        )
    except ValueError as exc:
        print(f"podium：配置错误：{exc}", file=sys.stderr)
        return 2
    try:
        asyncio.run(serve(config))
    except KeyboardInterrupt:
        pass
    except OSError as exc:  # 常见：端口被占用 / 地址不可绑定
        print(f"podium：启动失败：{exc}", file=sys.stderr)
        return 1
    return 0

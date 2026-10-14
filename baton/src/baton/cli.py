"""baton 命令行入口：定义 run / probe / providers / doctor 四个命令。

P0 阶段只搭命令骨架，各命令的具体实现按规划在后续阶段交付：
- run：正式入口，由 server 按 turn spawn 的内部子进程（P2 阶段实现）；
- probe：不连 server 的本地调试模式（P1 阶段实现）；
- providers：查看内置 catalog 与本机安装状态（P1 阶段实现）；
- doctor：环境自检（P5 阶段实现）。

用法示例：
    uv run baton --help
    uv run baton --version
"""

from __future__ import annotations

import argparse

from baton import __version__

# 四个命令的名字与一句话说明。P0 阶段只注册不实现。
COMMANDS: list[tuple[str, str]] = [
    ("run", "正式入口：由 server 按 turn spawn 的内部子进程"),
    ("probe", "调试入口：不连 server，本地直接跑一个 turn"),
    ("providers", "查看内置 catalog 与本机安装状态"),
    ("doctor", "自检：server 可达性 / 安装状态 / 日志目录可写性"),
]


def _cmd_not_implemented(args: argparse.Namespace) -> int:
    """P0 阶段的占位处理：明确告知调用方该命令尚未实现。"""
    print(f"baton {args.command} 尚未实现，将在后续阶段交付。")
    return 1


def build_parser() -> argparse.ArgumentParser:
    """构建命令行解析器，供命令行入口与测试复用。"""
    parser = argparse.ArgumentParser(
        prog="baton",
        description="agent wrapper：对接各种 agent，把输出归一化后上报给本地 server。",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"baton {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name, help_text in COMMANDS:
        sub = subparsers.add_parser(name, help=help_text)
        sub.set_defaults(func=_cmd_not_implemented)
    return parser


def main(argv: list[str] | None = None) -> int:
    """命令行入口，返回进程退出码。"""
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

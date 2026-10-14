"""程序入口，PyInstaller 打包时指向本模块。"""

from __future__ import annotations

import argparse

from conductor import __version__


def main() -> int:
    """命令行入口，目前只提供版本号，后续功能按规划逐步加入。"""
    parser = argparse.ArgumentParser(
        prog="conductor",
        description="串联多 Agent 编排 workflow，完成用户交付的任务。",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"conductor {__version__}",
    )
    parser.parse_args()

    print("conductor 尚在开发中，请等待后续版本。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

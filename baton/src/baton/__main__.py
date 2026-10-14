"""baton 程序入口，PyInstaller 打包时指向本模块。

用法示例：
    uv run baton --help
"""

from __future__ import annotations

from baton.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

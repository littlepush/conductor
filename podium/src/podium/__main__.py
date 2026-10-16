"""python -m podium 的程序入口（PyInstaller 打包也指向这里）。"""

import sys

from podium.cli import main

if __name__ == "__main__":
    sys.exit(main())

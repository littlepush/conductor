"""conductor 的 Web 界面静态资源包（musical）。

本目录同时承担两种角色：

1. musical/frontend（React + Vite 源码）的构建输出目录；
2. 一个 Python 包目录，随 musical 发行版安装到 conductor/musical/。

conductor 主包在运行时通过扫描 sys.path 找到含 index.html 的
conductor/musical 目录，将其内容作为 Web 界面托管，路径前缀为 /web/。
本文件只提供版本号，不包含任何运行时逻辑。
"""

__version__ = "0.1.0"

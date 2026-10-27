# -*- mode: python ; coding: utf-8 -*-
# podium 单一二进制打包配置（与 baton.spec 同款形态；入口 podium.cli:main）。
#
# 前端静态资源（可选）：构建二进制前设置环境变量 PODIUM_WEBROOT 指向 musical
# 的构建产物目录（musical/src/conductor/musical），该目录会以 conductor/musical
# 打进二进制（onefile 运行时解包到 sys._MEIPASS，_MEIPASS 本身在 sys.path
# 上），podium 启动时经 config.musical_webroot() 扫描 sys.path 自动发现并
# 提供 Web 界面。未设置时不打进任何东西，运行时按 --webroot /
# $PODIUM_HOME/share/web / musical 探测的既有规则挂载。

import os
from pathlib import Path

_webroot_datas = []
_env_webroot = os.environ.get("PODIUM_WEBROOT")
if _env_webroot and Path(_env_webroot).is_dir():
    _webroot_datas.append((str(Path(_env_webroot).resolve()), "conductor/musical"))


a = Analysis(
    ['podium/src/podium/__main__.py'],
    pathex=['podium/src'],
    binaries=[],
    datas=_webroot_datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='podium',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# -*- mode: python ; coding: utf-8 -*-
# podium onedir packaging config (same shape as baton.spec; entry podium.cli:main).
#
# onedir means `pyinstaller podium.spec` produces a directory dist/podium/
# containing the launcher (dist/podium/podium) plus a _internal/ folder with
# all dependencies. Unlike onefile, nothing is unpacked to a temp directory
# at startup, so `podium --version` and `podium -h` return instantly and no
# _MEI* temp directories are left behind.
#
# Frontend static assets (optional): set PODIUM_WEBROOT before building to
# the musical build output directory (musical/src/conductor/musical). The
# directory is bundled as conductor/musical. At runtime the _internal
# directory is on sys.path, so config.musical_webroot() discovers it
# automatically and serves the web UI. When unset, nothing is bundled and
# the existing --webroot / $PODIUM_HOME/share/web / musical probing rules
# apply at runtime.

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
    [],
    exclude_binaries=True,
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

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='podium',
)

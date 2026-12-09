# -*- mode: python ; coding: utf-8 -*-
# baton onedir packaging config (same shape as podium.spec).
#
# onedir means `pyinstaller baton.spec` produces a directory dist/baton/
# containing the launcher (dist/baton/baton) plus a _internal/ folder with
# all dependencies. Unlike onefile, nothing is unpacked to a temp directory
# at startup, so `baton --version` and `baton -h` return instantly and no
# _MEI* temp directories are left behind.

a = Analysis(
    ['baton/src/baton/__main__.py'],
    pathex=['baton/src'],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Nothing in baton imports these modules. PIL and pygments enter the
    # PyInstaller module graph through optional imports in httpx._main and
    # the pygments image formatter; tkinter through an optional stdlib chain.
    excludes=['PIL', 'pygments', 'tkinter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='baton',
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
    name='baton',
)

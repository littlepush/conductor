# -*- mode: python ; coding: utf-8 -*-
# podium onedir packaging config (same shape as baton.spec; entry podium.cli:main).
#
# onedir means `pyinstaller podium.spec` produces a directory dist/podium/
# containing the launcher (dist/podium/podium) plus a _internal/ folder with
# all dependencies. Unlike onefile, nothing is unpacked to a temp directory
# at startup, so `podium --version` and `podium -h` return instantly and no
# _MEI* temp directories are left behind.
#
# The Web UI (musical) is NOT bundled into this binary: musical is a separate,
# independently released and installed product (same on every platform). At
# runtime the web UI comes from an explicit --webroot / PODIUM_WEBROOT, from
# $PODIUM_HOME/share/web (installed by the release installer), or from the
# sys.path musical probe (dev workspace / wheel install). See
# podium/docs/api.md §12 and the menu-revision plan §3.7/§3.9.

a = Analysis(
    ['podium/src/podium/__main__.py'],
    pathex=['podium/src'],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Nothing in podium imports these modules. PIL and pygments enter the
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

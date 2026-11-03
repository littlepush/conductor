#!/bin/sh
# make-release.sh - assemble a self-contained release package
# (conductor-<version>-<platform>-<arch>).
#
# Usage (run from the repo root or anywhere):
#     installer/make-release.sh                       # DMG on macOS, tar.gz on Linux
#     installer/make-release.sh --platform windows    # cross-assemble a Windows zip
#     installer/make-release.sh --output-dir dist
#
# Inputs (a clear error is given when anything is missing):
# - macOS:    nothing prebuilt. The DMG is built from source end to end by
#             stand/scripts/build-app.sh (baton -> podium -> musical -> app
#             assembly -> DMG); the build machine needs uv, Node >= 20.19
#             (Vite 7 requirement, only for the musical frontend build) and
#             the Xcode command line tools.
# - Linux:    dist/podium/, dist/baton/  onedir app directories for the current
#             platform (run pyinstaller first, see below)
# - Windows:  dist/windows/podium/, dist/windows/baton/  (build the binaries on
#             a Windows machine and put them there; override the location with
#             the WINDOWS_DIST_DIR environment variable)
# - Linux/Windows additionally: musical/src/conductor/musical/  web build
#   output (musical frontend)
#
# How to build missing binaries (Linux / Windows, on the build machine, from
# the repo root):
#     uv run pyinstaller podium.spec
#     uv run pyinstaller baton.spec
#
# Outputs:
# - macOS:   dist/Conductor-<version>-macos-<arch>.dmg  (menu-bar app DMG, produced
#            by stand/scripts/build-app.sh; install.sh is not used on macOS)
# - Linux:   dist/conductor-<version>-linux-<arch>.tar.gz
# - Windows: dist/conductor-<version>-windows-<arch>.zip
#
# Package layout (the Windows package ships install.ps1 / uninstall.ps1 /
# podium-start.ps1 instead of install.sh / uninstall.sh; macOS ships the DMG
# instead of this directory, see stand/README.md):
#     conductor-<version>-<platform>-<arch>/
#     |-- podium/                # PyInstaller onedir directory (launcher at podium/podium;
#     |                          #   no musical embedded - three independent products)
#     |-- baton/                 # onedir directory (launcher at baton/baton)
#     |-- musical/               # musical build output (index.html + assets)
#     |   `-- .musical-version   # musical version (read by the installer for its marker)
#     |-- install.sh / uninstall.sh
#     `-- README.txt             # quick-start instructions
#
# Written in the POSIX sh subset (no bash extensions); works with the
# bash 3.2 shipped by macOS.
# Version numbers come from podium/pyproject.toml and musical/pyproject.toml;
# override with --version.

set -eu

# ---------------------------------------------------------------------------
# Paths and constants
# ---------------------------------------------------------------------------

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "${SCRIPT_DIR}/.." && pwd)

MUSICAL_WEB_SRC="${REPO_ROOT}/musical/src/conductor/musical"
PODIUM_PYPROJECT="${REPO_ROOT}/podium/pyproject.toml"
MUSICAL_PYPROJECT="${REPO_ROOT}/musical/pyproject.toml"

# Staging directories live in the repo's .opencode/tmp (project convention:
# temporary files only go there; .opencode/ is not tracked by git and may not
# exist in a fresh clone or CI, so create it first)
WORK_BASE="${REPO_ROOT}/.opencode/tmp"
mkdir -p "$WORK_BASE"
STAGE=$(mktemp -d "${WORK_BASE}/make-release.XXXXXX")
cleanup() {
    rm -rf "$STAGE"
}
trap cleanup EXIT INT TERM

# ---------------------------------------------------------------------------
# Command-line argument parsing
# ---------------------------------------------------------------------------

PLATFORM_ARG=""
ARCH_ARG=""
OUTPUT_DIR=""
VERSION_OVERRIDE=""

usage() {
    sed -n '2,40p' "$0"
    exit "${1:-0}"
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --platform)
            [ "$#" -ge 2 ] || { echo "error: --platform requires a value" >&2; exit 2; }
            PLATFORM_ARG=$2
            shift 2
            ;;
        --arch)
            [ "$#" -ge 2 ] || { echo "error: --arch requires a value" >&2; exit 2; }
            ARCH_ARG=$2
            shift 2
            ;;
        --output-dir)
            [ "$#" -ge 2 ] || { echo "error: --output-dir requires a value" >&2; exit 2; }
            OUTPUT_DIR=$2
            shift 2
            ;;
        --version)
            [ "$#" -ge 2 ] || { echo "error: --version requires a value" >&2; exit 2; }
            VERSION_OVERRIDE=$2
            shift 2
            ;;
        -h|--help)
            usage 0
            ;;
        *)
            echo "error: unknown argument $1 (see --help)" >&2
            exit 2
            ;;
    esac
done

die() {
    echo "error: $1" >&2
    exit 1
}

# ---------------------------------------------------------------------------
# Platform and architecture detection
# ---------------------------------------------------------------------------

# Map uname output to the short name used in package file names
CURRENT_PLATFORM=$(uname -s)
case "$CURRENT_PLATFORM" in
    Darwin) CURRENT_PLATFORM="macos" ;;
    Linux)  CURRENT_PLATFORM="linux" ;;
    *)      CURRENT_PLATFORM=$(printf '%s' "$CURRENT_PLATFORM" | tr '[:upper:]' '[:lower:]') ;;
esac

PLATFORM=${PLATFORM_ARG:-$CURRENT_PLATFORM}
case "$PLATFORM" in
    macos|linux|windows) ;;
    *)
        die "--platform must be macos / linux / windows, got: ${PLATFORM}"
        ;;
esac

# Normalize to arm64 / x86_64; keep the raw uname value for other architectures
CURRENT_ARCH=$(uname -m)
case "$CURRENT_ARCH" in
    aarch64|arm64)  CURRENT_ARCH="arm64" ;;
    x86_64|amd64)   CURRENT_ARCH="x86_64" ;;
esac
ARCH=${ARCH_ARG:-$CURRENT_ARCH}

# A Windows package cannot contain Windows binaries built on this machine
# (macOS / Linux): only "cross-assembly" is possible - the scripts and web
# assets are packaged here, while the binaries must come from a Windows
# build machine that ran pyinstaller and put the onedir directories into
# dist/windows/ (override with WINDOWS_DIST_DIR).
WINDOWS_DIST_DIR=${WINDOWS_DIST_DIR:-${REPO_ROOT}/dist/windows}

# ---------------------------------------------------------------------------
# Pre-checks: version numbers, binaries, web assets
# ---------------------------------------------------------------------------

# Read the version = "x.y.z" line from a pyproject.toml
read_toml_version() {
    sed -n 's/^version *= *"\([^"]*\)".*/\1/p' "$1" | head -n 1
}

[ -f "$PODIUM_PYPROJECT" ] || die "${PODIUM_PYPROJECT} not found (run from the repo root)"
[ -f "$MUSICAL_PYPROJECT" ] || die "${MUSICAL_PYPROJECT} not found (run from the repo root)"

PODIUM_VERSION=$(read_toml_version "$PODIUM_PYPROJECT")
MUSICAL_VERSION=$(read_toml_version "$MUSICAL_PYPROJECT")
BATON_VERSION=$(read_toml_version "${REPO_ROOT}/baton/pyproject.toml")
[ -n "$PODIUM_VERSION" ] || die "no version found in ${PODIUM_PYPROJECT}"
[ -n "$MUSICAL_VERSION" ] || die "no version found in ${MUSICAL_PYPROJECT}"
[ -n "$BATON_VERSION" ] || die "no version found in ${REPO_ROOT}/baton/pyproject.toml"

# The release package version follows podium (the whole package ships with the server)
VERSION=${VERSION_OVERRIDE:-$PODIUM_VERSION}

OUTPUT_DIR=${OUTPUT_DIR:-${REPO_ROOT}/dist}
mkdir -p "$OUTPUT_DIR"
# Normalize to an absolute path: the zip step cds into the staging directory
# first, where relative paths would break
OUTPUT_DIR=$(CDPATH= cd -- "$OUTPUT_DIR" && pwd)

# ---------------------------------------------------------------------------
# macOS: the release artifact is the DMG (Conductor.app), built from source
# end to end by stand's build-app.sh (baton -> podium -> musical -> Swift build,
# app assembly, Developer ID signing + notarization (ad-hoc fallback without
# credentials), hdiutil). No prebuilt inputs are required;
# the tar.gz staging below is skipped entirely.
# ---------------------------------------------------------------------------

if [ "$PLATFORM" = "macos" ]; then
    if [ "$CURRENT_PLATFORM" != "macos" ]; then
        die "the macOS DMG must be built on a macOS build machine (needs the Swift toolchain, codesign and hdiutil)"
    fi
    # A DMG always matches the build machine architecture; refuse a misleading name
    BUILD_ARCH=$(uname -m)
    case "$BUILD_ARCH" in
        aarch64|arm64)  BUILD_ARCH="arm64" ;;
        x86_64|amd64)   BUILD_ARCH="x86_64" ;;
    esac
    [ "$BUILD_ARCH" = "$ARCH" ] \
        || die "--arch ${ARCH} does not match this build machine (${BUILD_ARCH}); a macOS DMG always carries the build machine architecture"
    DMG="Conductor-${VERSION}-macos-${ARCH}.dmg"
    ARCHIVE="${OUTPUT_DIR}/${DMG}"
    rm -f "$ARCHIVE"
    echo "==> Building Conductor.app + DMG (stand/scripts/build-app.sh, full chain)"
    "${REPO_ROOT}/stand/scripts/build-app.sh" \
        --version "$VERSION" --output "$ARCHIVE"
    echo ""
    echo "Release package created: ${ARCHIVE}"
    echo "  Version: podium ${PODIUM_VERSION} / baton ${BATON_VERSION} / musical ${MUSICAL_VERSION}"
    echo "  Platform: ${PLATFORM}-${ARCH}"
    echo "  Contents: Conductor.app (menu-bar app with embedded podium / baton / musical in Resources)"
    exit 0
fi

# ---------------------------------------------------------------------------
# Linux / Windows: the binaries and the web assets must exist beforehand
# (the script never builds the PyInstaller binaries for you)
# ---------------------------------------------------------------------------

# Binary sources depend on the platform; both are PyInstaller onedir
# directories whose inner launcher name differs on Windows (.exe)
if [ "$PLATFORM" = "windows" ]; then
    PODIUM_APP="${WINDOWS_DIST_DIR}/podium"
    BATON_APP="${WINDOWS_DIST_DIR}/baton"
    PODIUM_EXE_NAME="podium.exe"
    BATON_EXE_NAME="baton.exe"
else
    PODIUM_APP="${REPO_ROOT}/dist/podium"
    BATON_APP="${REPO_ROOT}/dist/baton"
    PODIUM_EXE_NAME="podium"
    BATON_EXE_NAME="baton"
fi

[ -d "$PODIUM_APP" ] || die "${PODIUM_APP} not found (onedir app directory).
Build the binaries on the build machine first:
    uv run pyinstaller podium.spec
    uv run pyinstaller baton.spec"
[ -x "${PODIUM_APP}/${PODIUM_EXE_NAME}" ] || die "${PODIUM_APP}/${PODIUM_EXE_NAME} not found or not executable; onedir directory is incomplete"
[ -d "$BATON_APP" ] || die "${BATON_APP} not found (onedir app directory).
Build the binaries on the build machine first:
    uv run pyinstaller baton.spec"
[ -x "${BATON_APP}/${BATON_EXE_NAME}" ] || die "${BATON_APP}/${BATON_EXE_NAME} not found or not executable; onedir directory is incomplete"

# Web assets: the musical frontend build output, copied alongside the package
[ -f "${MUSICAL_WEB_SRC}/index.html" ] || die "${MUSICAL_WEB_SRC}/index.html not found.
Web assets are missing; build the musical frontend first (see musical/README.md)."

# ---------------------------------------------------------------------------
# Assemble the package contents
# ---------------------------------------------------------------------------

PKG="conductor-${VERSION}-${PLATFORM}-${ARCH}"
PKG_DIR="${STAGE}/${PKG}"
mkdir -p "${PKG_DIR}/musical"

# 1) App directories (PyInstaller onedir output, copied with the executable bit)
cp -R "$PODIUM_APP" "${PKG_DIR}/podium"
cp -R "$BATON_APP" "${PKG_DIR}/baton"
chmod +x "${PKG_DIR}/podium/${PODIUM_EXE_NAME}" "${PKG_DIR}/baton/${BATON_EXE_NAME}"

# 2) musical: the musical build output copied as-is (a standalone product in
#    the package, installed by the installer to $home/share/web);
#    .musical-version is generated here for the installer marker
cp -R "${MUSICAL_WEB_SRC}/." "${PKG_DIR}/musical/"
printf '%s\n' "$MUSICAL_VERSION" > "${PKG_DIR}/musical/.musical-version"

# 3) Install scripts: shell scripts for Linux, PowerShell for Windows
#    (the macOS branch exited above with the DMG)
if [ "$PLATFORM" = "windows" ]; then
    cp "${REPO_ROOT}/installer/install.ps1" "${REPO_ROOT}/installer/uninstall.ps1" \
        "${REPO_ROOT}/installer/podium-start.ps1" "${PKG_DIR}/"
else
    cp "${REPO_ROOT}/installer/install.sh" "${REPO_ROOT}/installer/uninstall.sh" "${PKG_DIR}/"
    chmod +x "${PKG_DIR}/install.sh" "${PKG_DIR}/uninstall.sh"
fi

# 4) README.txt: three-step quick start
if [ "$PLATFORM" = "windows" ]; then
    INSTALL_HINT='2. Right-click install.ps1 and choose "Run with PowerShell"'
    OPEN_HINT='  (if blocked by the execution policy, run first: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned)'
else
    INSTALL_HINT="2. Run the installer: ./install.sh"
    OPEN_HINT=""
fi
cat > "${PKG_DIR}/README.txt" <<EOF
conductor ${VERSION} (podium ${PODIUM_VERSION} / musical ${MUSICAL_VERSION})
Platform: ${PLATFORM}-${ARCH}

Quick start:
  1. Extract this package
  ${INSTALL_HINT}${OPEN_HINT}
  3. Open in a browser: http://127.0.0.1:4099/web/

Notes:
  - No admin rights needed: app directories go to ~/.local/lib/conductor,
    ~/.local/bin holds symlinks into them, data goes to ~/.conductor/podium;
  - The installer registers a per-user service with autostart
    (Linux systemd user unit / Windows logon scheduled task);
  - On macOS use the DMG package instead (Conductor.app, drag into
    Applications; see stand/README.md);
  - Run the uninstall script from this package to remove (data is kept by
    default; use its flag to purge everything);
  - Upgrade: re-run the installer from a newer release package;
  - Installer options (data directory, port, credentials, ...) are in its --help.
EOF

# ---------------------------------------------------------------------------
# Create the archive
# ---------------------------------------------------------------------------

if [ "$PLATFORM" = "windows" ]; then
    ARCHIVE="${OUTPUT_DIR}/${PKG}.zip"
    rm -f "$ARCHIVE"
    if command -v zip >/dev/null 2>&1; then
        (cd "$STAGE" && zip -qr "$ARCHIVE" "$PKG")
    elif command -v python3 >/dev/null 2>&1; then
        # Some Linux build machines lack zip; fall back to the Python stdlib
        AR="$ARCHIVE" PG="$PKG" ST="$STAGE" python3 - <<'PY'
import os, zipfile
with zipfile.ZipFile(os.environ["AR"], "w", zipfile.ZIP_DEFLATED) as z:
    for root, _, files in os.walk(os.path.join(os.environ["ST"], os.environ["PG"])):
        for f in files:
            full = os.path.join(root, f)
            z.write(full, os.path.relpath(full, os.environ["ST"]))
PY
    else
        die "neither zip nor python3 found; cannot produce a zip package"
    fi
else
    ARCHIVE="${OUTPUT_DIR}/${PKG}.tar.gz"
    rm -f "$ARCHIVE"
    tar -C "$STAGE" -czf "$ARCHIVE" "$PKG"
fi

echo ""
echo "Release package created: ${ARCHIVE}"
echo "  Version: podium ${PODIUM_VERSION} / musical ${MUSICAL_VERSION}"
echo "  Platform: ${PLATFORM}-${ARCH}"
echo "  Contents: podium/ and baton/ (onedir apps), musical/ (with .musical-version), install scripts, README.txt"

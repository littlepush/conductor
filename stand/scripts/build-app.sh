#!/bin/bash
# Build Conductor.app and its DMG from source with one command.
#
# Process (the full process runs by default; each --*-dir option reuses an
# existing artifact and skips its build stage):
#   ① baton    uv run pyinstaller baton.spec          → dist/baton
#   ② podium   uv run pyinstaller podium.spec         → dist/podium
#              (explicitly unset PODIUM_WEBROOT: musical is copied separately
#               into Resources, and the podium onedir must not embed a copy)
#   ③ musical  musical/frontend: npm ci + npm run build → musical/src/conductor/musical
#   ④ assemble  Swift release build + Resources (podium / baton / musical)
#               + .musical-version marker + icon + Info.plist
#   ⑤ sign → notarize and staple .app → create DMG with hdiutil → sign DMG
#          → notarize and staple DMG
#              (without a certificate or credentials, use ad-hoc signing;
#               --app-only signs without notarizing, and a developer-id build
#               made this way is only for local debugging and distribution is
#               not allowed; see sign-notarize.sh --help for modes and variables)
#
# Usage:
#   stand/scripts/build-app.sh                          # full build: baton → podium → musical → app → DMG
#   stand/scripts/build-app.sh --podium-dir <dir> --baton-dir <dir> --musical-dir <dir>
#                                                       # reuse existing artifacts and skip their builds
#                                                       # (reuse all three after Swift-only changes)
#   stand/scripts/build-app.sh --app-only               # assemble only the .app; do not create a DMG
#   stand/scripts/build-app.sh --output <dmg-path>      # set the DMG output path
#   stand/scripts/build-app.sh --version <version>      # override the root package __version__ value
#
#   CONDUCTOR_SIGN_MODE controls signing (auto / developer-id / ad-hoc).
#   The default is auto: use the full process when the certificate and
#   notarization credentials are available, or use ad-hoc signing otherwise.
#   See sign-notarize.sh --help for details.
#
# Requirements (the script reports an error when one is missing):
#   - macOS 13+ and Xcode 15+ command-line tools (swift / codesign / hdiutil)
#   - uv for the baton and podium PyInstaller builds
#   - Node 20.19+ or 22.12+ as required by Vite 7, unless --musical-dir reuses
#     an existing musical build
#
# Outputs:
#   stand/dist/Conductor.app                            # self-contained application
#   stand/dist/Conductor-<version>-macos-<arch>.dmg     # omitted with --app-only
#
# The version has one source: __version__ in src/conductor/__init__.py. All four
# packages share it, and make-release.sh uses the same value. CI releases can
# override it with make-release.sh --version.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAND_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${STAND_ROOT}/.." && pwd)"
APP_NAME="Conductor"
BUNDLE_ID="${CONDUCTOR_BUNDLE_ID:-org.example.conductor.stand}"
MIN_MACOS="13.0"

# ---------------------------------------------------------------------------
# Command-line arguments
# ---------------------------------------------------------------------------

PODIUM_DIR=""
BATON_DIR=""
MUSICAL_DIR=""
DMG_OUTPUT=""
APP_ONLY="no"

usage() {
    echo "Usage: build-app.sh [--podium-dir <dir>] [--baton-dir <dir>] [--musical-dir <dir>] [--app-only] [--output <dmg-path>] [--version <version>]"
    echo "CONDUCTOR_SIGN_MODE controls signing (auto / developer-id / ad-hoc; default: auto). See sign-notarize.sh --help."
}

require_option_value() {
    local option="$1"
    local value="${2:-}"
    if [[ -z "$value" || "$value" == --* ]]; then
        echo "Error: ${option} requires a value." >&2
        usage >&2
        exit 1
    fi
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --podium-dir)
            require_option_value "$@"
            PODIUM_DIR="$2"; shift 2 ;;
        --baton-dir)
            require_option_value "$@"
            BATON_DIR="$2"; shift 2 ;;
        --musical-dir)
            require_option_value "$@"
            MUSICAL_DIR="$2"; shift 2 ;;
        --app-only)
            APP_ONLY="yes"; shift ;;
        --output)
            require_option_value "$@"
            DMG_OUTPUT="$2"; shift 2 ;;
        --version)
            require_option_value "$@"
            VERSION="$2"; shift 2 ;;
        -h|--help)
            usage; exit 0 ;;
        *)
            echo "Error: unknown argument: $1" >&2
            usage >&2
            exit 1 ;;
    esac
done

# ---------------------------------------------------------------------------
# Version: conductor, baton, podium, and musical all use the root package
# __version__ value described in VERSION.md. make-release.sh uses the same
# source, and each build stage prints this value.
# ---------------------------------------------------------------------------

read_root_version() {
    sed -n 's/^__version__ *= *"\([^"]*\)".*/\1/p' "$1" | head -n 1
}

ROOT_INIT="${REPO_ROOT}/src/conductor/__init__.py"
VERSION="${VERSION:-$(read_root_version "${ROOT_INIT}")}"
[ -n "${VERSION}" ] || { echo "Error: could not read __version__ from ${ROOT_INIT}." >&2; exit 1; }
if [[ ! "${VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "Error: version must use X.Y.Z format, for example 0.3.0; received ${VERSION}." >&2
    exit 1
fi

# ---------------------------------------------------------------------------
# Build tool checks (Node is not required when reusing a musical build)
# ---------------------------------------------------------------------------

# Vite 7 requires Node 20.19+ or 22.12+, matching the engines field in
# musical/frontend/package.json. Compare the major and minor parts of versions
# such as v20.19.0 and v24.21.0.
node_meets_vite7() {
    local version_text major minor rest
    version_text="$(node --version 2>/dev/null)" || return 1
    version_text="${version_text#v}"
    version_text="${version_text%%-*}"
    major="${version_text%%.*}"
    rest="${version_text#*.}"
    minor="${rest%%.*}"
    [ "$major" -gt 22 ] && return 0
    { [ "$major" -eq 22 ] && [ "$minor" -ge 12 ]; } && return 0
    { [ "$major" -eq 20 ] && [ "$minor" -ge 19 ]; } && return 0
    return 1
}

# Swift compilation, codesign, and hdiutil require Xcode command-line tools.
command -v swift >/dev/null 2>&1 \
    || { echo "Error: swift was not found. Install the Xcode command-line tools with xcode-select --install." >&2; exit 1; }

# uv is required when either Python component needs a PyInstaller build.
if [[ -z "${PODIUM_DIR}" || -z "${BATON_DIR}" ]]; then
    command -v uv >/dev/null 2>&1 \
        || { echo "Error: building baton or podium requires uv (https://docs.astral.sh/uv/), but it was not found in PATH." >&2; exit 1; }
fi

# Node is required only when musical must be built.
if [[ -z "${MUSICAL_DIR}" ]]; then
    if ! command -v node >/dev/null 2>&1; then
        echo "Error: building the musical frontend requires Node.js 20.19+ or 22.12+, but node was not found in PATH." >&2
        echo "Install Node and run this script again, or use --musical-dir <dir> to reuse an existing build." >&2
        exit 1
    fi
    node_meets_vite7 \
        || { echo "Error: Node $(node --version) does not meet the musical frontend requirement (20.19+ or 22.12+; see engines in musical/frontend/package.json)." >&2; exit 1; }
fi

# ---------------------------------------------------------------------------
# Stage 1: baton (PyInstaller onedir)
# ---------------------------------------------------------------------------

if [[ -n "${BATON_DIR}" ]]; then
    echo "==> [1/5] baton ${VERSION}: reusing ${BATON_DIR} (build skipped)"
    [[ -x "${BATON_DIR}/baton" ]] || { echo "Error: ${BATON_DIR}/baton does not exist or is not executable." >&2; exit 1; }
else
    echo "==> [1/5] Building baton ${VERSION} (uv run pyinstaller baton.spec)"
    # Remove the old onedir output because PyInstaller will not overwrite a
    # nonempty output directory, and stale files must not remain.
    rm -rf "${REPO_ROOT}/dist/baton"
    (cd "${REPO_ROOT}" && uv run pyinstaller baton.spec)
    BATON_DIR="${REPO_ROOT}/dist/baton"
fi

# ---------------------------------------------------------------------------
# Stage 2: podium (PyInstaller onedir without an embedded musical build)
# ---------------------------------------------------------------------------

if [[ -n "${PODIUM_DIR}" ]]; then
    echo "==> [2/5] podium ${VERSION}: reusing ${PODIUM_DIR} (build skipped)"
    [[ -x "${PODIUM_DIR}/podium" ]] || { echo "Error: ${PODIUM_DIR}/podium does not exist or is not executable." >&2; exit 1; }
else
    echo "==> [2/5] Building podium ${VERSION} (uv run pyinstaller podium.spec with PODIUM_WEBROOT unset)"
    # Remove the old onedir output because PyInstaller will not overwrite a
    # nonempty output directory, and stale files must not remain.
    rm -rf "${REPO_ROOT}/dist/podium"
    # Explicitly unset PODIUM_WEBROOT because musical is copied separately into
    # the application Resources. The podium onedir must not embed another copy.
    (cd "${REPO_ROOT}" && env -u PODIUM_WEBROOT uv run pyinstaller podium.spec)
    PODIUM_DIR="${REPO_ROOT}/dist/podium"
fi

# ---------------------------------------------------------------------------
# Stage 3: musical (npm ci + npm run build, written to musical/src/conductor/musical)
# ---------------------------------------------------------------------------

MUSICAL_SRC="${REPO_ROOT}/musical/src/conductor/musical"
if [[ -n "${MUSICAL_DIR}" ]]; then
    echo "==> [3/5] musical ${VERSION}: reusing ${MUSICAL_DIR} (build skipped)"
    [[ -f "${MUSICAL_DIR}/index.html" ]] || { echo "Error: ${MUSICAL_DIR}/index.html does not exist; ${MUSICAL_DIR} is not a valid musical build." >&2; exit 1; }
else
    echo "==> [3/5] Building musical ${VERSION} (npm ci + npm run build)"
    (cd "${REPO_ROOT}/musical/frontend" && npm ci && npm run build)
    MUSICAL_DIR="${MUSICAL_SRC}"
fi
[[ -f "${MUSICAL_DIR}/index.html" ]] || { echo "Error: the musical build at ${MUSICAL_DIR} does not contain index.html." >&2; exit 1; }

# ---------------------------------------------------------------------------
# Stage 4: assemble Conductor.app
# ---------------------------------------------------------------------------

# Use the build machine architecture, matching installer/make-release.sh.
ARCH="$(uname -m)"
case "${ARCH}" in
    aarch64|arm64)  ARCH="arm64" ;;
    x86_64|amd64)   ARCH="x86_64" ;;
esac

DIST_DIR="${STAND_ROOT}/dist"
APP_DIR="${DIST_DIR}/${APP_NAME}.app"
DMG_NAME="${APP_NAME}-${VERSION}-macos-${ARCH}.dmg"
DMG_PATH="${DMG_OUTPUT:-${DIST_DIR}/${DMG_NAME}}"

echo "==> [4/5] Assembling ${APP_DIR} (Swift release + Resources)"
swift build --package-path "${STAND_ROOT}" -c release

BINARY="${STAND_ROOT}/.build/release/Stand"
if [[ ! -x "${BINARY}" ]]; then
    echo "Error: compiled binary not found: ${BINARY}" >&2
    exit 1
fi

rm -rf "${APP_DIR}"
mkdir -p "${APP_DIR}/Contents/MacOS" "${APP_DIR}/Contents/Resources"

cp "${BINARY}" "${APP_DIR}/Contents/MacOS/${APP_NAME}"
# Release builds contain absolute object-file paths in their debug data. Remove
# that data before signing so the distributed executable does not disclose the
# build user's home directory or repository location.
xcrun strip -S "${APP_DIR}/Contents/MacOS/${APP_NAME}"

# SwiftPM resource bundle: Bundle.module loads the MenuBarMark.pdf vector image.
# MenuBarMark.loadMark() raises fatalError when the asset is absent, so this
# bundle is required.
RESOURCE_BUNDLE="${STAND_ROOT}/.build/release/Stand_Stand.bundle"
if [[ ! -d "${RESOURCE_BUNDLE}" ]]; then
    echo "Error: SwiftPM resource bundle not found: ${RESOURCE_BUNDLE}" >&2
    exit 1
fi
cp -R "${RESOURCE_BUNDLE}" "${APP_DIR}/Contents/Resources/Stand_Stand.bundle"

# Copy podium, baton, and musical so the application is self-contained.
cp -R "${PODIUM_DIR}" "${APP_DIR}/Contents/Resources/podium"
cp -R "${BATON_DIR}" "${APP_DIR}/Contents/Resources/baton"
cp -R "${MUSICAL_DIR}" "${APP_DIR}/Contents/Resources/musical"
# Record the shared version used by Info.plist and binary --version output.
printf '%s\n' "${VERSION}" > "${APP_DIR}/Contents/Resources/musical/.musical-version"

# musical is already copied into Resources. Reject the duplicate embedded by
# the old packaging layout because it makes webroot selection ambiguous.
if [[ -e "${APP_DIR}/Contents/Resources/podium/_internal/conductor/musical" ]]; then
    echo "Error: the podium onedir embeds conductor/musical at ${APP_DIR}/Contents/Resources/podium/_internal/conductor/musical." >&2
    echo "A separate musical build must not be duplicated. Rebuild podium without --podium-dir so this script unsets PODIUM_WEBROOT," >&2
    echo "or provide an artifact directory that does not embed musical." >&2
    exit 1
fi

# Application icon generated from conductor-mark.svg by make-icons.sh.
ICON_SRC="${STAND_ROOT}/Resources/logo/AppIcon.icns"
if [[ ! -f "${ICON_SRC}" ]]; then
    echo "Error: ${ICON_SRC} was not found." >&2
    echo "Run stand/scripts/make-icons.sh to generate the application icon first." >&2
    exit 1
fi
cp "${ICON_SRC}" "${APP_DIR}/Contents/Resources/AppIcon.icns"

cat > "${APP_DIR}/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleExecutable</key>
    <string>${APP_NAME}</string>
    <key>CFBundleIdentifier</key>
    <string>${BUNDLE_ID}</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>${APP_NAME}</string>
    <key>CFBundleDisplayName</key>
    <string>Conductor</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>${VERSION}</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <!-- AppIcon.icns is generated from conductor-mark.svg by make-icons.sh. -->
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>LSMinimumSystemVersion</key>
    <string>${MIN_MACOS}</string>
    <!-- Menu bar application: do not show an icon in the Dock. -->
    <key>LSUIElement</key>
    <true/>
</dict>
</plist>
EOF

# Check every assembled file, including native binaries, before signing. HOME
# covers the common checkout location; REPO_ROOT also covers checkouts outside
# the build user's home directory. The checker reports only relative file paths
# and never prints the private prefix.
"${SCRIPT_DIR}/check-release-paths.sh" \
    "${APP_DIR}" "${STAND_ROOT}/release-path-allowlist.txt" \
    "${HOME:?HOME must be set}" "${REPO_ROOT}"

# mode resolves the effective signing mode. In auto mode it reports a reason
# to stderr and returns ad-hoc when credentials are missing. developer-id fails
# when credentials are missing and uses sign-notarize.sh to sign every Mach-O,
# the outer application bundle, and then verify the result.
SIGN_MODE="$("${SCRIPT_DIR}/sign-notarize.sh" mode)"
if [[ "${SIGN_MODE}" == "developer-id" ]]; then
    "${SCRIPT_DIR}/sign-notarize.sh" sign-app "${APP_DIR}"
else
    echo "==> Ad-hoc signing (see the mode output above for the reason; distribution requires a Developer ID certificate and notarization credentials)"
    codesign --force --sign - "${APP_DIR}"
fi

echo "Completed: ${APP_DIR}"

if [[ "${APP_ONLY}" = "yes" ]]; then
    # --app-only signs without waiting for Apple notarization.
    if [[ "${SIGN_MODE}" = "developer-id" ]]; then
        echo "--app-only skipped notarization. In developer-id mode the app is signed but not stapled, so Gatekeeper will block it. Use it only for local debugging; do not distribute it."
    else
        echo "--app-only skipped notarization (the current ad-hoc signature is not suitable for distribution)."
    fi
    exit 0
fi

# ---------------------------------------------------------------------------
# Stage 5: in developer-id mode, notarize and staple the application, create
# the DMG, sign the DMG, and notarize and staple the DMG. In ad-hoc mode, only
# create the DMG. Staple the application first so the DMG contains that result.
# ---------------------------------------------------------------------------
if [[ "${SIGN_MODE}" = "developer-id" ]]; then
    echo "==> Notarizing and stapling .app before creating the DMG"
    "${SCRIPT_DIR}/sign-notarize.sh" notarize-staple "${APP_DIR}"
fi

# Stage the application and an Applications symlink, then use hdiutil to create
# a UDZO image. Keep temporary files under $HOME/.agents/tmp as required by the
# project, and create the directory because this script can run independently.
: "${HOME:?HOME must be set}"
TMP_BASE="${HOME}/.agents/tmp"
mkdir -p "${TMP_BASE}"
DMG_STAGE="$(mktemp -d "${TMP_BASE}/build-app-dmg.XXXXXX")"
cleanup() {
    rm -rf "${DMG_STAGE}"
}
trap cleanup EXIT

echo "==> [5/5] Creating DMG: ${DMG_NAME}"
# Code signatures and stapled tickets are regular bundle files. Do not copy
# extended attributes because the temporary directory may be on a network share.
cp -RX "${APP_DIR}" "${DMG_STAGE}/"
ln -s /Applications "${DMG_STAGE}/Applications"

mkdir -p "$(dirname "${DMG_PATH}")"
rm -f "${DMG_PATH}"
hdiutil create -volname "${APP_NAME}" -srcfolder "${DMG_STAGE}" \
    -ov -format UDZO -fs APFS -o "${DMG_PATH}"

if [[ "${SIGN_MODE}" = "developer-id" ]]; then
    "${SCRIPT_DIR}/sign-notarize.sh" sign-dmg "${DMG_PATH}"
    "${SCRIPT_DIR}/sign-notarize.sh" notarize-dmg "${DMG_PATH}"
    # Report the signing identity and credential profile. Use an explicitly set
    # identity directly; otherwise read the unique identity that doctor checked.
    # This is informational, so a lookup failure does not fail the build.
    SIGN_IDENTITY_DESC="${CONDUCTOR_SIGN_IDENTITY:-$(security find-identity -v -p codesigning | grep 'Developer ID Application' | sed -E 's/^ *[0-9]+\) [0-9A-Fa-f]+ "(.*)"$/\1/' | head -n 1 || true)}"
    echo "Completed: ${DMG_PATH}"
    echo "  Signing identity: ${SIGN_IDENTITY_DESC}"
    echo "  Notarization profile: ${CONDUCTOR_NOTARY_PROFILE:-conductor-notary}"
else
    echo "Completed: ${DMG_PATH} (ad-hoc signed and not notarized; do not distribute)"
fi

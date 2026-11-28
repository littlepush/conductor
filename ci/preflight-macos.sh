#!/usr/bin/env bash
# preflight-macos: toolchain preflight before macOS packaging.
# Check every tool the packaging chain needs, one by one, naming exactly what is missing for the runner maintainer.
# The toolchain lives on the runner; anything missing is an external dependency this script does not install.
# Missing signing and notarization credentials (Developer ID identity, notarytool keychain profile) fail the preflight:
# A clear error before the ten-minute build starts makes diagnosis faster.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

FAILED=0

check_cmd() {
    local name="$1"
    if command -v "$name" >/dev/null 2>&1; then
        echo "[ok] ${name}: $(command -v "$name")"
    else
        echo "[missing] ${name}: command not found; install it on the runner machine." >&2
        FAILED=1
    fi
}

# Node must be >= 20.19 (Vite 7 minimum).
check_node_version() {
    if ! command -v node >/dev/null 2>&1; then
        return
    fi
    local major minor
    major=$(node -p 'process.versions.node.split(".")[0]')
    minor=$(node -p 'process.versions.node.split(".")[1]')
    if [ "$major" -gt 20 ] || { [ "$major" -eq 20 ] && [ "$minor" -ge 19 ]; }; then
        echo "[ok] node version satisfies the requirement: $(node --version) (needs >= 20.19)"
    else
        echo "[missing] node is too old: $(node --version); upgrade to >= 20.19." >&2
        FAILED=1
    fi
}

# notarytool is an xcrun subcommand (not on PATH), probed separately in the check_cmd style.
check_notarytool() {
    if xcrun notarytool --version >/dev/null 2>&1; then
        echo "[ok] xcrun notarytool: $(xcrun notarytool --version 2>/dev/null | head -n 1)"
    else
        echo "[missing] xcrun notarytool: unavailable; install or update the Xcode command line tools on the runner." >&2
        FAILED=1
    fi
}

check_stapler() {
    if xcrun -f stapler >/dev/null 2>&1; then
        echo "[ok] xcrun stapler: $(xcrun -f stapler 2>/dev/null)"
    else
        echo "[missing] xcrun stapler: unavailable; install or update the Xcode command line tools on the runner." >&2
        FAILED=1
    fi
}

echo "== macOS packaging toolchain preflight =="
check_cmd swift
check_cmd uv
check_cmd node
check_cmd npm
check_cmd hdiutil
check_cmd codesign
check_cmd python3
check_node_version
check_notarytool
check_stapler

# Signing and notarization environment check: Developer ID identity, notarytool credentials (human-readable output);
# any missing item sets FAILED=1 so CI fails before the ten-minute build instead of discovering it afterwards.
if ! "${REPO_ROOT}/stand/scripts/sign-notarize.sh" doctor; then
    FAILED=1
fi

if command -v swift >/dev/null 2>&1; then
    echo "-- swift version: $(swift --version 2>&1 | head -n 1)"
fi
if command -v uv >/dev/null 2>&1; then
    echo "-- uv version: $(uv --version)"
fi

if [ "$FAILED" -ne 0 ]; then
    echo "Preflight failed: install the missing tools above on the runner machine first." >&2
    exit 1
fi
echo "Preflight passed."

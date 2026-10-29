#!/bin/sh
# install.sh - user-level installer for podium / baton (macOS / Linux).
#
# Usage (run inside the extracted release package, which must contain the
# podium/ and baton/ app directories, web/ and this script):
#     ./install.sh                          # fresh install (warns if no credentials)
#     ./install.sh --auth-user alice --auth-password *** --api-token tok123
#     ./install.sh --home ~/.conductor/podium --port 4099
#     ./install.sh --append-path            # add ~/.local/bin to the shell config
#
# Notes:
# - No admin rights needed: the app directories are copied to
#   ~/.local/lib/conductor, ~/.local/bin holds symlinks into them, data lives
#   in ${PODIUM_HOME}, and the service is registered per-user
#   (macOS LaunchAgent / Linux systemd user unit);
# - Idempotent: re-running stops the old service first and overwrites
#   everything (upgrade scenario), leaving .old copies for rollback;
# - Credentials (Basic / API Token) only go into a permission-restricted
#   service config and never appear on any process command line;
# - Install-time verification: the script polls /api/health (up to 30 s) to
#   confirm the service is actually up.
#
# Written in the POSIX sh subset (no bash extensions); works with the
# bash 3.2 shipped by macOS.

set -eu

# ---------------------------------------------------------------------------
# Constants (service names and install locations are identical across the
# three platforms; docs and the uninstaller rely on these names)
# ---------------------------------------------------------------------------

LABEL="cc.impush.podium"          # macOS LaunchAgent label
UNIT_NAME="podium.service"        # Linux systemd user unit name
BIN_DIR="${HOME}/.local/bin"      # user-level bin dir (same on all platforms)
LIB_DIR="${HOME}/.local/lib/conductor"  # app directories live here
DEFAULT_HOME="${HOME}/.conductor/podium"
DEFAULT_PORT=4099

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

# ---------------------------------------------------------------------------
# Command-line argument parsing
# ---------------------------------------------------------------------------

HOME_DIR=""
PORT=""
AUTH_USER=""
AUTH_PASSWORD=""
API_TOKEN=""
APPEND_PATH="no"

usage() {
    sed -n '2,17p' "$0"
    exit "${1:-0}"
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --home)
            [ "$#" -ge 2 ] || { echo "error: --home requires a value" >&2; exit 2; }
            HOME_DIR=$2
            shift 2
            ;;
        --port)
            [ "$#" -ge 2 ] || { echo "error: --port requires a value" >&2; exit 2; }
            PORT=$2
            shift 2
            ;;
        --auth-user)
            [ "$#" -ge 2 ] || { echo "error: --auth-user requires a value" >&2; exit 2; }
            AUTH_USER=$2
            shift 2
            ;;
        --auth-password)
            [ "$#" -ge 2 ] || { echo "error: --auth-password requires a value" >&2; exit 2; }
            AUTH_PASSWORD=$2
            shift 2
            ;;
        --api-token)
            [ "$#" -ge 2 ] || { echo "error: --api-token requires a value" >&2; exit 2; }
            API_TOKEN=$2
            shift 2
            ;;
        --append-path)
            APPEND_PATH="yes"
            shift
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

# ---------------------------------------------------------------------------
# Small helper functions
# ---------------------------------------------------------------------------

step() {
    echo ""
    echo "==> $1"
}

die() {
    echo "error: $1" >&2
    exit 1
}

# Escape text for safe inclusion in an XML text node (& < > must be escaped)
xml_escape() {
    printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'
}

# Escape text for safe inclusion in a double-quoted systemd EnvironmentFile value
env_escape() {
    printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

health_ok() {
    # /api/health is never authenticated; 200 plus a status field means our service
    body=$(curl -fsS -m 2 "http://127.0.0.1:${PORT}/api/health" 2>/dev/null) || return 1
    printf '%s' "$body" | grep -q '"status"'
}

port_busy() {
    nc -z 127.0.0.1 "$PORT" >/dev/null 2>&1
}

# ---------------------------------------------------------------------------
# Platform detection and platform-specific helpers
# ---------------------------------------------------------------------------

PLATFORM=$(uname -s)
case "$PLATFORM" in
    Darwin|Linux) ;;
    *)
        echo "error: install.sh only supports macOS (Darwin) and Linux; got ${PLATFORM}." >&2
        echo "On Windows use install.ps1 from the release package." >&2
        exit 1
        ;;
esac

PLIST=""       # macOS service config path
UNIT_FILE=""   # Linux unit file path

if [ "$PLATFORM" = "Darwin" ]; then
    PLIST="${HOME}/Library/LaunchAgents/${LABEL}.plist"
else
    UNIT_FILE="${XDG_CONFIG_HOME:-${HOME}/.config}/systemd/user/${UNIT_NAME}"
fi

# Whether the service managed by this script is "registered and running"
own_service_running() {
    if [ "$PLATFORM" = "Darwin" ]; then
        # launchctl list <label> only prints anything once registered;
        # a running instance has "PID" = <number>
        launchctl list "$LABEL" 2>/dev/null | grep -Eq '"PID" = [0-9]+'
    else
        [ -f "$UNIT_FILE" ] || return 1
        systemctl --user is-active --quiet "$UNIT_NAME" 2>/dev/null
    fi
}

stop_own_service() {
    if [ "$PLATFORM" = "Darwin" ]; then
        # bootout stops the process and unregisters; ignore errors when not registered
        launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
    else
        systemctl --user disable --now "$UNIT_NAME" >/dev/null 2>&1 || true
    fi
}

register_and_start() {
    if [ "$PLATFORM" = "Darwin" ]; then
        if launchctl help 2>&1 | grep -qw bootout; then
            # unregister before registering so re-runs (upgrade / retry) are consistent
            launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
            launchctl bootstrap "gui/$(id -u)" "$PLIST" \
                || die "launchctl bootstrap failed; run launchctl print gui/$(id -u)/${LABEL} for details"
        else
            # old systems (pre-10.10) lack bootstrap/bootout; fall back to load/unload
            launchctl unload "$PLIST" 2>/dev/null || true
            launchctl load -w "$PLIST" \
                || die "launchctl load failed"
        fi
    else
        systemctl --user daemon-reload \
            || die "systemctl --user unavailable (run inside a login session; check XDG_RUNTIME_DIR when logged in via SSH)"
        systemctl --user enable --now "$UNIT_NAME" \
            || die "service start failed; run systemctl --user status ${UNIT_NAME} for details"
    fi
}

# ---------------------------------------------------------------------------
# Step 1: environment check (platform, package integrity, port ownership,
# interactive credential prompts)
# ---------------------------------------------------------------------------

step "1/8 Environment check"

[ -n "$HOME" ] || die "HOME is not set"
command -v curl >/dev/null 2>&1 || die "curl not found"
command -v nc >/dev/null 2>&1 || die "nc not found"

PORT=${PORT:-$DEFAULT_PORT}
case "$PORT" in
    *[!0-9]*) die "--port must be a number, got: $PORT" ;;
esac
[ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ] || die "--port out of range (1-65535): $PORT"

HOME_DIR=${HOME_DIR:-$DEFAULT_HOME}
# Data dir must be absolute (a relative path in the service config breaks
# when the service starts in a different working directory)
case "$HOME_DIR" in
    ~*) HOME_DIR="${HOME}${HOME_DIR#\~}" ;;
esac
case "$HOME_DIR" in
    /*) ;;
    *) HOME_DIR="${PWD}/${HOME_DIR}" ;;
esac

# Package integrity: the onedir app directories podium/ and baton/ plus web/ are required
[ -d "${SCRIPT_DIR}/podium" ] || die "podium app directory not found in this package (run inside the extracted release package)"
[ -x "${SCRIPT_DIR}/podium/podium" ] || die "${SCRIPT_DIR}/podium/podium not found or not executable; package is incomplete"
[ -d "${SCRIPT_DIR}/baton" ] || die "baton app directory not found in this package (run inside the extracted release package)"
[ -x "${SCRIPT_DIR}/baton/baton" ] || die "${SCRIPT_DIR}/baton/baton not found or not executable; package is incomplete"
[ -f "${SCRIPT_DIR}/web/index.html" ] || die "web/index.html not found in this package; package is incomplete"

# Port ownership: when /api/health answers, distinguish "our own old instance"
# from "someone else is on the port"
OLD_VERSION=""
if health_ok; then
    if own_service_running; then
        echo "An old instance managed by this script is running (upgrade / re-run); stopping it first"
        OLD_VERSION=$(curl -fsS -m 2 "http://127.0.0.1:${PORT}/api/health" 2>/dev/null \
            | sed -n 's/.*"version": *"\([^"]*\)".*/\1/p')
        stop_own_service
        sleep 1
        if health_ok; then
            die "old service stopped but the port still answers; inspect the process on 127.0.0.1:${PORT} manually"
        fi
    else
        die "127.0.0.1:${PORT} already serves another non-podium process; installation blocked.
Free the port first (pick another one with --port, or stop the other service and retry).
This script never touches foreign processes."
    fi
elif port_busy; then
    die "127.0.0.1:${PORT} is occupied without a podium health answer; a foreign process is suspected.
Free the port first, or pick another one with --port."
fi
echo "Port ${PORT} is available"

# Credentials: when not fully given on the command line and running on a
# terminal, prompt one by one (each prompt can be skipped with Enter)
if [ -t 0 ]; then
    if [ -z "$AUTH_USER" ] && [ -z "$AUTH_PASSWORD" ] && [ -z "$API_TOKEN" ]; then
        printf 'Optional: Basic auth user (Enter to skip): '
        read -r AUTH_USER || true
    fi
    if [ -n "$AUTH_USER" ] && [ -z "$AUTH_PASSWORD" ]; then
        printf 'Basic auth password (input hidden): '
        stty -echo
        read -r AUTH_PASSWORD || true
        stty echo
        printf '\n'
    fi
    if [ -z "$API_TOKEN" ]; then
        printf 'Optional: API token (Enter to skip): '
        read -r API_TOKEN || true
    fi
fi
[ -n "$AUTH_USER" ] && [ -z "$AUTH_PASSWORD" ] && die "--auth-user given without --auth-password, and no interactive input possible"
[ -z "$AUTH_USER" ] && [ -n "$AUTH_PASSWORD" ] && die "--auth-password given without --auth-user"
if [ -n "$AUTH_USER" ]; then
    echo "Credentials: Basic auth configured"
elif [ -n "$API_TOKEN" ]; then
    echo "Credentials: API token configured"
else
    echo "Credentials: none (a risk warning is printed after installation)"
fi

# ---------------------------------------------------------------------------
# Step 2: deploy the app directories to ~/.local/lib/conductor and link
# them into ~/.local/bin (previous copies are kept as .old for rollback)
# ---------------------------------------------------------------------------

step "2/8 Deploy binaries to ${LIB_DIR} (linked into ${BIN_DIR})"
mkdir -p "$LIB_DIR" "$BIN_DIR"
for name in podium baton; do
    src="${SCRIPT_DIR}/${name}"
    target_dir="${LIB_DIR}/${name}"
    link="${BIN_DIR}/${name}"
    # Keep the previous app directory for rollback
    if [ -e "${target_dir}.old" ] || [ -L "${target_dir}.old" ]; then
        rm -rf "${target_dir}.old"
    fi
    if [ -e "$target_dir" ] || [ -L "$target_dir" ]; then
        mv "$target_dir" "${target_dir}.old"
        echo "Kept previous ${name} app directory as ${target_dir}.old (swap back manually to roll back)"
    fi
    cp -R "$src" "$target_dir"
    chmod +x "${target_dir}/${name}"
    if [ "$PLATFORM" = "Darwin" ]; then
        # Archives extracted from browser downloads may carry the quarantine
        # attribute; without removing it macOS blocks the first launch
        xattr -dr com.apple.quarantine "$target_dir" 2>/dev/null || true
    fi
    # Recreate the bin symlink; the old link (or a legacy onefile binary) is
    # kept as .old
    rm -f "${link}.old"
    if [ -e "$link" ] || [ -L "$link" ]; then
        mv "$link" "${link}.old"
    fi
    ln -s "${target_dir}/${name}" "$link"
done
echo "Symlinks created: ${BIN_DIR}/podium, ${BIN_DIR}/baton"

# ---------------------------------------------------------------------------
# Step 3: initialize the data directory
# ---------------------------------------------------------------------------

step "3/8 Initialize data directory ${HOME_DIR}"
mkdir -p "${HOME_DIR}/logs" "${HOME_DIR}/uploads" "${HOME_DIR}/share"

# ---------------------------------------------------------------------------
# Step 4: copy web assets to share/web (wipe and recreate = full refresh)
# and write the version marker
# ---------------------------------------------------------------------------

step "4/8 Copy web assets to ${HOME_DIR}/share/web"
rm -rf "${HOME_DIR}/share/web"
mkdir -p "${HOME_DIR}/share/web"
cp -R "${SCRIPT_DIR}/web/." "${HOME_DIR}/share/web/"

PODIUM_NEW_VERSION=$("${BIN_DIR}/podium" --version 2>/dev/null | awk '{print $NF}')
PODIUM_NEW_VERSION=${PODIUM_NEW_VERSION:-unknown}
MUSICAL_VERSION=unknown
if [ -f "${SCRIPT_DIR}/web/.musical-version" ]; then
    MUSICAL_VERSION=$(head -n 1 "${SCRIPT_DIR}/web/.musical-version")
fi
{
    echo "podium ${PODIUM_NEW_VERSION}"
    echo "musical ${MUSICAL_VERSION}"
} > "${HOME_DIR}/share/web/.podium-web-version"
echo "Version marker: podium ${PODIUM_NEW_VERSION} / musical ${MUSICAL_VERSION}"

# ---------------------------------------------------------------------------
# Step 5: build the credential carrier (env vars inside the plist on macOS;
# a podium.env file with mode 0600 on Linux)
# ---------------------------------------------------------------------------

step "5/8 Build credential carrier"
ENV_FILE="${HOME_DIR}/podium.env"
rm -f "$ENV_FILE"
if [ -n "$AUTH_USER" ] || [ -n "$API_TOKEN" ]; then
    if [ "$PLATFORM" = "Linux" ]; then
        {
            [ -n "$AUTH_USER" ] && printf 'PODIUM_AUTH_USER="%s"\n' "$(env_escape "$AUTH_USER")"
            [ -n "$AUTH_PASSWORD" ] && printf 'PODIUM_AUTH_PASSWORD="%s"\n' "$(env_escape "$AUTH_PASSWORD")"
            [ -n "$API_TOKEN" ] && printf 'PODIUM_API_TOKEN="%s"\n' "$(env_escape "$API_TOKEN")"
        } > "$ENV_FILE"
        chmod 600 "$ENV_FILE"
        echo "Credentials written to ${ENV_FILE} (mode 600)"
    else
        echo "Credentials will be embedded in the plist EnvironmentVariables (plist mode 600)"
    fi
else
    # No credentials this time: drop any old credential file so a stale one
    # cannot be picked up by the service
    echo "No credentials given (any previous credential file has been removed)"
fi

# ---------------------------------------------------------------------------
# Step 6: generate the service config (explicit --home / --webroot / --port;
# PATH snapshot taken at install time)
# ---------------------------------------------------------------------------

step "6/8 Generate service config"

# PATH snapshot: launchd / systemd user services do not read ~/.profile, so
# the baton child process relies on the PATH captured here to find the user's
# agent command-line tools. Expand ~ to the absolute path and make sure the
# bin dir is in the snapshot.
PATH_SNAPSHOT=$(printf '%s' "$PATH" | sed "s|~|${HOME}|g")
case ":${PATH_SNAPSHOT}:" in
    *":${BIN_DIR}:"*) ;;
    *) PATH_SNAPSHOT="${PATH_SNAPSHOT}:${BIN_DIR}" ;;
esac

if [ "$PLATFORM" = "Darwin" ]; then
    mkdir -p "${HOME}/Library/LaunchAgents"
    # Turn each credential into a plist key/value fragment
    CREDS_XML=""
    if [ -n "$AUTH_USER" ]; then
        CREDS_XML="${CREDS_XML}
    <key>PODIUM_AUTH_USER</key>
    <string>$(xml_escape "$AUTH_USER")</string>"
    fi
    if [ -n "$AUTH_PASSWORD" ]; then
        CREDS_XML="${CREDS_XML}
    <key>PODIUM_AUTH_PASSWORD</key>
    <string>$(xml_escape "$AUTH_PASSWORD")</string>"
    fi
    if [ -n "$API_TOKEN" ]; then
        CREDS_XML="${CREDS_XML}
    <key>PODIUM_API_TOKEN</key>
    <string>$(xml_escape "$API_TOKEN")</string>"
    fi
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>${LABEL}</string>
    <key>ProgramArguments</key>
    <array>
        <string>${BIN_DIR}/podium</string>
        <string>serve</string>
        <string>--home</string>
        <string>${HOME_DIR}</string>
        <string>--webroot</string>
        <string>${HOME_DIR}/share/web</string>
        <string>--port</string>
        <string>${PORT}</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <dict>
        <key>SuccessfulExit</key>
        <false/>
    </dict>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>${PATH_SNAPSHOT}</string>
        <key>PODIUM_BATON_EXEC</key>
        <string>${BIN_DIR}/baton</string>${CREDS_XML}
    </dict>
    <key>WorkingDirectory</key>
    <string>${HOME_DIR}</string>
    <key>StandardOutPath</key>
    <string>${HOME_DIR}/logs/launchd.out.log</string>
    <key>StandardErrorPath</key>
    <string>${HOME_DIR}/logs/launchd.err.log</string>
</dict>
</plist>
EOF
    chmod 600 "$PLIST"
    echo "Service config written to ${PLIST} (mode 600)"
else
    mkdir -p "$(dirname "$UNIT_FILE")"
    ENV_LINE=""
    [ -f "$ENV_FILE" ] && ENV_LINE="EnvironmentFile=${ENV_FILE}"
    cat > "$UNIT_FILE" <<EOF
[Unit]
Description=podium - local server of conductor

[Service]
Type=exec
ExecStart=${BIN_DIR}/podium serve --home ${HOME_DIR} --webroot ${HOME_DIR}/share/web --port ${PORT}
Restart=on-failure
RestartSec=3
${ENV_LINE}
Environment=PATH=${PATH_SNAPSHOT}
Environment=PODIUM_BATON_EXEC=${BIN_DIR}/baton

[Install]
WantedBy=default.target
EOF
    echo "Service config written to ${UNIT_FILE}"
fi

# ---------------------------------------------------------------------------
# Step 7: register and start the service
# ---------------------------------------------------------------------------

step "7/8 Register and start service"
register_and_start

# ---------------------------------------------------------------------------
# Step 8: install-time verification (poll /api/health up to 30 s) and result
# ---------------------------------------------------------------------------

step "8/8 Verify service"
VERIFIED="no"
i=0
while [ "$i" -lt 30 ]; do
    if health_ok; then
        VERIFIED="yes"
        break
    fi
    sleep 1
    i=$((i + 1))
done

if [ "$VERIFIED" != "yes" ]; then
    echo "error: service registered but no health answer within 30 s." >&2
    if [ "$PLATFORM" = "Darwin" ]; then
        echo "Inspect: launchctl print gui/$(id -u)/${LABEL}; log ${HOME_DIR}/logs/launchd.err.log" >&2
    else
        echo "Inspect: systemctl --user status ${UNIT_NAME}; log ${HOME_DIR}/logs/podium.log" >&2
    fi
    exit 1
fi

echo ""
echo "Installation complete:"
echo "  Service: ${LABEL} (launchctl list | grep podium)"
echo "  Web UI: http://127.0.0.1:${PORT}/web/"
echo "  Data directory: ${HOME_DIR}"
if [ -n "$OLD_VERSION" ]; then
    echo "  Version: ${OLD_VERSION} -> ${PODIUM_NEW_VERSION}"
else
    echo "  Version: ${PODIUM_NEW_VERSION}"
fi

if [ -z "$AUTH_USER" ] && [ -z "$API_TOKEN" ]; then
    echo ""
    echo "=========================================="
    echo "WARNING: no credentials configured for this install"
    echo "  The service allows all requests on 0.0.0.0:${PORT},"
    echo "  and the terminal channel /ws/terminal lets anyone"
    echo "  who can connect execute commands."
    echo "  To add credentials later, re-run this script with"
    echo "  --auth-user / --auth-password / --api-token."
    echo "=========================================="
fi

# ---------------------------------------------------------------------------
# Optional: append ~/.local/bin to the shell config (macOS PATH omits it by default)
# ---------------------------------------------------------------------------

if [ "$APPEND_PATH" = "yes" ]; then
    case "${SHELL:-}" in
        */zsh) RC_FILE="${HOME}/.zshrc" ;;
        */bash) RC_FILE="${HOME}/.bash_profile" ;;
        *) RC_FILE="${HOME}/.profile" ;;
    esac
    LINE="export PATH=\"\$HOME/.local/bin:\$PATH\""
    if grep -qsF "$LINE" "$RC_FILE" 2>/dev/null; then
        echo "${RC_FILE} already contains ~/.local/bin; skipping"
    else
        printf '%s\n' "$LINE" >> "$RC_FILE"
        echo "Appended ~/.local/bin to ${RC_FILE} (takes effect in new terminals)"
    fi
elif ! printf '%s' ":${PATH}:" | grep -qs ":${BIN_DIR}:"; then
    echo "Note: ${BIN_DIR} is not on your current PATH; consider re-running with"
    echo "      --append-path, or add manually to the shell config: export PATH=\"\$HOME/.local/bin:\$PATH\""
fi

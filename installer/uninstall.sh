#!/bin/sh
# uninstall.sh - user-level uninstaller for podium / baton (Linux).
#
# Usage:
#     ./uninstall.sh                      # stop and unregister the service; keep data
#     ./uninstall.sh --remove-binaries    # also remove ~/.local/bin links and app dirs
#     ./uninstall.sh --purge              # also delete the whole data directory
#                                         # (asks for confirmation first)
#
# Notes:
# - By default only the service and its config are removed; the database,
#   logs and share/web are always kept, to prevent accidental data loss;
# - macOS is NOT supported here: on macOS quit Conductor from the menu bar
#   and delete Conductor.app (see stand/README.md);
# - The data directory location is discovered from the existing service
#   config first (works for custom --home installs), falling back to the
#   default ~/.conductor/podium;
# - Written in the POSIX sh subset (no bash extensions).

set -eu

UNIT_NAME="podium.service"
BIN_DIR="${HOME}/.local/bin"
LIB_DIR="${HOME}/.local/lib/conductor"
DEFAULT_HOME="${HOME}/.conductor/podium"

REMOVE_BINARIES="no"
PURGE="no"

usage() {
    sed -n '2,17p' "$0"
    exit "${1:-0}"
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --remove-binaries)
            REMOVE_BINARIES="yes"
            shift
            ;;
        --purge)
            PURGE="yes"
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

PLATFORM=$(uname -s)
case "$PLATFORM" in
    Linux) ;;
    Darwin)
        echo "error: uninstall.sh no longer supports macOS." >&2
        echo "On macOS quit Conductor from the menu bar and delete Conductor.app" >&2
        echo "(see stand/README.md)." >&2
        exit 1
        ;;
    *)
        echo "error: uninstall.sh only supports Linux; got ${PLATFORM}." >&2
        echo "On Windows use uninstall.ps1 from the release package." >&2
        exit 1
        ;;
esac

UNIT_FILE="${XDG_CONFIG_HOME:-${HOME}/.config}/systemd/user/${UNIT_NAME}"

die() {
    echo "error: $1" >&2
    exit 1
}

# Discover the data directory from the existing service config (works for
# custom --home installs too)
detect_home() {
    if [ -f "$UNIT_FILE" ]; then
        home=$(sed -n 's/.*--home[= ]\([^ ]*\).*/\1/p' "$UNIT_FILE" | head -n 1)
        if [ -n "$home" ]; then
            printf '%s' "$home"
            return 0
        fi
    fi
    printf '%s' "$DEFAULT_HOME"
}

HOME_DIR=$(detect_home)

echo "==> Stop and unregister service (${UNIT_NAME})"
systemctl --user disable --now "$UNIT_NAME" >/dev/null 2>&1 || true
if [ -f "$UNIT_FILE" ]; then
    rm -f "$UNIT_FILE"
    systemctl --user daemon-reload >/dev/null 2>&1 || true
    echo "Service config removed: ${UNIT_FILE}"
fi

if [ "$REMOVE_BINARIES" = "yes" ]; then
    echo "==> Remove binaries (--remove-binaries)"
    # bin entries are symlinks (or legacy onefile files); lib entries are the
    # onedir app directories; both may exist as .old rollback copies
    for f in "${BIN_DIR}/podium" "${BIN_DIR}/podium.old" \
             "${BIN_DIR}/baton" "${BIN_DIR}/baton.old"; do
        if [ -e "$f" ] || [ -L "$f" ]; then
            rm -f "$f"
            echo "Removed ${f}"
        fi
    done
    for d in "${LIB_DIR}/podium" "${LIB_DIR}/podium.old" \
             "${LIB_DIR}/baton" "${LIB_DIR}/baton.old"; do
        if [ -e "$d" ] || [ -L "$d" ]; then
            rm -rf "$d"
            echo "Removed ${d}"
        fi
    done
else
    echo "==> Binaries kept (default): ${BIN_DIR} symlinks and ${LIB_DIR} app directories are kept; clean them up manually if not needed"
fi

if [ "$PURGE" = "yes" ]; then
    echo "==> Delete data directory (--purge)"
    printf 'Delete the whole data directory %s ? This cannot be undone, type yes to continue: ' "$HOME_DIR"
    read -r answer || true
    if [ "$answer" != "yes" ]; then
        echo "Cancelled; data directory kept."
    else
        rm -rf "$HOME_DIR"
        echo "Deleted ${HOME_DIR}"
    fi
else
    echo "==> Data directory kept (default): ${HOME_DIR} (database, logs, share/web)"
    echo "    Add --purge to delete it once you are sure it is no longer needed"
fi

echo ""
echo "Uninstall complete."

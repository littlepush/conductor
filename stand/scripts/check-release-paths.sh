#!/bin/sh
# Reject release files that contain private or unreviewed build paths.

set -eu

usage() {
    echo "Usage: check-release-paths.sh <release-directory> <allowlist-file> <private-prefix> [private-prefix ...]" >&2
    exit 1
}

[ "$#" -ge 3 ] || usage

RELEASE_DIR=$1
ALLOWLIST_FILE=$2
shift 2

[ -d "$RELEASE_DIR" ] || {
    echo "Error: release directory does not exist: ${RELEASE_DIR}" >&2
    exit 1
}
[ -f "$ALLOWLIST_FILE" ] || {
    echo "Error: release path allowlist does not exist: ${ALLOWLIST_FILE}" >&2
    exit 1
}

: "${HOME:?HOME must be set}"
TMP_BASE="${HOME}/.agents/tmp"
mkdir -p "$TMP_BASE"
SCAN_DIR=$(mktemp -d "${TMP_BASE}/release-path-check.XXXXXX")
cleanup() {
    rm -rf "$SCAN_DIR"
}
trap cleanup EXIT INT TERM

FILES_FILE="${SCAN_DIR}/files"
STRINGS_FILE="${SCAN_DIR}/strings"
RECORDS_FILE="${SCAN_DIR}/records"
PATTERNS_FILE="${SCAN_DIR}/patterns"
DENIED_FILE="${SCAN_DIR}/denied"
TAB=$(printf '\t')
: > "$RECORDS_FILE"
: > "$DENIED_FILE"

if ! find "$RELEASE_DIR" -type f -print > "$FILES_FILE"; then
    echo "Error: could not list release files." >&2
    exit 1
fi

# Each allowlist line is a POSIX extended regular expression matched against
# "relative-file<TAB>extracted-path". Empty lines and comments are ignored.
if ! awk 'NF && $0 !~ /^[[:space:]]*#/ { print }' "$ALLOWLIST_FILE" > "$PATTERNS_FILE"; then
    echo "Error: could not read the release path allowlist." >&2
    exit 1
fi
if [ -s "$PATTERNS_FILE" ]; then
    if printf '\n' | grep -E -q -f "$PATTERNS_FILE"; then
        :
    else
        grep_status=$?
        if [ "$grep_status" -ne 1 ]; then
            echo "Error: could not evaluate the release path allowlist." >&2
            exit 1
        fi
    fi
fi

while IFS= read -r release_file; do
    relative_file=".${release_file#"$RELEASE_DIR"}"
    if ! strings -a "$release_file" > "$STRINGS_FILE"; then
        echo "Error: could not inspect a release file: ${relative_file}" >&2
        exit 1
    fi

    for private_prefix in "$@"; do
        [ -n "$private_prefix" ] || {
            echo "Error: private path prefix must not be empty." >&2
            exit 1
        }
        if grep -F -q -- "$private_prefix" "$STRINGS_FILE"; then
            printf '%s\n' "$relative_file" >> "$DENIED_FILE"
        else
            grep_status=$?
            if [ "$grep_status" -ne 1 ]; then
                echo "Error: could not inspect a release file: ${relative_file}" >&2
                exit 1
            fi
        fi
    done

    if ! awk -v file="$relative_file" '
        {
            remaining = $0
            while (match(remaining, /\/(Users|home)\/[^[:space:]",]*/)) {
                print file "\t" substr(remaining, RSTART, RLENGTH)
                remaining = substr(remaining, RSTART + RLENGTH)
            }
        }
    ' "$STRINGS_FILE" >> "$RECORDS_FILE"; then
        echo "Error: could not inspect a release file: ${relative_file}" >&2
        exit 1
    fi
done < "$FILES_FILE"

while IFS= read -r record; do
    [ -n "$record" ] || continue
    if [ -s "$PATTERNS_FILE" ]; then
        if printf '%s\n' "$record" | grep -E -q -f "$PATTERNS_FILE"; then
            continue
        else
            grep_status=$?
            if [ "$grep_status" -ne 1 ]; then
                echo "Error: could not evaluate the release path allowlist." >&2
                exit 1
            fi
        fi
    fi
    record_file=${record%%"${TAB}"*}
    printf '%s\n' "$record_file" >> "$DENIED_FILE"
done < "$RECORDS_FILE"

if [ -s "$DENIED_FILE" ]; then
    echo "Error: release files contain a private or unreviewed build path:" >&2
    LC_ALL=C sort -u "$DENIED_FILE" >&2
    exit 1
fi

echo "Release path check passed."

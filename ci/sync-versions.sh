#!/usr/bin/env bash
# sync-versions: unifies the version number by rewriting every version definition point to the same value.
# See VERSION.md for the unified scheme: the four packages (conductor / baton / podium / musical) carry
# always equals the release tag version; this script is the hand that writes that equation into the files.
#
# Usage (from the repository root):
#   ci/sync-versions.sh 0.3.0            # rewrite every version definition point
#   ci/sync-versions.sh 0.3.0 --dry-run  # only preview the diff, then restore the files
#
# Rewrite points:
#   1-4. the __version__ in each package's __init__.py (all four pyprojects use a dynamic
#        version read from __init__.py, so the pyprojects themselves need no edit).
#   5.   musical/frontend/src/python-template/__init__.py (the template handed to user projects; tracks musical).
#   6.   the top-level version in musical/frontend/package.json.
#   7.   the two root version fields in musical/frontend/package-lock.json.
#   8.   uv.lock (run uv lock once so the lockfile matches the dynamic version setup;
#        members became dynamic so the lock records no member versions — normally a no-op, a consistency check).
#
# This script only rewrites files and never commits; bump-tag.sh owns the commit and the tag (the release commit).
set -euo pipefail

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "${SCRIPT_DIR}/.." && pwd)

DRY_RUN=0
VERSION=""
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        -*) echo "Error: unknown argument ${arg}; supported: --dry-run." >&2; exit 1 ;;
        *)
            if [ -n "$VERSION" ]; then
                echo "Error: only one version may be given; got: ${VERSION} and ${arg}." >&2
                exit 1
            fi
            VERSION="${arg#v}"
            ;;
    esac
done

if ! echo "$VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
    echo "Error: the version must look like X.Y.Z (e.g. 0.3.0); got: ${VERSION:-<empty>}." >&2
    exit 1
fi

# __version__-style version definition points, relative to the repository root.
INIT_FILES=(
    "src/conductor/__init__.py"
    "baton/src/baton/__init__.py"
    "podium/src/podium/__init__.py"
    "musical/src/conductor/musical/__init__.py"
    "conductor/src/conductor_service/__init__.py"
    "musical/frontend/src/python-template/__init__.py"
)

cd "$REPO_ROOT"

TOUCHED=("${INIT_FILES[@]}" "musical/frontend/package.json" "musical/frontend/package-lock.json")

# Before the dry run, back up the files that will be rewritten; restore them from the backup afterwards.
# git checkout is not used for the restore: it restores the index, and uncommitted local changes
# (e.g. a manual earlier run of this script) would be silently wiped.
BACKUP_DIR=""
if [ "$DRY_RUN" = "1" ]; then
    : "${HOME:?HOME must be set}"
    mkdir -p "${HOME}/.agents/tmp"
    BACKUP_DIR=$(mktemp -d "${HOME}/.agents/tmp/sync-versions.XXXXXX")
    for f in "${TOUCHED[@]}"; do
        mkdir -p "${BACKUP_DIR}/$(dirname "$f")"
        cp "$f" "${BACKUP_DIR}/$f"
    done
fi

# Rewrite every definition point. The rewrites use python3 regex (avoiding sed dialect drift
# between macOS and Linux); any file whose version line count is not exactly one fails loudly.
python3 - "$VERSION" "${INIT_FILES[@]}" <<'PY'
import re
import sys

version = sys.argv[1]
init_files = sys.argv[2:]

for rel in init_files:
    with open(rel, encoding="utf-8") as f:
        text = f.read()
    new_text, n = re.subn(
        r'(__version__\s*=\s*")[^"]*(")',
        rf"\g<1>{version}\g<2>",
        text,
    )
    if n != 1:
        sys.exit(f"Error: {rel} does not have exactly one __version__ assignment (found {n}); refusing to rewrite.")
    with open(rel, "w", encoding="utf-8") as f:
        f.write(new_text)
    print(f"rewrote {rel} -> {version}")

# package.json: only the top-level version field. It is the file's first "version": key
# (npm's key order is fixed name, version, ...; dependency entries never reuse that key name),
# and a count=1 regex keeps the diff to exactly this line.
pkg_path = "musical/frontend/package.json"
with open(pkg_path, encoding="utf-8") as f:
    text = f.read()
new_text, n = re.subn(
    r'("version"\s*:\s*")[^"]*(")',
    rf"\g<1>{version}\g<2>",
    text,
    count=1,
)
if n != 1:
    sys.exit(f"Error: {pkg_path} has no top-level version field; refusing to rewrite.")
with open(pkg_path, "w", encoding="utf-8") as f:
    f.write(new_text)
print(f"rewrote {pkg_path} -> {version}")

# package-lock.json: the two root fields, the top-level version and packages[""].version.
# The whole file is rewritten as JSON (json.dump's 2-space indent is byte-identical to npm's output, verified),
# Parse it and rewrite both by structure, independent of text order.
lock_path = "musical/frontend/package-lock.json"
import json

with open(lock_path, encoding="utf-8") as f:
    lock = json.load(f)
lock["version"] = version
if isinstance(lock.get("packages"), dict) and "" in lock["packages"]:
    lock["packages"][""]["version"] = version
with open(lock_path, "w", encoding="utf-8") as f:
    json.dump(lock, f, indent=2, ensure_ascii=False)
    f.write("\n")
print(f"rewrote {lock_path} -> {version}")
PY

if [ "$DRY_RUN" = "1" ]; then
    echo ""
    echo "== planned version changes (dry-run preview; original contents are restored afterwards) =="
    git diff -- "${TOUCHED[@]}" || true
    for f in "${TOUCHED[@]}"; do
        cp "${BACKUP_DIR}/$f" "$f"
    done
    rm -rf "${BACKUP_DIR}"
    echo ""
    echo "(dry run) Original contents restored; the uv.lock check runs for real (uv lock), skipped here."
    echo "(dry run) A real run commits these changes through bump-tag.sh as chore(release): vX.Y.Z."
    exit 0
fi

# uv.lock consistency check: members became dynamic versions so the lock no longer records their versions;
# normally nothing changes here, and a broken dynamic setup in a pyproject fails loudly.
echo "Checking uv.lock ..."
uv lock

echo ""
echo "Versions synced to ${VERSION}. Files touched:"
printf '  %s\n' "${TOUCHED[@]}" "  uv.lock"

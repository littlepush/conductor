#!/usr/bin/env bash
# Update every version definition in the repository to the same value.
#
# Run this script from the repository root:
#   tools/sync-versions.sh 0.3.0
#   tools/sync-versions.sh 0.3.0 --dry-run
#
# The script updates these files:
#   1-6. Package and generated-template __version__ assignments.
#   7.   The top-level version in musical/frontend/package.json.
#   8.   The two root package versions in musical/frontend/package-lock.json.
#   9.   uv.lock, through `uv lock`, to check workspace consistency.
#
# The script changes files only. It does not create a commit or tag. Release
# automation is maintained outside the public product repository.
set -euo pipefail

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "${SCRIPT_DIR}/.." && pwd)

DRY_RUN=0
VERSION=""
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        -*)
            echo "Unknown argument: ${arg}. Supported argument: --dry-run." >&2
            exit 1
            ;;
        *)
            if [ -n "$VERSION" ]; then
                echo "Only one version may be specified; received ${VERSION} and ${arg}." >&2
                exit 1
            fi
            VERSION="${arg#v}"
            ;;
    esac
done

if ! echo "$VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
    echo "Version must use X.Y.Z format, for example 0.3.0; received ${VERSION:-<empty>}." >&2
    exit 1
fi

# Version assignments relative to the repository root.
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

# A dry run copies every file that will be changed into a task-specific
# temporary directory. Restoring from these copies preserves any changes that
# were already present before the command started.
BACKUP_DIR=""
if [ "$DRY_RUN" = "1" ]; then
    : "${HOME:?HOME must be set}"
    mkdir -p "${HOME}/.agents/tmp"
    BACKUP_DIR=$(mktemp -d "${HOME}/.agents/tmp/sync-versions.XXXXXX")
    for file in "${TOUCHED[@]}"; do
        mkdir -p "${BACKUP_DIR}/$(dirname "$file")"
        cp "$file" "${BACKUP_DIR}/$file"
    done
fi

# Python performs the replacements without relying on platform-specific sed
# options. Each expected assignment must occur exactly once.
uv run python - "$VERSION" "${INIT_FILES[@]}" <<'PY'
import json
import re
import sys

version = sys.argv[1]
init_files = sys.argv[2:]

for relative_path in init_files:
    with open(relative_path, encoding="utf-8") as version_file:
        text = version_file.read()
    new_text, count = re.subn(
        r'(__version__\s*=\s*")[^"]*(")',
        rf"\g<1>{version}\g<2>",
        text,
    )
    if count != 1:
        sys.exit(
            f"Expected one __version__ assignment in {relative_path}; found {count}."
        )
    with open(relative_path, "w", encoding="utf-8") as version_file:
        version_file.write(new_text)
    print(f"Updated {relative_path} -> {version}")

# package.json keeps its top-level version as the first version key. Limit the
# replacement to that one occurrence so dependency data remains unchanged.
package_path = "musical/frontend/package.json"
with open(package_path, encoding="utf-8") as package_file:
    text = package_file.read()
new_text, count = re.subn(
    r'("version"\s*:\s*")[^"]*(")',
    rf"\g<1>{version}\g<2>",
    text,
    count=1,
)
if count != 1:
    sys.exit(f"The top-level version field was not found in {package_path}.")
with open(package_path, "w", encoding="utf-8") as package_file:
    package_file.write(new_text)
print(f"Updated {package_path} -> {version}")

# Parse package-lock.json and update its two root package version fields.
lock_path = "musical/frontend/package-lock.json"
with open(lock_path, encoding="utf-8") as lock_file:
    lock = json.load(lock_file)
lock["version"] = version
if isinstance(lock.get("packages"), dict) and "" in lock["packages"]:
    lock["packages"][""]["version"] = version
with open(lock_path, "w", encoding="utf-8") as lock_file:
    json.dump(lock, lock_file, indent=2, ensure_ascii=False)
    lock_file.write("\n")
print(f"Updated {lock_path} -> {version}")
PY

if [ "$DRY_RUN" = "1" ]; then
    echo ""
    echo "== Version changes from this dry run =="
    git diff -- "${TOUCHED[@]}" || true
    for file in "${TOUCHED[@]}"; do
        cp "${BACKUP_DIR}/$file" "$file"
    done
    rm -rf "${BACKUP_DIR}"
    echo ""
    echo "Dry run complete. Original files were restored; uv.lock was not checked."
    echo "A normal run changes version files without creating a commit or tag."
    exit 0
fi

echo "Checking uv.lock ..."
uv lock

echo ""
echo "Version updated to ${VERSION} in:"
printf '  %s\n' "${TOUCHED[@]}" "uv.lock"

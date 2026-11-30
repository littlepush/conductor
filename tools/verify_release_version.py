"""Verify that every version definition point declares the same version.

The release merge request pipeline runs this check instead of the full
product suites: a release commit changes only version files, so the
cross-file consistency check is the discriminating verification. The
definition points mirror tools/sync-versions.sh and VERSION.md.
"""

import json
import re
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent

INIT_FILES = (
    "src/conductor/__init__.py",
    "baton/src/baton/__init__.py",
    "podium/src/podium/__init__.py",
    "musical/src/conductor/musical/__init__.py",
    "musical/frontend/src/python-template/__init__.py",
)
PACKAGE_JSON = "musical/frontend/package.json"
PACKAGE_LOCK_JSON = "musical/frontend/package-lock.json"

_VERSION_ASSIGNMENT = re.compile(r'^__version__\s*=\s*"([^"]+)"\s*$', re.MULTILINE)


class VersionMismatch(Exception):
    """One version definition point does not carry the expected version."""


def read_init_version(path: Path) -> str:
    """Return the single __version__ assignment of one package __init__ file."""
    assignments = _VERSION_ASSIGNMENT.findall(path.read_text(encoding="utf-8"))
    if len(assignments) != 1:
        raise VersionMismatch(
            f"expected one __version__ assignment in {path}, found {len(assignments)}"
        )
    return assignments[0]


def verify_versions(root: Path) -> str:
    """Compare every version definition point under root and return the version."""
    version = read_init_version(root / INIT_FILES[0])
    for relative in INIT_FILES[1:]:
        declared = read_init_version(root / relative)
        if declared != version:
            raise VersionMismatch(
                f"{relative} declares {declared}; the root package declares {version}"
            )
    package = json.loads((root / PACKAGE_JSON).read_text(encoding="utf-8"))
    if package.get("version") != version:
        raise VersionMismatch(
            f"{PACKAGE_JSON} declares {package.get('version')}; expected {version}"
        )
    lock = json.loads((root / PACKAGE_LOCK_JSON).read_text(encoding="utf-8"))
    lock_versions = (
        lock.get("version"),
        lock.get("packages", {}).get("", {}).get("version"),
    )
    if lock_versions != (version, version):
        raise VersionMismatch(
            f"{PACKAGE_LOCK_JSON} declares {lock_versions[0]}/{lock_versions[1]};"
            f" expected {version}"
        )
    return version


def main(root: Path = REPOSITORY_ROOT) -> None:
    """Print the unified version, or fail with the first mismatch found."""
    try:
        version = verify_versions(root)
    except VersionMismatch as error:
        print(f"version check failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"All version definition points declare {version}.")


if __name__ == "__main__":
    main()

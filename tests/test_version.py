"""Check package imports and version consistency across all five packages.

ci/sync-versions.sh updates every version definition for a release (VERSION.md).
Reject partial version updates during merge-request checks.

The musical wheel installs under conductor/musical, but its editable install
uses a separate source tree. Load its module by path so both layouts work.
"""

import importlib.util
from pathlib import Path

import baton
import conductor
import conductor_service
import podium

_MUSICAL_INIT = (
    Path(__file__).resolve().parents[1]
    / "musical"
    / "src"
    / "conductor"
    / "musical"
    / "__init__.py"
)


def _load_musical_version() -> str:
    """Load musical by source path and return its __version__."""
    spec = importlib.util.spec_from_file_location("conductor.musical", _MUSICAL_INIT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    version = getattr(module, "__version__", None)
    assert isinstance(version, str)
    return version


def test_version_exists() -> None:
    """The root version must be a numeric X.Y.Z string."""
    assert isinstance(conductor.__version__, str)
    parts = conductor.__version__.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts), conductor.__version__


def test_versions_unified() -> None:
    """All five packages must have the same version."""
    versions = {
        "conductor": conductor.__version__,
        "baton": baton.__version__,
        "podium": podium.__version__,
        "musical": _load_musical_version(),
        "conductor-service": conductor_service.__version__,
    }
    assert len(set(versions.values())) == 1, (
        f"Package versions differ (see VERSION.md; "
        f"release with ./ci/bump-tag.sh or update with ./ci/sync-versions.sh <version>): {versions}"
    )

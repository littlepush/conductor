"""Check package imports and version consistency across all five packages.

tools/sync-versions.sh updates every version definition (VERSION.md).
Reject partial version updates during merge-request checks.

The musical wheel installs under conductor/musical, but its editable install
uses a separate source tree. Load its module by path so both layouts work.
"""

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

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
_SYNC_VERSIONS = Path(__file__).resolve().parents[1] / "tools" / "sync-versions.sh"
_CJK_TEXT = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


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
        f"update with ./tools/sync-versions.sh <version>): {versions}"
    )


def test_sync_versions_uses_english_project_text() -> None:
    """The public version tool must not contain Chinese project text."""
    content = _SYNC_VERSIONS.read_text(encoding="utf-8")

    assert _CJK_TEXT.search(content) is None


@pytest.mark.parametrize(
    ("arguments", "received"),
    [
        ((), "<empty>"),
        (("1.2",), "1.2"),
    ],
)
def test_sync_versions_rejects_missing_and_invalid_versions(
    arguments: tuple[str, ...], received: str
) -> None:
    """Invalid version input must fail with an English message."""
    result = subprocess.run(
        ["bash", str(_SYNC_VERSIONS), *arguments],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 1
    assert result.stdout == ""
    assert "Version must use X.Y.Z format" in result.stderr
    assert f"received {received}." in result.stderr
    assert _CJK_TEXT.search(result.stderr) is None

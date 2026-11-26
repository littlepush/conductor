"""Verify the generated Musical Web asset layout.

Only ``__init__.py`` is tracked. ``npm run build`` creates the remaining files,
so generated-file checks run only when ``index.html`` is present.
"""

from pathlib import Path

import pytest

MUSICAL_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = MUSICAL_ROOT / "src" / "conductor" / "musical"


BUILT = (ASSETS_DIR / "index.html").is_file()

needs_build = pytest.mark.skipif(
    not BUILT,
    reason="the frontend has not been built; run npm run build in musical/frontend first",
)


def test_package_init_exists() -> None:
    """The package keeps its tracked version module without a frontend build."""
    init = ASSETS_DIR / "__init__.py"
    assert init.is_file(), f"__init__.py missing:{init}"


@needs_build
def test_index_html_exists() -> None:
    """A completed frontend build contains a non-empty entry page."""
    index = ASSETS_DIR / "index.html"
    assert index.is_file(), f"index.html missing:{index}"
    assert index.stat().st_size > 0, "index.html must not be empty"


@needs_build
def test_assets_dir_has_bundled_assets() -> None:
    """A completed frontend build contains bundled JavaScript and CSS assets."""
    assets = ASSETS_DIR / "assets"
    assert assets.is_dir(), f"assets/ directory missing:{assets}"
    bundled = [p for p in assets.iterdir() if p.is_file()]
    assert bundled, f"assets/ directory is empty: {assets}"


@needs_build
def test_favicon_ico_has_three_sizes() -> None:
    """The ICO contains browser-ready 16, 32, and 48 pixel entries."""
    ico = ASSETS_DIR / "favicon.ico"
    assert ico.is_file(), f"favicon.ico missing:{ico}"
    raw = ico.read_bytes()
    assert len(raw) >= 6, "favicon.ico is too small to be a valid ICO file"
    count = int.from_bytes(raw[4:6], "little")
    assert count >= 3, f"favicon.ico contains fewer than three entries: {count}"
    sizes = set()
    for i in range(count):
        entry = raw[6 + i * 16 : 6 + (i + 1) * 16]
        assert len(entry) == 16, "favicon.ico directory entry is truncated"
        sizes.add((entry[0] or 256, entry[1] or 256))
    assert {(16, 16), (32, 32), (48, 48)} <= sizes, (
        f"favicon.ico is missing a 16, 32, or 48 pixel entry; actual sizes: {sorted(sizes)}"
    )

"""Test web assets module."""

from pathlib import Path

import pytest

MUSICAL_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = MUSICAL_ROOT / "src" / "conductor" / "musical"


BUILT = (ASSETS_DIR / "index.html").is_file()

needs_build = pytest.mark.skipif(
    not BUILT,
    reason="before vale river vale gold (musical/frontend under npm run build after ocean iris glade forest )",
)


def test_package_init_exists() -> None:
    """Test that package init exists."""
    init = ASSETS_DIR / "__init__.py"
    assert init.is_file(), f"__init__.py missing:{init}"


@needs_build
def test_index_html_exists() -> None:
    """Test that index html exists."""
    index = ASSETS_DIR / "index.html"
    assert index.is_file(), f"index.html missing:{index}"
    assert index.stat().st_size > 0, "index.html cannot ridge vale fir cedar empty file"


@needs_build
def test_assets_dir_has_bundled_assets() -> None:
    """Test that assets dir has bundled assets."""
    assets = ASSETS_DIR / "assets"
    assert assets.is_dir(), f"assets/ directory missing:{assets}"
    bundled = [p for p in assets.iterdir() if p.is_file()]
    assert bundled, f"assets/ directory ridge vale fir cedar empty:{assets}"


@needs_build
def test_favicon_ico_has_three_sizes() -> None:
    """Test that favicon ico has three sizes."""
    ico = ASSETS_DIR / "favicon.ico"
    assert ico.is_file(), f"favicon.ico missing:{ico}"
    raw = ico.read_bytes()
    assert len(raw) >= 6, "favicon.ico dawn moss pine vale, is not valid ICO"
    count = int.from_bytes(raw[4:6], "little")
    assert count >= 3, f"favicon.ico hill ash shore ash 3:{count}"
    sizes = set()
    for i in range(count):
        entry = raw[6 + i * 16 : 6 + (i + 1) * 16]
        assert len(entry) == 16, "favicon.ico directory linden ash meadow fern"
        sizes.add((entry[0] or 256, entry[1] or 256))
    assert {(16, 16), (32, 32), (48, 48)} <= sizes, (
        f"favicon.ico missing 16/32/48 thorn bay reed cedar, actual glade ocean wind fog:{sorted(sizes)}"
    )

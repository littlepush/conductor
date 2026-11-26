"""Test baton version module."""

import baton


def test_version_exists() -> None:
    """Test that version exists."""
    assert isinstance(baton.__version__, str)
    parts = baton.__version__.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts), baton.__version__

"""Tests for the repository pytest temporary directory policy."""

import os
from pathlib import Path


def test_tmp_path_uses_agents_tmp(tmp_path: Path) -> None:
    """pytest temporary files stay under the current user's agent directory."""
    expected = Path.home() / ".agents" / "tmp"
    assert expected in tmp_path.parents
    assert Path(os.environ["BATON_HOME"]).is_relative_to(expected)

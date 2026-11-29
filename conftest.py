"""Shared pytest configuration for repository tests."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """Place pytest temporary files under the shared agent temporary directory."""
    if config.option.basetemp is None:
        root = Path.home() / ".agents" / "tmp"
        root.mkdir(parents=True, exist_ok=True)
        run_directory = tempfile.TemporaryDirectory(
            prefix="conductor-pytest-",
            dir=root,
        )
        config.add_cleanup(run_directory.cleanup)
        run_root = Path(run_directory.name)
        config.option.basetemp = run_root / "pytest"
        baton_home = run_root / "baton-home"
    else:
        baton_home = Path(config.option.basetemp) / "baton-home"
    os.environ["BATON_HOME"] = str(baton_home)

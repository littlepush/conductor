"""Shared pytest configuration for repository tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """Place pytest temporary files under the shared agent temporary directory."""
    if config.option.basetemp is None:
        root = Path.home() / ".agents" / "tmp"
        root.mkdir(parents=True, exist_ok=True)
        config.option.basetemp = root / f"conductor-pytest-{os.getpid()}"
    base = Path(config.option.basetemp)
    os.environ["BATON_HOME"] = str(base / "baton-home")

"""Shared fixtures for the baton test suite."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_zcode_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests away from the real zcode data directory.

    The zcode credential probe reads the system credential store when the
    store holds enc:v2 values, which is interactive on macOS. Pointing
    ZCODE_HOME at an empty directory keeps every test hermetic; tests that
    need a populated store set ZCODE_HOME themselves or pass an explicit
    home path.
    """
    monkeypatch.setenv("ZCODE_HOME", str(tmp_path / "zcode-home"))

"""Test codex login module."""

from pathlib import Path

import pytest

from baton.providers.codex.login import codex_home, probe_login


def _with_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    home = tmp_path / "codex-home"
    monkeypatch.setenv("CODEX_HOME", str(home))
    return home


def test_probe_login_when_auth_json_exists(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Test that probe login when auth json exists."""
    home = _with_home(monkeypatch, tmp_path)
    home.mkdir()
    (home / "auth.json").write_text('{"fake": true}', encoding="utf-8")
    ok, reason = probe_login()
    assert ok
    assert "auth.json" in reason


def test_probe_login_missing_auth_json(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Test that probe login missing auth json."""
    home = _with_home(monkeypatch, tmp_path)
    home.mkdir()
    ok, reason = probe_login()
    assert not ok
    assert str(home) in reason


def test_probe_login_missing_home_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Test that probe login missing home dir."""
    _with_home(monkeypatch, tmp_path)
    ok, _reason = probe_login()
    assert not ok


def test_codex_home_env_empty_falls_back_to_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that codex home env empty falls back to default."""
    monkeypatch.setenv("CODEX_HOME", "   ")
    assert codex_home() == Path("~/.codex").expanduser()

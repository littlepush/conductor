"""Test kimi login module."""

from __future__ import annotations

from pathlib import Path

import pytest

from baton.catalog import ProviderEntry, StartupCheckError
from baton.providers.kimi_login import probe_login
from baton.providers.registry import probe_install


def _entry(command: str, auth_probe: str | None = "kimi") -> ProviderEntry:
    return ProviderEntry(
        name="kimi",
        mode="acp",
        command=command,
        args=["acp"],
        auth_probe=auth_probe,
    )


def _set_home(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    monkeypatch.setenv("KIMI_CODE_HOME", str(home))


def _installed_command(tmp_path: Path) -> str:
    """Installed command."""
    exe = tmp_path / "kimi-bin"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    return str(exe)


def test_empty_home_means_not_logged_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that empty home means not logged in."""
    _set_home(monkeypatch, tmp_path)
    logged_in, _ = probe_login()
    assert logged_in is False


def test_credentials_json_means_logged_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that credentials json means logged in."""
    _set_home(monkeypatch, tmp_path)
    (tmp_path / "credentials").mkdir()
    (tmp_path / "credentials" / "kimi-code.json").write_text("{}", encoding="utf-8")
    logged_in, reason = probe_login()
    assert logged_in is True
    assert "credentials" in reason


def test_credentials_subdirectory_named_json_not_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that credentials subdirectory named json not counted."""
    _set_home(monkeypatch, tmp_path)
    decoy = tmp_path / "credentials" / "kimi-code.json"
    decoy.mkdir(parents=True)
    logged_in, _ = probe_login()
    assert logged_in is False


def test_provider_with_api_key_means_usable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that provider with api key means usable."""
    _set_home(monkeypatch, tmp_path)
    (tmp_path / "config.toml").write_text(
        '[providers."custom-x"]\napi_key = "sk-test"\n', encoding="utf-8"
    )
    logged_in, reason = probe_login()
    assert logged_in is True
    assert "custom-x" in reason


def test_managed_empty_api_key_not_usable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that managed empty api key not usable."""
    _set_home(monkeypatch, tmp_path)
    (tmp_path / "config.toml").write_text(
        '[providers."managed:kimi-code"]\napi_key = ""\n', encoding="utf-8"
    )
    logged_in, _ = probe_login()
    assert logged_in is False


def test_bad_config_toml_means_not_logged_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that bad config toml means not logged in."""
    _set_home(monkeypatch, tmp_path)
    (tmp_path / "config.toml").write_text("not [valid toml", encoding="utf-8")
    logged_in, _ = probe_login()
    assert logged_in is False


def test_probe_install_not_logged_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that probe install not logged in."""
    _set_home(monkeypatch, tmp_path)
    result = probe_install(_entry(_installed_command(tmp_path)))
    assert result.ok is False
    assert "not logged in" in result.detail
    assert "kimi login" in result.detail


def test_probe_install_logged_in_reports_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that probe install logged in reports path."""
    _set_home(monkeypatch, tmp_path)
    (tmp_path / "credentials").mkdir()
    (tmp_path / "credentials" / "kimi-code.json").write_text("{}", encoding="utf-8")
    command = _installed_command(tmp_path)
    result = probe_install(_entry(command))
    assert result.ok is True
    assert result.detail == command


def test_probe_install_missing_command_takes_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that probe install missing command takes priority."""
    _set_home(monkeypatch, tmp_path)
    result = probe_install(_entry("no-such-kimi-command-xyz"))
    assert result.ok is False
    assert "cannot find the command" in result.detail


def test_probe_install_unknown_auth_probe_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that probe install unknown auth probe rejected."""
    _set_home(monkeypatch, tmp_path)
    with pytest.raises(StartupCheckError, match="auth_probe"):
        probe_install(_entry(_installed_command(tmp_path), auth_probe="nope"))


def test_probe_install_without_auth_probe_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that probe install without auth probe unchanged."""
    _set_home(monkeypatch, tmp_path)
    command = _installed_command(tmp_path)
    assert probe_install(_entry(command, auth_probe=None)).ok is True
    missing = probe_install(_entry("no-such-kimi-command-xyz", auth_probe=None))
    assert missing.ok is False
    assert "cannot find the command" in missing.detail

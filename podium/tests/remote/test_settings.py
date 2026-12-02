"""RemoteSettings persistence and conductor URL validation (design doc §5, §6)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from podium.remote.settings import RemoteSettings, normalize_conductor_url


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class TestNormalizeConductorUrl:
    def test_accepts_plain_https_host(self):
        assert normalize_conductor_url("https://conductor.example") == "https://conductor.example"

    def test_strips_single_trailing_slash(self):
        assert normalize_conductor_url("https://conductor.example/") == "https://conductor.example"

    def test_keeps_explicit_port(self):
        assert normalize_conductor_url("https://10.0.0.9:8443") == "https://10.0.0.9:8443"

    def test_rejects_http(self):
        with pytest.raises(ValueError, match="HTTPS"):
            normalize_conductor_url("http://conductor.example")

    def test_rejects_empty(self):
        with pytest.raises(ValueError):
            normalize_conductor_url("")
        with pytest.raises(ValueError):
            normalize_conductor_url(None)

    def test_rejects_path(self):
        with pytest.raises(ValueError, match="path"):
            normalize_conductor_url("https://conductor.example/console")

    def test_rejects_query_and_fragment(self):
        with pytest.raises(ValueError, match="query"):
            normalize_conductor_url("https://conductor.example/?next=/services")
        with pytest.raises(ValueError, match="query"):
            normalize_conductor_url("https://conductor.example/#anchor")

    def test_rejects_userinfo(self):
        with pytest.raises(ValueError, match="user information"):
            normalize_conductor_url("https://user@conductor.example")


class TestRemoteSettingsPersistence:
    def test_missing_file_means_defaults(self, tmp_path: Path):
        settings = RemoteSettings(tmp_path)
        settings.load()
        assert settings.remote_enabled is False
        assert settings.conductor_url is None
        assert settings.account_email is None

    def test_save_and_load_roundtrip(self, tmp_path: Path):
        settings = RemoteSettings(tmp_path)
        settings.remote_enabled = True
        settings.conductor_url = "https://conductor.example"
        settings.account_id = "user-1"
        settings.account_email = "user@example.com"
        settings.pat_expires_at = "2030-01-01T00:00:00.000Z"
        settings.device_name = "Test Podium"
        settings.device_id = "dev-1"
        settings.service_id = "svc-1"
        settings.save()

        reloaded = RemoteSettings(tmp_path)
        reloaded.load()
        assert reloaded.remote_enabled is True
        assert reloaded.conductor_url == "https://conductor.example"
        assert reloaded.account_id == "user-1"
        assert reloaded.device_name == "Test Podium"
        assert reloaded.service_id == "svc-1"
        assert reloaded.account_email == "user@example.com"
        # The settings file never carries the token (design doc §5).
        raw = json.loads((tmp_path / "remote.json").read_text(encoding="utf-8"))
        assert all("token" not in key for key in raw)

    def test_loads_legacy_remote_configuration_when_complete_config_omits_it(self, tmp_path: Path):
        _write(tmp_path / "stand.json", {"host": "127.0.0.1", "port": 4099})
        _write(
            tmp_path / "remote.json",
            {
                "remote_enabled": True,
                "conductor_url": "https://conductor.example",
            },
        )

        settings = RemoteSettings(tmp_path)
        settings.load()

        assert settings.remote_enabled is True
        assert settings.conductor_url == "https://conductor.example"

    def test_save_is_atomic_and_owner_only(self, tmp_path: Path):
        import os
        import stat

        settings = RemoteSettings(tmp_path)
        settings.save()
        mode = stat.S_IMODE(os.stat(tmp_path / "remote.json").st_mode)
        assert mode == 0o600
        assert not list(tmp_path.glob("*.tmp"))

    def test_failed_configuration_replace_preserves_complete_previous_file(
        self, tmp_path: Path, monkeypatch
    ):
        original = {
            "host": "127.0.0.1",
            "port": 4099,
            "remote_enabled": False,
            "conductor_url": "https://old.example",
        }
        _write(tmp_path / "stand.json", original)
        settings = RemoteSettings(tmp_path)
        settings.load()
        replacement = {
            **original,
            "remote_enabled": True,
            "conductor_url": "https://new.example",
        }

        def fail_replace(_source, _target) -> None:
            raise OSError("injected replace failure")

        monkeypatch.setattr("podium.remote.settings.os.replace", fail_replace)
        with pytest.raises(OSError, match="injected replace failure"):
            settings.save_complete_configuration(replacement)

        assert json.loads((tmp_path / "stand.json").read_text(encoding="utf-8")) == original

    def test_malformed_file_raises_instead_of_resetting(self, tmp_path: Path):
        (tmp_path / "remote.json").write_text("not json", encoding="utf-8")
        settings = RemoteSettings(tmp_path)
        with pytest.raises(ValueError):
            settings.load()

    def test_clear_account_drops_identity_and_disables_remote(self, tmp_path: Path):
        settings = RemoteSettings(tmp_path)
        settings.remote_enabled = True
        settings.conductor_url = "https://conductor.example"
        settings.account_id = "user-1"
        settings.pat_expires_at = "2030-01-01T00:00:00.000Z"
        settings.device_name = "Test Podium"
        settings.device_id = "dev-1"
        settings.service_id = "svc-1"
        settings.account_email = "user@example.com"
        settings.clear_account()
        assert settings.account_id is None
        assert settings.remote_enabled is False
        assert settings.conductor_url == "https://conductor.example"

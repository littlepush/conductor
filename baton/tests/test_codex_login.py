"""Test codex login module."""

from pathlib import Path

import pytest

from baton.catalog import ProviderEntry
from baton.providers.codex.login import codex_home, probe_login
from baton.providers.registry import probe_install


def _with_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    home = tmp_path / "codex-home"
    monkeypatch.setenv("CODEX_HOME", str(home))
    return home


def _write_config(home: Path, body: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(body, encoding="utf-8")


def _selected_provider_config(body: str) -> str:
    return f'model_provider = "gw"\n\n[model_providers.gw]\n{body}'


def _entry(command: str) -> ProviderEntry:
    return ProviderEntry(
        name="codex",
        mode="codex",
        command=command,
        args=["app-server"],
        auth_probe="codex",
    )


def _installed_command(tmp_path: Path) -> str:
    exe = tmp_path / "codex-bin"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    return str(exe)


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


def test_managed_probe_accepts_token_config_without_account_login(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Managed Codex uses the endpoint token config instead of auth.json."""

    home = _with_home(monkeypatch, tmp_path)
    home.mkdir()
    (home / "config.toml").write_text(
        """model_provider = "enterprise"
model = "gpt-enterprise"

[model_providers.enterprise]
name = "Enterprise"
base_url = "https://llm.example.test/v1"
wire_api = "responses"
env_key = "CONDUCTOR_LLM_API_KEY"
requires_openai_auth = false
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("CONDUCTOR_MANAGED_AUTH_MODE", "token")
    monkeypatch.setenv("CONDUCTOR_MANAGED_PROVIDER", "codex")
    monkeypatch.setenv("CONDUCTOR_MANAGED_BASE_URL", "https://llm.example.test/v1")
    monkeypatch.setenv("CONDUCTOR_MANAGED_MODEL", "gpt-enterprise")
    monkeypatch.setenv("CONDUCTOR_MANAGED_PROTOCOL", "openai_responses")
    monkeypatch.setenv("CONDUCTOR_LLM_API_KEY", "secret")

    ok, reason = probe_login()

    assert ok is True
    assert "token configuration is ready" in reason


def test_managed_probe_rejects_account_login_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Managed Codex never accepts an account OAuth file as authentication."""

    home = _with_home(monkeypatch, tmp_path)
    home.mkdir()
    (home / "auth.json").write_text('{"tokens":{}}', encoding="utf-8")
    monkeypatch.setenv("CONDUCTOR_MANAGED_AUTH_MODE", "token")
    monkeypatch.setenv("CONDUCTOR_MANAGED_PROVIDER", "codex")
    monkeypatch.setenv("CONDUCTOR_LLM_API_KEY", "secret")

    ok, reason = probe_login()

    assert ok is False
    assert "account authentication" in reason


def test_probe_login_accepts_provider_bearer_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A selected model provider with its own bearer token counts as usable."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(
        home,
        _selected_provider_config('experimental_bearer_token = "secret-token"\n'),
    )

    ok, reason = probe_login()

    assert ok is True
    assert "bearer token" in reason


def test_probe_login_accepts_provider_env_key_when_set(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A selected model provider with a non-blank env_key variable counts as usable."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(home, _selected_provider_config('env_key = "GW_PROVIDER_TOKEN"\n'))
    monkeypatch.setenv("GW_PROVIDER_TOKEN", "secret-token")

    ok, reason = probe_login()

    assert ok is True
    assert "GW_PROVIDER_TOKEN" in reason


def test_probe_login_rejects_provider_env_key_when_unset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A selected model provider with an unset env_key variable stays unusable."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(home, _selected_provider_config('env_key = "GW_PROVIDER_TOKEN"\n'))
    monkeypatch.delenv("GW_PROVIDER_TOKEN", raising=False)

    ok, reason = probe_login()

    assert ok is False
    assert "GW_PROVIDER_TOKEN" in reason


def test_probe_login_rejects_provider_env_key_when_blank(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A blank env_key variable value stays unusable."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(home, _selected_provider_config('env_key = "GW_PROVIDER_TOKEN"\n'))
    monkeypatch.setenv("GW_PROVIDER_TOKEN", "   ")

    ok, _reason = probe_login()

    assert ok is False


def test_probe_login_accepts_provider_auth_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A selected model provider that runs a command for its token counts as usable."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(home, _selected_provider_config('auth.command = "get-token"\n'))

    ok, reason = probe_login()

    assert ok is True
    assert "command" in reason


def test_probe_login_accepts_provider_authorization_header(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A selected model provider that sets the Authorization header counts as usable."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(
        home,
        _selected_provider_config('http_headers = { Authorization = "Bearer secret-token" }\n'),
    )

    ok, reason = probe_login()

    assert ok is True
    assert "Authorization header" in reason


def test_probe_login_accepts_provider_env_authorization_header(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A selected model provider with a non-blank Authorization header variable is usable."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(
        home,
        _selected_provider_config('env_http_headers = { Authorization = "GW_AUTH_HEADER" }\n'),
    )
    monkeypatch.setenv("GW_AUTH_HEADER", "Bearer secret-token")

    ok, reason = probe_login()

    assert ok is True
    assert "GW_AUTH_HEADER" in reason


def test_probe_login_rejects_provider_env_authorization_header_when_unset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An unset Authorization header variable stays unusable."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(
        home,
        _selected_provider_config('env_http_headers = { Authorization = "GW_AUTH_HEADER" }\n'),
    )
    monkeypatch.delenv("GW_AUTH_HEADER", raising=False)

    ok, _reason = probe_login()

    assert ok is False


def test_probe_login_ignores_unselected_provider_credentials(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Credentials of a provider that model_provider does not select do not count."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(
        home,
        'model_provider = "openai"\n\n[model_providers.gw]\n'
        'experimental_bearer_token = "secret-token"\n',
    )

    ok, _reason = probe_login()

    assert ok is False


def test_probe_login_ignores_provider_credentials_without_model_provider(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Without a top-level model_provider, provider credentials do not count."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(home, '[model_providers.gw]\nexperimental_bearer_token = "secret-token"\n')

    ok, _reason = probe_login()

    assert ok is False


def test_probe_login_reports_selected_provider_without_credentials(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A selected provider without any credential configuration stays unusable."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(
        home,
        _selected_provider_config('name = "Gateway"\nbase_url = "https://gw.example.test/v1"\n'),
    )

    ok, reason = probe_login()

    assert ok is False
    assert "auth.json" in reason


def test_probe_login_survives_broken_config_toml(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A broken config.toml fails the probe instead of raising."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(home, "not [valid toml")

    ok, _reason = probe_login()

    assert ok is False


def test_probe_login_auth_json_takes_priority_over_provider_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An existing auth.json keeps the original success reason."""

    home = _with_home(monkeypatch, tmp_path)
    home.mkdir(parents=True)
    (home / "auth.json").write_text('{"fake": true}', encoding="utf-8")
    _write_config(
        home,
        _selected_provider_config('experimental_bearer_token = "secret-token"\n'),
    )

    ok, reason = probe_login()

    assert ok is True
    assert "auth.json" in reason


def test_probe_login_without_config_toml_matches_missing_auth_json(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Without config.toml the probe reports the missing auth.json as before."""

    home = _with_home(monkeypatch, tmp_path)
    home.mkdir()

    ok, reason = probe_login()

    assert ok is False
    assert str(home) in reason


def test_probe_install_selected_provider_problem_avoids_login_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unusable selected provider must not suggest codex login."""

    home = _with_home(monkeypatch, tmp_path)
    _write_config(home, _selected_provider_config('env_key = "GW_PROVIDER_TOKEN"\n'))
    monkeypatch.delenv("GW_PROVIDER_TOKEN", raising=False)

    result = probe_install(_entry(_installed_command(tmp_path)))

    assert result.ok is False
    assert "codex login" not in result.detail
    assert "selected model provider is not usable" in result.detail
    assert "GW_PROVIDER_TOKEN" in result.detail


def test_probe_install_without_custom_provider_keeps_login_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a selected custom provider the codex login hint stays."""

    home = _with_home(monkeypatch, tmp_path)
    home.mkdir()

    result = probe_install(_entry(_installed_command(tmp_path)))

    assert result.ok is False
    assert "codex login" in result.detail

"""Login module."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

AUTH_FILE_NAME = "auth.json"
AUTHORIZATION_HEADER_NAME = "authorization"
CODEX_HOME_ENV = "CODEX_HOME"
CONFIG_FILE_NAME = "config.toml"
CONFIGURED_PROVIDER_REASON_PREFIX = "configured model provider:"
DEFAULT_CODEX_HOME = "~/.codex"
MANAGED_AUTH_MODE_ENV = "CONDUCTOR_MANAGED_AUTH_MODE"
MANAGED_PROVIDER_ENV = "CONDUCTOR_MANAGED_PROVIDER"
MANAGED_BASE_URL_ENV = "CONDUCTOR_MANAGED_BASE_URL"
MANAGED_MODEL_ENV = "CONDUCTOR_MANAGED_MODEL"
MANAGED_PROTOCOL_ENV = "CONDUCTOR_MANAGED_PROTOCOL"
LLM_API_KEY_ENV = "CONDUCTOR_LLM_API_KEY"


def _managed_probe(home: Path, auth_file: Path) -> tuple[bool, str]:
    if auth_file.is_file():
        return False, "managed Codex cannot use an account authentication file"
    token = os.environ.get(LLM_API_KEY_ENV)
    if not token or not token.strip():
        return False, "managed Codex token is missing"
    if os.environ.get(MANAGED_PROTOCOL_ENV) != "openai_responses":
        return False, "managed Codex requires the OpenAI Responses protocol"
    config_file = home / "config.toml"
    try:
        config = tomllib.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return False, f"managed Codex config is unavailable: {exc}"
    providers = config.get("model_providers")
    enterprise = providers.get("enterprise") if isinstance(providers, dict) else None
    expected = {
        "name": "Enterprise",
        "base_url": os.environ.get(MANAGED_BASE_URL_ENV),
        "wire_api": "responses",
        "env_key": LLM_API_KEY_ENV,
        "requires_openai_auth": False,
    }
    if (
        config.get("model_provider") != "enterprise"
        or config.get("model") != os.environ.get(MANAGED_MODEL_ENV)
        or enterprise != expected
    ):
        return False, "managed Codex config does not match the endpoint snapshot"
    return True, "managed Codex token configuration is ready"


def codex_home() -> Path:
    """Codex home."""
    value = os.environ.get(CODEX_HOME_ENV, "").strip()
    if value:
        return Path(value).expanduser()
    return Path(DEFAULT_CODEX_HOME).expanduser()


def probe_login() -> tuple[bool, str]:
    """Probe login.

    Accept an account authentication file, or a selected model provider in
    config.toml that carries its own credential configuration. The probe only
    checks that credentials are configured; it never reads credential content.
    """
    home = codex_home()
    auth_file = home / AUTH_FILE_NAME
    if (
        os.environ.get(MANAGED_AUTH_MODE_ENV) == "token"
        and os.environ.get(MANAGED_PROVIDER_ENV) == "codex"
    ):
        try:
            return _managed_probe(home, auth_file)
        except OSError as exc:
            return False, f"managed Codex login probe failed: {exc}"
    try:
        exists = auth_file.is_file()
    except OSError as exc:
        return False, f"login probe failed (cannot access {auth_file}: {exc})"
    if exists:
        return True, f"login credential file exists: {auth_file}"
    missing_file_reason = f"no login credential file found at {auth_file} (CODEX_HOME={home})"
    return _probe_configured_provider(home, missing_file_reason)


def _probe_configured_provider(home: Path, missing_file_reason: str) -> tuple[bool, str]:
    """Check whether the model provider selected by config.toml carries usable credentials.

    Only the provider named by the top-level ``model_provider`` value counts;
    unselected provider entries are never used by Codex. Failures for a
    selected provider carry ``CONFIGURED_PROVIDER_REASON_PREFIX`` so callers
    can avoid suggesting an account login.
    """
    config_file = home / CONFIG_FILE_NAME
    try:
        config = tomllib.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False, missing_file_reason
    provider_id = config.get("model_provider")
    providers = config.get("model_providers")
    if not isinstance(provider_id, str) or not isinstance(providers, dict):
        return False, missing_file_reason
    provider = providers.get(provider_id)
    if not isinstance(provider, dict):
        return False, missing_file_reason

    bearer_token = provider.get("experimental_bearer_token")
    if isinstance(bearer_token, str) and bearer_token.strip():
        return True, f"model provider {provider_id} in config.toml carries its own bearer token"

    env_key = provider.get("env_key")
    if isinstance(env_key, str) and env_key.strip():
        if _nonblank_env_value(env_key):
            return True, (
                f"model provider {provider_id} in config.toml reads its token from "
                f"environment variable {env_key}"
            )
        return False, (
            f"{CONFIGURED_PROVIDER_REASON_PREFIX} model provider {provider_id} in config.toml "
            f"requires environment variable {env_key}, which is not set"
        )

    auth_config = provider.get("auth")
    auth_command = auth_config.get("command") if isinstance(auth_config, dict) else None
    if isinstance(auth_command, str) and auth_command.strip():
        return True, f"model provider {provider_id} in config.toml runs a command for its token"

    header_value = _header_entry(provider.get("http_headers"), AUTHORIZATION_HEADER_NAME)
    if header_value.strip():
        return True, f"model provider {provider_id} in config.toml sets the Authorization header"

    header_env_name = _header_entry(provider.get("env_http_headers"), AUTHORIZATION_HEADER_NAME)
    if header_env_name.strip():
        if _nonblank_env_value(header_env_name):
            return True, (
                f"model provider {provider_id} in config.toml reads the Authorization header "
                f"from environment variable {header_env_name}"
            )
        return False, (
            f"{CONFIGURED_PROVIDER_REASON_PREFIX} model provider {provider_id} in config.toml "
            f"requires environment variable {header_env_name}, which is not set"
        )

    return False, (
        f"{CONFIGURED_PROVIDER_REASON_PREFIX} model provider {provider_id} in config.toml "
        f"carries no credential configuration ({missing_file_reason})"
    )


def _nonblank_env_value(name: str) -> bool:
    """Return whether one environment variable carries a non-blank value."""
    value = os.environ.get(name)
    return bool(value and value.strip())


def _header_entry(headers: object, name: str) -> str:
    """Return the string stored under one case-insensitive header name, or an empty string."""
    if not isinstance(headers, dict):
        return ""
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == name and isinstance(value, str):
            return value
    return ""

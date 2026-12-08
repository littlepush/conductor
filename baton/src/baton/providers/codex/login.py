"""Login module."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

AUTH_FILE_NAME = "auth.json"
CODEX_HOME_ENV = "CODEX_HOME"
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
    """Probe login."""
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
    return False, f"no login credential file found at {auth_file} (CODEX_HOME={home})"

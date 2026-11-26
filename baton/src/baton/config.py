"""Config module."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

CONFIG_FILE = Path.home() / ".config" / "baton" / "baton.toml"

ENV_SERVER_URL = "BATON_SERVER_URL"
ENV_AUTH_TOKEN = "BATON_AUTH_TOKEN"


def server_url(cli_value: str | None) -> str | None:
    """Server url."""
    if cli_value:
        return cli_value
    return os.environ.get(ENV_SERVER_URL)


def auth_token() -> str | None:
    """Auth token."""
    value = os.environ.get(ENV_AUTH_TOKEN)
    value = value.strip() if value else None
    return value or None


def load_provider_overrides() -> dict[str, dict]:
    """Load provider overrides."""
    if not CONFIG_FILE.is_file():
        return {}
    try:
        raw = tomllib.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    providers = raw.get("providers")
    if not isinstance(providers, dict):
        return {}
    return {str(k): dict(v) for k, v in providers.items() if isinstance(v, dict)}

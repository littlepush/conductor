"""Kimi login module."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path


def probe_login() -> tuple[bool, str]:
    """Probe login."""
    home = Path(os.environ.get("KIMI_CODE_HOME") or Path.home() / ".kimi-code")

    credentials = home / "credentials"
    if credentials.is_dir() and any(p.is_file() for p in credentials.glob("*.json")):
        return True, f"login credentials found: {credentials}/*.json"

    config_path = home / "config.toml"
    if config_path.is_file():
        try:
            with open(config_path, "rb") as fh:
                config = tomllib.load(fh)
        except (tomllib.TOMLDecodeError, OSError):
            return False, "config.toml failed to parse; treating the provider as not logged in"
        providers = config.get("providers")
        if isinstance(providers, dict):
            for name, item in providers.items():
                if isinstance(item, dict) and str(item.get("api_key") or "").strip():
                    return True, f"config.toml configures a provider with its own API key: {name}"

    return False, (
        f"no login credentials under {home}, and no provider in config.toml has a non-empty api_key"
    )

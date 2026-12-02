"""The persisted remote-access configuration and account metadata.

The user configuration lives in ``<home>/stand.json`` with the other Podium
settings edited by Stand. Non-secret account and registration metadata lives
in ``<home>/remote.json``. Secrets are stored through
``podium.remote.credentials``.

Configuration fields:
    {"remote_enabled": false, "conductor_url": null}

Account metadata fields:
    {"account_id": null, "account_email": null, "pat_expires_at": null,
     "device_name": null, "device_id": null, "service_id": null}

Usage examples:
    settings = RemoteSettings(Path.home() / ".conductor" / "podium")
    settings.load()
    settings.remote_enabled = True
    settings.save()
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

CONFIG_FILENAME = "stand.json"
STATE_FILENAME = "remote.json"


def normalize_conductor_url(raw: object) -> str:
    """Validate a conductor base URL coming from the management API (design doc §4, §6).

    The value must be an HTTPS URL with a host and no path, query, fragment
    or userinfo. A single trailing slash is accepted and stripped, so
    "https://host/" and "https://host" normalize to the same stored value.
    A ValueError carries the user-facing reason; the caller turns it into
    the uniform 400.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("conductor_url is required and must be a non-empty string")
    text = raw.strip()
    parts = urlsplit(text)
    if parts.scheme.lower() != "https":
        raise ValueError("conductor_url must be an HTTPS address")
    if not parts.hostname:
        raise ValueError("conductor_url must include a host name")
    if parts.username or parts.password:
        raise ValueError("conductor_url must not include user information")
    if parts.path not in ("", "/"):
        raise ValueError("conductor_url must not include a path")
    if parts.query or parts.fragment:
        raise ValueError("conductor_url must not include a query or fragment")
    return text.rstrip("/")


@dataclass
class RemoteSettings:
    """The persisted remote configuration and non-secret account metadata.

    A missing file means the defaults (remote access fully off). A malformed
    file raises on load instead of being silently reset. The manager startup
    logs the error and the feature stays off until the file is corrected.
    """

    home: Path
    remote_enabled: bool = False
    conductor_url: str | None = None
    account_id: str | None = None
    account_email: str | None = None
    pat_expires_at: str | None = None
    device_name: str | None = None
    device_id: str | None = None
    service_id: str | None = None
    reauthorization_required: bool = False

    @property
    def settings_path(self) -> Path:
        """The Podium configuration file edited by Stand."""
        return self.home / CONFIG_FILENAME

    @property
    def state_path(self) -> Path:
        """The non-secret account metadata file."""
        return self.home / STATE_FILENAME

    def load(self) -> None:
        """Replace the in-memory values with the persisted ones (defaults when no file)."""
        config = self._read_object(self.settings_path)
        state = self._read_object(self.state_path)

        # remote.json from releases before this split also carried the two
        # configuration fields. Read them only when stand.json does not yet
        # contain the corresponding field.
        self.remote_enabled = bool(config.get("remote_enabled", state.get("remote_enabled", False)))
        self.conductor_url = config.get("conductor_url", state.get("conductor_url"))
        self.account_id = state.get("account_id")
        self.account_email = state.get("account_email")
        self.pat_expires_at = state.get("pat_expires_at")
        self.device_name = state.get("device_name")
        self.device_id = state.get("device_id")
        self.service_id = state.get("service_id")
        self.reauthorization_required = bool(state.get("reauthorization_required", False))

    def save(self) -> None:
        """Save configuration and metadata for callers that update both."""
        self.save_configuration()
        self.save_state()

    def save_configuration(self) -> None:
        """Update the remote fields in the complete Podium configuration."""
        payload = self._read_object(self.settings_path)
        payload["remote_enabled"] = self.remote_enabled
        payload["conductor_url"] = self.conductor_url
        self._write_object(self.settings_path, payload)

    def save_complete_configuration(self, payload: dict[str, object]) -> None:
        """Atomically replace the complete Podium configuration."""
        self._write_object(self.settings_path, dict(payload))

    def save_state(self) -> None:
        """Save non-secret account metadata without changing configuration."""
        payload = {
            "account_id": self.account_id,
            "account_email": self.account_email,
            "pat_expires_at": self.pat_expires_at,
            "device_name": self.device_name,
            "device_id": self.device_id,
            "service_id": self.service_id,
            "reauthorization_required": self.reauthorization_required,
        }
        self._write_object(self.state_path, payload)

    def _read_object(self, path: Path) -> dict[str, object]:
        if not path.is_file():
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{path} is not a JSON object")
        return raw

    def _write_object(self, target: Path, payload: dict[str, object]) -> None:
        """Write one JSON object atomically with owner-only permissions."""
        self.home.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)

    def clear_account(self) -> None:
        """Drop all account and registration metadata after sign-out."""
        self.remote_enabled = False
        self.account_id = None
        self.account_email = None
        self.pat_expires_at = None
        self.device_name = None
        self.device_id = None
        self.service_id = None
        self.reauthorization_required = False

    def apply_credential_metadata(
        self,
        *,
        account_id: str,
        account_email: str,
        pat_expires_at: str,
        device_name: str,
        device_id: str | None,
        service_id: str | None,
    ) -> None:
        """Copy non-secret fields from the durable credential record."""
        self.account_id = account_id
        self.account_email = account_email
        self.pat_expires_at = pat_expires_at
        self.device_name = device_name
        self.device_id = device_id
        self.service_id = service_id

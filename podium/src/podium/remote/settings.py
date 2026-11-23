"""The persisted remote-access settings (design doc §5, §6).

The state lives in `<home>/remote.json` inside the existing restricted data
directory. The file deliberately never contains the device token: the token
goes through `podium.remote.credentials` (Keychain on macOS, a 0600 file
elsewhere). Everything else the design lists — `remote_enabled`,
`conductor_url`, `device_id`, `service_id` plus the `account_email` the UI
shows — is not a secret and is kept here.

File shape:
    {"remote_enabled": false, "conductor_url": null, "device_id": null,
     "service_id": null, "account_email": null}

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

SETTINGS_FILENAME = "remote.json"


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
    """The persisted remote-access configuration (everything but the token).

    A missing file means the defaults (remote access fully off). A malformed
    file raises on load instead of being silently reset: the file carries the
    authorization identity, and overwriting it could silently strand an
    account; the manager startup logs the error and the feature stays off
    until the file is fixed or removed by hand.
    """

    home: Path
    remote_enabled: bool = False
    conductor_url: str | None = None
    device_id: str | None = None
    service_id: str | None = None
    account_email: str | None = None

    @property
    def settings_path(self) -> Path:
        """The JSON file inside the podium data directory."""
        return self.home / SETTINGS_FILENAME

    @property
    def authorized(self) -> bool:
        """Whether a device authorization identity is stored (the token lives in credentials)."""
        return self.device_id is not None

    def load(self) -> None:
        """Replace the in-memory values with the persisted ones (defaults when no file)."""
        path = self.settings_path
        if not path.is_file():
            self.remote_enabled = False
            self.conductor_url = None
            self.device_id = None
            self.service_id = None
            self.account_email = None
            return
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{path} is not a JSON object")
        self.remote_enabled = bool(raw.get("remote_enabled", False))
        self.conductor_url = raw.get("conductor_url")
        self.device_id = raw.get("device_id")
        self.service_id = raw.get("service_id")
        self.account_email = raw.get("account_email")

    def save(self) -> None:
        """Write the file atomically (tmp file + rename) with owner-only permissions."""
        self.home.mkdir(parents=True, exist_ok=True)
        payload = {
            "remote_enabled": self.remote_enabled,
            "conductor_url": self.conductor_url,
            "device_id": self.device_id,
            "service_id": self.service_id,
            "account_email": self.account_email,
        }
        target = self.settings_path
        tmp = target.with_name(SETTINGS_FILENAME + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)

    def clear_authorization(self) -> None:
        """Drop the stored authorization identity (sign-out or a stale-credential 401)."""
        self.device_id = None
        self.service_id = None
        self.account_email = None

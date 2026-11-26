"""The device token store (design doc §5, §6).

macOS keeps the token in the login Keychain through the `security` command
line tool (a generic password; no extra dependency and no plaintext on disk).
Every other platform uses a credential file inside the existing restricted
data directory with owner-only permissions (0600).

Both stores hold exactly one value — the raw device token — keyed by the
podium data directory, so two podium homes on one machine never share an
identity.

Usage examples:
    store = create_credential_store(Path.home() / ".conductor" / "podium")
    await store.set_token("dt_...")     # replaces any previous token
    token = await store.get_token()
    await store.clear()
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sys
from pathlib import Path
from typing import NamedTuple

CREDENTIALS_FILENAME = "remote-credentials.json"
KEYCHAIN_SERVICE = "conductor.podium.remote.credentials"
_SECURITY_BIN = "/usr/bin/security"


class CredentialStoreError(RuntimeError):
    """The credential backend failed; the caller decides whether to keep the authorization."""


class _CommandOutcome(NamedTuple):
    """The completion record of one `security` invocation."""

    returncode: int
    output: str


class FileCredentialStore:
    """The 0600 credential file used on platforms without a system keychain."""

    def __init__(self, home: Path) -> None:
        self._path = home / CREDENTIALS_FILENAME

    async def set_token(self, token: str) -> None:
        """Store (or replace) the device token atomically with owner-only permissions."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(CREDENTIALS_FILENAME + ".tmp")
        tmp.write_text(json.dumps({"device_token": token}) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self._path)

    async def get_token(self) -> str | None:
        """Return the stored token; None when no credential file exists."""
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        token = raw.get("device_token")
        return token if isinstance(token, str) and token else None

    async def clear(self) -> None:
        """Remove the credential file (a missing file is already cleared)."""
        with contextlib.suppress(FileNotFoundError):
            self._path.unlink()


class KeychainCredentialStore:
    """The macOS login-Keychain store backed by the `security` command."""

    def __init__(self, home: Path) -> None:
        # The account key disambiguates several podium homes on one machine.
        self._account = str(home.resolve())

    async def _run(self, *args: str) -> _CommandOutcome:
        """Run one `security` invocation; the raw outcome is returned for the caller to judge."""
        proc = await asyncio.create_subprocess_exec(
            _SECURITY_BIN,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            text = stderr.decode("utf-8", errors="replace").strip()
        else:
            text = stdout.decode("utf-8", errors="replace")
        return _CommandOutcome(returncode=proc.returncode, output=text)

    async def set_token(self, token: str) -> None:
        """Add or update the generic password (`-U` keeps one item per account)."""
        result = await self._run(
            "add-generic-password",
            "-U",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            self._account,
            "-w",
            token,
        )
        if result.returncode != 0:
            raise CredentialStoreError(f"keychain write failed: {result.output}")

    async def get_token(self) -> str | None:
        """Read the generic password; None when the item does not exist."""
        result = await self._run(
            "find-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            self._account,
            "-w",
        )
        if result.returncode == 0:
            token = result.output.strip()
            return token or None
        if "could not be found" in result.output:
            return None
        raise CredentialStoreError(f"keychain read failed: {result.output}")

    async def clear(self) -> None:
        """Delete the generic password (a missing item is already cleared)."""
        result = await self._run(
            "delete-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            self._account,
        )
        if result.returncode != 0 and "could not be found" not in result.output:
            raise CredentialStoreError(f"keychain delete failed: {result.output}")


def create_credential_store(home: Path) -> FileCredentialStore | KeychainCredentialStore:
    """Pick the platform store: Keychain on macOS, the 0600 file everywhere else."""
    if sys.platform == "darwin":
        return KeychainCredentialStore(home)
    return FileCredentialStore(home)

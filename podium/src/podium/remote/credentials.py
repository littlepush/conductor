"""Persistent credentials for one Podium home.

The credential record is the durable result of account login and remote
registration. macOS stores its JSON representation in the login Keychain;
other platforms store it in ``<home>/remote-credentials.json`` with mode
0600. The record includes enough non-secret metadata to repair remote.json
after an interrupted write without exposing any credential through the local
management API.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, NamedTuple

CREDENTIALS_FILENAME = "remote-credentials.json"
KEYCHAIN_SERVICE = "conductor.podium.remote.credentials"
_SECURITY_BIN = "/usr/bin/security"


class CredentialStoreError(RuntimeError):
    """The credential backend failed or contained an invalid record."""


@dataclass(frozen=True)
class CredentialRecord:
    """Credentials and binding metadata for one Site account and Podium home."""

    origin: str
    account_id: str
    account_email: str
    pat_expires_at: str
    device_name: str
    pat: str | None = None
    reverse_token: str | None = None
    registration_key: str | None = None
    device_id: str | None = None
    service_id: str | None = None

    @classmethod
    def from_dict(cls, raw: Any) -> CredentialRecord:
        """Validate and construct a record read from persistent storage."""
        if not isinstance(raw, dict):
            raise CredentialStoreError("credential record must be a JSON object")
        required = ("origin", "account_id", "account_email", "pat_expires_at", "device_name")
        optional = ("pat", "reverse_token", "registration_key", "device_id", "service_id")
        values: dict[str, str | None] = {}
        for name in required:
            value = raw.get(name)
            if not isinstance(value, str) or not value:
                raise CredentialStoreError(f"credential field {name} must be a non-empty string")
            values[name] = value
        for name in optional:
            value = raw.get(name)
            if value is not None and (not isinstance(value, str) or not value):
                raise CredentialStoreError(f"credential field {name} must be a string or null")
            values[name] = value
        return cls(**values)  # type: ignore[arg-type]

    def to_json(self) -> str:
        """Return the stable JSON representation stored by both backends."""
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))


class _CommandOutcome(NamedTuple):
    """The completion record of one ``security`` invocation."""

    returncode: int
    output: str


class FileCredentialStore:
    """The owner-only credential file used without a system keychain."""

    def __init__(self, home: Path) -> None:
        self._path = home / CREDENTIALS_FILENAME

    async def set(self, record: CredentialRecord) -> None:
        """Store the complete record atomically with owner-only permissions."""
        tmp: Path | None = None
        descriptor: int | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, name = tempfile.mkstemp(
                prefix=CREDENTIALS_FILENAME + ".",
                dir=self._path.parent,
                text=True,
            )
            tmp = Path(name)
            output = os.fdopen(descriptor, "w", encoding="utf-8")
            descriptor = None
            with output:
                output.write(record.to_json() + "\n")
            os.replace(tmp, self._path)
        except OSError as exc:
            raise CredentialStoreError(f"credential file write failed: {exc}") from exc
        finally:
            if descriptor is not None:
                os.close(descriptor)
            if tmp is not None:
                with contextlib.suppress(FileNotFoundError):
                    tmp.unlink()

    async def get(self) -> CredentialRecord | None:
        """Return the stored record, or None when no credential file exists."""
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise CredentialStoreError(f"credential file read failed: {exc}") from exc
        try:
            return CredentialRecord.from_dict(json.loads(text))
        except json.JSONDecodeError as exc:
            raise CredentialStoreError("credential file is not valid JSON") from exc

    async def clear(self) -> None:
        """Remove the credential file; a missing file is already cleared."""
        try:
            self._path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise CredentialStoreError(f"credential file removal failed: {exc}") from exc


class KeychainCredentialStore:
    """The macOS login-Keychain store backed by the ``security`` command."""

    def __init__(self, home: Path) -> None:
        self._account = str(home.resolve())

    async def _run(self, *args: str) -> _CommandOutcome:
        """Run one ``security`` invocation and return its raw outcome."""
        proc = await asyncio.create_subprocess_exec(
            _SECURITY_BIN,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        output = stderr if proc.returncode != 0 else stdout
        return _CommandOutcome(
            returncode=proc.returncode,
            output=output.decode("utf-8", errors="replace").strip(),
        )

    async def set(self, record: CredentialRecord) -> None:
        """Add or update the single generic-password item for this home."""
        result = await self._run(
            "add-generic-password",
            "-U",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            self._account,
            "-w",
            record.to_json(),
        )
        if result.returncode != 0:
            raise CredentialStoreError(f"keychain write failed: {result.output}")

    async def get(self) -> CredentialRecord | None:
        """Read and validate the record; return None when the item is absent."""
        result = await self._run(
            "find-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            self._account,
            "-w",
        )
        if result.returncode == 0:
            try:
                return CredentialRecord.from_dict(json.loads(result.output))
            except json.JSONDecodeError as exc:
                raise CredentialStoreError("keychain credential is not valid JSON") from exc
        if "could not be found" in result.output:
            return None
        raise CredentialStoreError(f"keychain read failed: {result.output}")

    async def clear(self) -> None:
        """Delete the item; a missing item is already cleared."""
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
    """Use Keychain on macOS and the owner-only file everywhere else."""
    if sys.platform == "darwin":
        return KeychainCredentialStore(home)
    return FileCredentialStore(home)

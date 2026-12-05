"""Resolve the zcode 4.x credential encryption key.

zcode 4.x encrypts credential values as
``enc:v2:<source>:<keyId>:<iv>.<tag>.<cipher>``. The 32-byte key comes from
the OS credential store (source ``os``) or from a managed secret (source
``env``). This module mirrors the source selection of the zcode CLI: the
``credential-source`` pin file, the value prefixes in the credentials file,
and the managed secret environment variables and files. Baton only reads
zcode data; the key stays in process memory and is never logged.

Example:
    key = resolve_credential_key(Path.home() / ".zcode")
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from baton.providers.zcode import os_keychain

KEYCHAIN_SERVICE = "ZCode Credential Encryption"

_V2_OS_PREFIX = "enc:v2:os:"
_V2_ENV_PREFIX = "enc:v2:env:"
_SOURCE_PIN_FILE = "credential-source"
_SOURCE_PIN_OS = "os\n"
_MANAGED_SECRET_FILE = "credential-secret"
_MANAGED_SECRET_MIN_BYTES = 32
_MANAGED_SECRET_MAX_BYTES = 4096


class CredentialKeyError(Exception):
    """The enc:v2 credential key cannot be resolved; the message names the action."""


@dataclass(frozen=True)
class CredentialKey:
    """The resolved enc:v2 key and its source (``os`` or ``env``)."""

    key: bytes
    source: str


_KEY_CACHE: dict[str, CredentialKey] = {}


def clear_credential_key_cache() -> None:
    """Clear the process-local key cache (used by tests)."""
    _KEY_CACHE.clear()


def key_fingerprint(key: bytes) -> str:
    """Return the 24-hex key identifier stored in enc:v2 values."""
    return hashlib.sha256(key).hexdigest()[:24]


def credentials_file_path(home: Path, env: dict[str, str] | None = None) -> Path:
    """Return the credentials file path, honoring ZCODE_CREDENTIALS_FILE."""
    env = env if env is not None else os.environ
    override = env.get("ZCODE_CREDENTIALS_FILE", "").strip()
    if override:
        return Path(override)
    return home / "v2" / "credentials.json"


def keychain_account(credentials_file: Path) -> str:
    """Return the keychain account: the sha256 hex of the absolute file path.

    Mirrors the node ``path.resolve`` semantics of the zcode CLI: the path is
    made absolute and normalized, but symbolic links are not resolved.
    """
    return hashlib.sha256(os.path.abspath(str(credentials_file)).encode("utf-8")).hexdigest()


def resolve_credential_key(
    home: Path,
    env: dict[str, str] | None = None,
    values: dict[str, str] | None = None,
) -> CredentialKey | None:
    """Return the enc:v2 key for the credential store, or None when unused.

    Returns None when the store holds no enc:v2 values, so 3.x stores never
    touch the system credential store. Raises CredentialKeyError when enc:v2
    values exist but the key cannot be read.

    Example:
        resolve_credential_key(Path.home() / ".zcode")
    """
    env = env if env is not None else os.environ
    if values is None:
        values = _read_store_values(credentials_file_path(home, env))
    has_os = any(value.startswith(_V2_OS_PREFIX) for value in values.values())
    has_env = any(value.startswith(_V2_ENV_PREFIX) for value in values.values())
    if not has_os and not has_env:
        return None

    credentials_file = credentials_file_path(home, env)
    pin = _read_source_pin(credentials_file)
    if pin is not None and pin != _SOURCE_PIN_OS:
        raise CredentialKeyError(
            "the zcode credential source marker is not recognized "
            f"(the content of {credentials_file.parent / _SOURCE_PIN_FILE} is "
            "not 'os'); upgrade baton to a version that supports this zcode "
            "release"
        )

    if has_os:
        return _os_credential_key(credentials_file)
    # An os pin without os values still lets env values decrypt; the zcode
    # CLI rejects that mixed state, baton reads it leniently.
    return _env_credential_key(credentials_file, env)


def _read_store_values(credentials_file: Path) -> dict[str, str]:
    """Read the raw key/value pairs of the credentials file."""
    try:
        parsed = json.loads(credentials_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {
        key: value
        for key, value in parsed.items()
        if isinstance(key, str) and isinstance(value, str)
    }


def _read_source_pin(credentials_file: Path) -> str | None:
    """Return the credential-source file content, or None when absent."""
    try:
        return (credentials_file.parent / _SOURCE_PIN_FILE).read_text(encoding="utf-8")
    except OSError:
        return None


def _os_credential_key(credentials_file: Path) -> CredentialKey:
    """Read the os-mode key from the system credential store (cached)."""
    cache_key = str(credentials_file)
    cached = _KEY_CACHE.get(cache_key)
    if cached is not None:
        return cached
    account = keychain_account(credentials_file)
    try:
        encoded = os_keychain.read_generic_password(KEYCHAIN_SERVICE, account)
    except os_keychain.KeychainError as exc:
        raise CredentialKeyError(str(exc)) from exc
    resolved = CredentialKey(key=_decode_os_key(encoded), source="os")
    _KEY_CACHE[cache_key] = resolved
    return resolved


def _decode_os_key(encoded: str) -> bytes:
    """Decode and validate the base64url 32-byte key from the keychain."""
    text = encoded.strip()
    try:
        key = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError as exc:
        raise CredentialKeyError(
            "the zcode credential key in the system credential store is malformed"
        ) from exc
    if len(key) != 32:
        raise CredentialKeyError(
            "the zcode credential key in the system credential store is malformed"
        )
    return key


def _env_credential_key(credentials_file: Path, env: dict[str, str]) -> CredentialKey:
    """Derive the env-mode key from the managed secret."""
    secret = _managed_secret(credentials_file, env)
    if secret is None:
        raise CredentialKeyError(
            "the zcode credentials use a managed encryption key, but no managed "
            "secret is configured; set ZCODE_CREDENTIAL_SECRET or "
            "ZCODE_CREDENTIAL_SECRET_FILE (or keep the credential-secret file "
            "next to the credentials file)"
        )
    return CredentialKey(key=hashlib.sha256(secret.encode("utf-8")).digest(), source="env")


def _managed_secret(credentials_file: Path, env: dict[str, str]) -> str | None:
    """Return the managed secret from the environment or the secret file."""
    direct = env.get("ZCODE_CREDENTIAL_SECRET")
    secret_file = env.get("ZCODE_CREDENTIAL_SECRET_FILE")
    if direct and secret_file:
        raise CredentialKeyError(
            "ZCODE_CREDENTIAL_SECRET and ZCODE_CREDENTIAL_SECRET_FILE are both "
            "set; configure only one managed credential secret source"
        )
    if direct:
        return direct
    if secret_file:
        return _read_secret_file(
            Path(secret_file), "ZCODE_CREDENTIAL_SECRET_FILE", check_mode=False
        )
    candidate = credentials_file.parent / _MANAGED_SECRET_FILE
    if candidate.is_file():
        return _read_secret_file(candidate, str(candidate), check_mode=True)
    return None


def _read_secret_file(path: Path, description: str, check_mode: bool) -> str:
    """Read a managed secret file with the size and permission checks."""
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CredentialKeyError(
            f"cannot read the managed credential secret from {description}"
        ) from exc
    size = len(content.encode("utf-8"))
    if size < _MANAGED_SECRET_MIN_BYTES or size > _MANAGED_SECRET_MAX_BYTES:
        raise CredentialKeyError(
            f"the managed credential secret from {description} must be "
            f"{_MANAGED_SECRET_MIN_BYTES}-{_MANAGED_SECRET_MAX_BYTES} bytes"
        )
    if check_mode and sys.platform != "win32" and path.stat().st_mode & 0o077:
        raise CredentialKeyError(
            f"the managed credential secret file {description} must not be "
            "readable by group or others"
        )
    return content

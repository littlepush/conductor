"""Test zcode credential key resolution."""

import base64
import hashlib
import json
import os
from pathlib import Path

import pytest

from baton.providers.zcode import os_keychain
from baton.providers.zcode.credential_key import (
    CredentialKeyError,
    clear_credential_key_cache,
    credentials_file_path,
    key_fingerprint,
    keychain_account,
    resolve_credential_key,
)

TEST_KEY = bytes(range(32))
TEST_KEY_B64 = base64.urlsafe_b64encode(TEST_KEY).decode("ascii").rstrip("=")
TEST_SECRET = "managed-secret-with-32-bytes-min!!"


@pytest.fixture(autouse=True)
def clear_cache() -> None:
    """Clear the process-local key cache around every test."""
    clear_credential_key_cache()
    yield
    clear_credential_key_cache()


def make_home(tmp_path: Path) -> Path:
    home = tmp_path / "zhome"
    (home / "v2").mkdir(parents=True)
    return home


def write_store(home: Path, values: dict[str, str]) -> None:
    (home / "v2" / "credentials.json").write_text(json.dumps(values), encoding="utf-8")


def v2_value(source: str = "os", key: bytes = TEST_KEY) -> str:
    return f"enc:v2:{source}:{key_fingerprint(key)}:aXY.tag.cipher"


def fake_keychain(
    monkeypatch: pytest.MonkeyPatch, encoded: str = TEST_KEY_B64
) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    def read(service: str, account: str) -> str:
        calls.append((service, account))
        return encoded

    monkeypatch.setattr(os_keychain, "read_generic_password", read)
    return calls


def test_resolve_returns_none_for_plaintext_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that a plaintext store never touches the keychain."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": "bigmodel"})
    calls = fake_keychain(monkeypatch)
    assert resolve_credential_key(home) is None
    assert calls == []


def test_resolve_returns_none_for_enc_v1_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that an enc:v1 store never touches the keychain."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": "enc:v1:aXY.tag.cipher"})
    calls = fake_keychain(monkeypatch)
    assert resolve_credential_key(home) is None
    assert calls == []


def test_os_mode_reads_keychain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that os mode reads the key from the system credential store."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value()})
    calls = fake_keychain(monkeypatch)
    resolved = resolve_credential_key(home)
    assert resolved is not None
    assert resolved.key == TEST_KEY
    assert resolved.source == "os"
    assert calls == [
        ("ZCode Credential Encryption", keychain_account(home / "v2" / "credentials.json"))
    ]


def test_os_mode_caches_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that the os key is read once per credentials file."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value()})
    calls = fake_keychain(monkeypatch)
    assert resolve_credential_key(home) is not None
    assert resolve_credential_key(home) is not None
    assert len(calls) == 1


def test_unknown_source_pin_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that an unrecognized credential-source marker is an error."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value()})
    (home / "v2" / "credential-source").write_text("elsewhere\n", encoding="utf-8")
    fake_keychain(monkeypatch)
    with pytest.raises(CredentialKeyError, match="source marker"):
        resolve_credential_key(home)


def test_os_pin_with_only_env_values_uses_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that an os pin without os values still resolves env values."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value(source="env")})
    (home / "v2" / "credential-source").write_text("os\n", encoding="utf-8")
    calls = fake_keychain(monkeypatch)
    resolved = resolve_credential_key(home, env={"ZCODE_CREDENTIAL_SECRET": TEST_SECRET})
    assert resolved is not None
    assert resolved.source == "env"
    assert resolved.key == hashlib.sha256(TEST_SECRET.encode("utf-8")).digest()
    assert calls == []


def test_env_mode_from_env_var(tmp_path: Path) -> None:
    """Test that env mode derives the key from ZCODE_CREDENTIAL_SECRET."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value(source="env")})
    resolved = resolve_credential_key(home, env={"ZCODE_CREDENTIAL_SECRET": TEST_SECRET})
    assert resolved is not None
    assert resolved.key == hashlib.sha256(TEST_SECRET.encode("utf-8")).digest()


def test_env_mode_from_secret_file(tmp_path: Path) -> None:
    """Test that env mode reads ZCODE_CREDENTIAL_SECRET_FILE."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value(source="env")})
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text(TEST_SECRET, encoding="utf-8")
    resolved = resolve_credential_key(home, env={"ZCODE_CREDENTIAL_SECRET_FILE": str(secret_file)})
    assert resolved is not None
    assert resolved.key == hashlib.sha256(TEST_SECRET.encode("utf-8")).digest()


def test_env_mode_from_credential_secret_file(tmp_path: Path) -> None:
    """Test that env mode reads the credential-secret file next to the store."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value(source="env")})
    secret_file = home / "v2" / "credential-secret"
    secret_file.write_text(TEST_SECRET, encoding="utf-8")
    secret_file.chmod(0o600)
    resolved = resolve_credential_key(home, env={})
    assert resolved is not None
    assert resolved.key == hashlib.sha256(TEST_SECRET.encode("utf-8")).digest()


def test_env_mode_missing_secret_raises(tmp_path: Path) -> None:
    """Test that env values without a managed secret are an error."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value(source="env")})
    with pytest.raises(CredentialKeyError, match="managed"):
        resolve_credential_key(home, env={})


def test_both_env_vars_raise(tmp_path: Path) -> None:
    """Test that configuring both managed secret variables is an error."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value(source="env")})
    with pytest.raises(CredentialKeyError, match="only one"):
        resolve_credential_key(
            home,
            env={
                "ZCODE_CREDENTIAL_SECRET": TEST_SECRET,
                "ZCODE_CREDENTIAL_SECRET_FILE": str(tmp_path / "secret.txt"),
            },
        )


def test_secret_file_permission_check(tmp_path: Path) -> None:
    """Test that a group-readable credential-secret file is rejected."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value(source="env")})
    secret_file = home / "v2" / "credential-secret"
    secret_file.write_text(TEST_SECRET, encoding="utf-8")
    secret_file.chmod(0o644)
    with pytest.raises(CredentialKeyError, match="group or others"):
        resolve_credential_key(home, env={})


def test_secret_file_size_check(tmp_path: Path) -> None:
    """Test that a too-short managed secret file is rejected."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value(source="env")})
    secret_file = home / "v2" / "credential-secret"
    secret_file.write_text("short", encoding="utf-8")
    secret_file.chmod(0o600)
    with pytest.raises(CredentialKeyError, match="32-4096 bytes"):
        resolve_credential_key(home, env={})


def test_keychain_failure_propagates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that a keychain read failure becomes a CredentialKeyError."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value()})

    def denied(service: str, account: str) -> str:
        raise os_keychain.KeychainAccessDenied("macOS refused keychain access")

    monkeypatch.setattr(os_keychain, "read_generic_password", denied)
    with pytest.raises(CredentialKeyError, match="refused keychain access"):
        resolve_credential_key(home)


def test_malformed_keychain_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that a malformed keychain value is an error."""
    home = make_home(tmp_path)
    write_store(home, {"oauth:active_provider": v2_value()})
    fake_keychain(monkeypatch, encoded="not-a-key")
    with pytest.raises(CredentialKeyError, match="malformed"):
        resolve_credential_key(home)


def test_keychain_account_matches_node_resolve(tmp_path: Path) -> None:
    """Test that the keychain account hashes the absolute normalized path."""
    credentials_file = tmp_path / "zhome" / "v2" / "credentials.json"
    expected = hashlib.sha256(os.path.abspath(str(credentials_file)).encode("utf-8")).hexdigest()
    assert keychain_account(credentials_file) == expected


def test_credentials_file_override(tmp_path: Path) -> None:
    """Test that ZCODE_CREDENTIALS_FILE overrides the store location."""
    home = make_home(tmp_path)
    override = tmp_path / "elsewhere" / "credentials.json"
    assert credentials_file_path(home, {"ZCODE_CREDENTIALS_FILE": str(override)}) == override
    assert credentials_file_path(home, {}) == home / "v2" / "credentials.json"

"""Credential store behavior: 0600 file store, platform factory, keychain mapping."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from podium.remote import credentials as credentials_module
from podium.remote.credentials import (
    CredentialRecord,
    CredentialStoreError,
    FileCredentialStore,
    KeychainCredentialStore,
    create_credential_store,
)


def record(*, pat: str = "pat-1") -> CredentialRecord:
    return CredentialRecord(
        origin="https://conductor.example",
        account_id="11111111-1111-4111-8111-111111111111",
        account_email="user@example.com",
        pat_expires_at="2030-01-01T00:00:00.000Z",
        device_name="Test Podium",
        pat=pat,
        reverse_token="reverse-1",
        registration_key="A" * 43,
        device_id="22222222-2222-4222-8222-222222222222",
        service_id="33333333-3333-4333-8333-333333333333",
    )


@pytest.mark.asyncio
async def test_file_store_roundtrip(tmp_path: Path):
    store = FileCredentialStore(tmp_path)
    assert await store.get() is None
    await store.set(record())
    assert await store.get() == record()
    await store.set(record(pat="pat-2"))
    assert await store.get() == record(pat="pat-2")


@pytest.mark.asyncio
async def test_file_store_is_owner_only(tmp_path: Path):
    store = FileCredentialStore(tmp_path)
    await store.set(record())
    mode = stat.S_IMODE(os.stat(tmp_path / "remote-credentials.json").st_mode)
    assert mode == 0o600


@pytest.mark.asyncio
async def test_file_store_creates_temporary_file_as_owner_only(tmp_path: Path, monkeypatch):
    observed_modes = []
    real_fdopen = credentials_module.os.fdopen

    def checked_fdopen(descriptor, *args, **kwargs):
        observed_modes.append(stat.S_IMODE(os.fstat(descriptor).st_mode))
        return real_fdopen(descriptor, *args, **kwargs)

    monkeypatch.setattr(credentials_module.os, "fdopen", checked_fdopen)
    await FileCredentialStore(tmp_path).set(record())
    assert observed_modes == [0o600]


@pytest.mark.asyncio
async def test_file_store_clear(tmp_path: Path):
    store = FileCredentialStore(tmp_path)
    await store.set(record())
    await store.clear()
    assert await store.get() is None
    # Clearing twice stays quiet.
    await store.clear()


@pytest.mark.asyncio
async def test_file_store_rejects_incomplete_record(tmp_path: Path):
    path = tmp_path / "remote-credentials.json"
    path.write_text('{"pat":"secret"}', encoding="utf-8")
    with pytest.raises(CredentialStoreError):
        await FileCredentialStore(tmp_path).get()


def test_factory_maps_platforms(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    assert isinstance(create_credential_store(tmp_path), FileCredentialStore)
    monkeypatch.setattr("sys.platform", "darwin")
    assert isinstance(create_credential_store(tmp_path), KeychainCredentialStore)

"""Credential store behavior: 0600 file store, platform factory, keychain mapping."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from podium.remote.credentials import (
    FileCredentialStore,
    KeychainCredentialStore,
    create_credential_store,
)


@pytest.mark.asyncio
async def test_file_store_roundtrip(tmp_path: Path):
    store = FileCredentialStore(tmp_path)
    assert await store.get_token() is None
    await store.set_token("dt-token-1")
    assert await store.get_token() == "dt-token-1"
    # Replacing keeps exactly one token.
    await store.set_token("dt-token-2")
    assert await store.get_token() == "dt-token-2"


@pytest.mark.asyncio
async def test_file_store_is_owner_only(tmp_path: Path):
    store = FileCredentialStore(tmp_path)
    await store.set_token("dt-token")
    mode = stat.S_IMODE(os.stat(tmp_path / "remote-credentials.json").st_mode)
    assert mode == 0o600


@pytest.mark.asyncio
async def test_file_store_clear(tmp_path: Path):
    store = FileCredentialStore(tmp_path)
    await store.set_token("dt-token")
    await store.clear()
    assert await store.get_token() is None
    # Clearing twice stays quiet.
    await store.clear()


def test_factory_maps_platforms(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    assert isinstance(create_credential_store(tmp_path), FileCredentialStore)
    monkeypatch.setattr("sys.platform", "darwin")
    assert isinstance(create_credential_store(tmp_path), KeychainCredentialStore)

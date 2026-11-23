"""Fixtures for the remote tests.

- file_credentials_only: the app-level RemoteManager would pick the macOS
  Keychain store in production; in tests every manager must use the temp-dir
  file store so the real login keychain is never read or written.
"""

from __future__ import annotations

import pytest

from podium.remote.credentials import FileCredentialStore


@pytest.fixture(autouse=True)
def file_credentials_only(monkeypatch):
    """App-level managers use the file store in tests (the real Keychain stays untouched)."""
    monkeypatch.setattr(
        "podium.remote.manager.create_credential_store",
        lambda home: FileCredentialStore(home),
    )

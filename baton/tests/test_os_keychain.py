"""Test the macOS keychain reader."""

import sys

import pytest

from baton.providers.zcode import os_keychain
from baton.providers.zcode.os_keychain import (
    KeychainAccessDenied,
    KeychainError,
    KeychainItemNotFound,
    KeychainUnsupportedError,
    _status_error,
)


def test_status_error_not_found() -> None:
    """Test that errSecItemNotFound maps to KeychainItemNotFound."""
    error = _status_error(-25300)
    assert isinstance(error, KeychainItemNotFound)
    assert "open ZCode once" in str(error)


def test_status_error_access_denied() -> None:
    """Test that user cancellation and auth failures map to KeychainAccessDenied."""
    for status in (-128, -25293, -25308):
        error = _status_error(status)
        assert isinstance(error, KeychainAccessDenied)
        assert "Always Allow" in str(error)


def test_status_error_generic() -> None:
    """Test that other statuses map to a generic KeychainError with the code."""
    error = _status_error(-99999)
    assert type(error) is KeychainError
    assert "-99999" in str(error)


def test_read_generic_password_unsupported_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that non-macOS platforms get a clear unsupported error."""
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(KeychainUnsupportedError, match="ZCODE_CREDENTIAL_SECRET"):
        os_keychain.read_generic_password("ZCode Credential Encryption", "account")

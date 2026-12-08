"""Structured authentication failures for managed token providers."""

from __future__ import annotations

import os
from collections.abc import Mapping

from baton.providers.acp.rpc import RpcError

PROVIDER_AUTH_FAILED = "provider_auth_failed"

_AUTH_STATUS_KEYS = frozenset(
    {
        "http_status",
        "httpstatus",
        "status",
        "status_code",
        "statuscode",
    }
)
_AUTH_CODE_KEYS = frozenset({"code", "error_code", "errorcode", "type"})
_AUTH_CODES = frozenset(
    {
        "authentication_error",
        "forbidden",
        "invalid_api_key",
        "invalid_token",
        "token_expired",
        "unauthorized",
    }
)


def managed_token_auth_enabled(environment: Mapping[str, str] | None = None) -> bool:
    """Return whether this Baton process uses managed token authentication."""

    values = environment if environment is not None else os.environ
    return values.get("CONDUCTOR_MANAGED_AUTH_MODE") == "token"


def provider_auth_rejected_data(value: object, *, depth: int = 0) -> bool:
    """Recognize an explicit authentication rejection from structured provider data."""

    if depth > 5:
        return False
    if isinstance(value, Mapping):
        for key, item in value.items():
            normalized_key = str(key).casefold().replace("-", "_")
            if normalized_key in _AUTH_STATUS_KEYS and str(item) in {"401", "403"}:
                return True
            if normalized_key in _AUTH_CODE_KEYS and str(item).casefold() in _AUTH_CODES:
                return True
        return any(provider_auth_rejected_data(item, depth=depth + 1) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(provider_auth_rejected_data(item, depth=depth + 1) for item in value)
    return False


def provider_auth_rejected(error: BaseException) -> bool:
    """Recognize a provider RPC response that explicitly rejected credentials."""

    if not isinstance(error, RpcError):
        return False
    return error.code in (401, 403) or provider_auth_rejected_data(error.data)


def managed_provider_error_code(error: BaseException, default: str) -> str:
    """Map an explicit managed-token rejection to the public error code."""

    if managed_token_auth_enabled() and provider_auth_rejected(error):
        return PROVIDER_AUTH_FAILED
    return default


def managed_provider_error_message(error: BaseException) -> str:
    """Return a stable message without copying provider credential material."""

    if managed_token_auth_enabled() and provider_auth_rejected(error):
        return "the provider rejected the managed API token"
    return str(error)

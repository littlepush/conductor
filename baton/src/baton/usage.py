"""Canonical token usage contract shared by Baton and Podium."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

USAGE_SCHEMA_VERSION = 2

TOKEN_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_output_tokens",
)

USAGE_STATUS_COMPLETE = "complete"
USAGE_STATUS_PARTIAL = "partial"
USAGE_STATUS_UNAVAILABLE = "unavailable"
USAGE_STATUSES = frozenset({USAGE_STATUS_COMPLETE, USAGE_STATUS_PARTIAL, USAGE_STATUS_UNAVAILABLE})

USAGE_ERROR_MISSING = "missing_usage"
USAGE_ERROR_INCONSISTENT = "inconsistent_usage"
USAGE_ERROR_MISSING_BASELINE = "missing_baseline"
USAGE_ERROR_COUNTER_RESET = "counter_reset"
USAGE_ERRORS = frozenset(
    {
        USAGE_ERROR_MISSING,
        USAGE_ERROR_INCONSISTENT,
        USAGE_ERROR_MISSING_BASELINE,
        USAGE_ERROR_COUNTER_RESET,
    }
)


class UsageValidationError(ValueError):
    """Raised when a usage v2 object violates the write contract."""


def build_usage_v2(
    tokens: Mapping[str, int] | None,
    *,
    status: str,
    error: str | None,
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build and validate one usage v2 object.

    Example::

        build_usage_v2(
            {
                "input_tokens": 100,
                "output_tokens": 150,
                "cache_read_tokens": 800,
                "cache_write_tokens": 100,
                "reasoning_output_tokens": 50,
            },
            status="complete",
            error=None,
        )
    """

    usage: dict[str, Any] = {
        "usage_schema_version": USAGE_SCHEMA_VERSION,
        "total_tokens": None,
        "usage_status": status,
        "usage_error": error,
    }
    if tokens is not None:
        for key in TOKEN_KEYS:
            if key in tokens:
                usage[key] = tokens[key]
    if status == USAGE_STATUS_COMPLETE:
        values = [usage.get(key) for key in TOKEN_KEYS]
        if all(not isinstance(value, bool) and isinstance(value, int) for value in values):
            usage["total_tokens"] = sum(values)
    if metadata is not None:
        for key in ("used", "size", "cost"):
            if metadata.get(key) is not None:
                usage[key] = metadata[key]
    validate_usage_v2(usage)
    return usage


def with_usage_metadata(
    usage: Mapping[str, Any], metadata: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Return a validated usage v2 object with the latest context metadata.

    Example::

        with_usage_metadata(usage, {"used": 1200, "size": 258400})
    """

    result = dict(usage)
    if metadata is not None:
        for key in ("used", "size", "cost"):
            if metadata.get(key) is not None:
                result[key] = metadata[key]
    validate_usage_v2(result)
    return result


def validate_usage_v2(usage: Mapping[str, Any]) -> None:
    """Validate one usage v2 object at a persistence boundary.

    Example::

        validate_usage_v2(build_usage_v2(None, status="unavailable", error="missing_usage"))
    """

    version = usage.get("usage_schema_version")
    if isinstance(version, bool) or version != USAGE_SCHEMA_VERSION:
        raise UsageValidationError("usage_schema_version must be 2")

    status = usage.get("usage_status")
    if status not in USAGE_STATUSES:
        raise UsageValidationError("usage_status is invalid")
    error = usage.get("usage_error")
    if error is not None and error not in USAGE_ERRORS:
        raise UsageValidationError("usage_error is invalid")

    present_token_keys: list[str] = []
    for key in TOKEN_KEYS:
        if key not in usage:
            continue
        present_token_keys.append(key)
        _validate_nonnegative_integer(key, usage[key])

    if "total_tokens" not in usage:
        raise UsageValidationError("total_tokens is required")
    total = usage["total_tokens"]
    if total is not None:
        _validate_nonnegative_integer("total_tokens", total)

    if status == USAGE_STATUS_COMPLETE:
        if set(present_token_keys) != set(TOKEN_KEYS):
            raise UsageValidationError("complete usage requires all token categories")
        expected_total = sum(usage[key] for key in TOKEN_KEYS)
        if total != expected_total:
            raise UsageValidationError("total_tokens does not match the token categories")
        if error is not None:
            raise UsageValidationError("complete usage cannot have usage_error")
        return

    if total is not None:
        raise UsageValidationError("non-complete usage must have total_tokens set to null")
    if error is None:
        raise UsageValidationError("non-complete usage requires usage_error")
    if status == USAGE_STATUS_PARTIAL and not present_token_keys:
        raise UsageValidationError("partial usage requires at least one token category")
    if status == USAGE_STATUS_UNAVAILABLE and present_token_keys:
        raise UsageValidationError("unavailable usage cannot contain token categories")


def _validate_nonnegative_integer(key: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise UsageValidationError(f"{key} must be a nonnegative integer")

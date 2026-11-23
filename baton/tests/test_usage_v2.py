"""Tests for the shared usage v2 write contract."""

import pytest

from baton.usage import (
    USAGE_ERROR_INCONSISTENT,
    USAGE_ERROR_MISSING,
    USAGE_STATUS_COMPLETE,
    USAGE_STATUS_PARTIAL,
    USAGE_STATUS_UNAVAILABLE,
    UsageValidationError,
    build_usage_v2,
    validate_usage_v2,
    with_usage_metadata,
)


def _complete_tokens() -> dict[str, int]:
    return {
        "input_tokens": 100,
        "output_tokens": 150,
        "cache_read_tokens": 800,
        "cache_write_tokens": 100,
        "reasoning_output_tokens": 50,
    }


def test_build_complete_usage_v2() -> None:
    usage = build_usage_v2(
        _complete_tokens(),
        status=USAGE_STATUS_COMPLETE,
        error=None,
    )
    assert usage["usage_schema_version"] == 2
    assert usage["total_tokens"] == 1200
    assert usage["usage_status"] == USAGE_STATUS_COMPLETE
    assert usage["usage_error"] is None


def test_partial_and_unavailable_usage_keep_total_null() -> None:
    partial = build_usage_v2(
        {"input_tokens": 12},
        status=USAGE_STATUS_PARTIAL,
        error=USAGE_ERROR_MISSING,
    )
    assert partial["total_tokens"] is None
    unavailable = build_usage_v2(
        None,
        status=USAGE_STATUS_UNAVAILABLE,
        error=USAGE_ERROR_INCONSISTENT,
    )
    assert unavailable["total_tokens"] is None
    assert not any(key.endswith("_tokens") and key != "total_tokens" for key in unavailable)


def test_metadata_does_not_change_token_total() -> None:
    usage = build_usage_v2(
        _complete_tokens(),
        status=USAGE_STATUS_COMPLETE,
        error=None,
    )
    enriched = with_usage_metadata(
        usage,
        {"used": 9999, "size": 258400, "cost": {"amount": 1, "currency": "USD"}},
    )
    assert enriched["total_tokens"] == 1200
    assert enriched["used"] == 9999
    assert enriched["size"] == 258400


@pytest.mark.parametrize(
    "usage",
    [
        {
            "usage_schema_version": 2,
            **_complete_tokens(),
            "total_tokens": 1201,
            "usage_status": "complete",
            "usage_error": None,
        },
        {
            "usage_schema_version": 2,
            **_complete_tokens(),
            "input_tokens": True,
            "total_tokens": 1200,
            "usage_status": "complete",
            "usage_error": None,
        },
        {
            "usage_schema_version": 2,
            "total_tokens": None,
            "usage_status": "partial",
            "usage_error": "missing_usage",
        },
        {
            "usage_schema_version": 2,
            "input_tokens": 1,
            "total_tokens": None,
            "usage_status": "unavailable",
            "usage_error": "missing_usage",
        },
    ],
)
def test_validate_usage_v2_rejects_invalid_objects(usage: dict) -> None:
    with pytest.raises(UsageValidationError):
        validate_usage_v2(usage)


def test_builder_rejects_missing_complete_category() -> None:
    tokens = _complete_tokens()
    tokens.pop("cache_write_tokens")
    with pytest.raises(UsageValidationError):
        build_usage_v2(tokens, status=USAGE_STATUS_COMPLETE, error=None)

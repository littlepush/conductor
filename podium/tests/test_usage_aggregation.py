"""Canonical job, turn, and provider usage aggregation tests."""

from __future__ import annotations

from baton.usage import (
    TOKEN_KEYS,
    USAGE_ERROR_INCONSISTENT,
    USAGE_ERROR_MISSING,
    USAGE_STATUS_COMPLETE,
    USAGE_STATUS_PARTIAL,
    USAGE_STATUS_UNAVAILABLE,
    build_usage_v2,
)
from podium.usage import aggregate_job_usage, merge_usage, prepare_reported_usage, usage_json


def complete_usage(
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    reasoning_output_tokens: int = 0,
    used: int | None = None,
    size: int | None = None,
    cost: float | None = None,
) -> dict:
    """Build complete usage with explicit zero values for all token categories."""

    metadata = {"used": used, "size": size, "cost": cost}
    return build_usage_v2(
        {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_tokens": cache_read_tokens,
            "cache_write_tokens": cache_write_tokens,
            "reasoning_output_tokens": reasoning_output_tokens,
        },
        status=USAGE_STATUS_COMPLETE,
        error=None,
        metadata=metadata,
    )


def test_prepare_reported_usage_saves_quality_for_missing_and_invalid_reports() -> None:
    """Missing and invalid provider reports persist an unavailable quality value."""

    missing = prepare_reported_usage(None)
    assert missing == {
        "usage_schema_version": 2,
        "total_tokens": None,
        "usage_status": USAGE_STATUS_UNAVAILABLE,
        "usage_error": USAGE_ERROR_MISSING,
    }

    invalid = prepare_reported_usage(
        {
            "usage_schema_version": 2,
            "usage_status": USAGE_STATUS_COMPLETE,
            "usage_error": None,
            "total_tokens": -1,
        }
    )
    assert invalid["usage_status"] == USAGE_STATUS_UNAVAILABLE
    assert invalid["usage_error"] == USAGE_ERROR_INCONSISTENT


def test_merge_usage_adds_only_explicit_accumulating_fields() -> None:
    """Schema and status stay canonical while tokens and cost accumulate."""

    first = complete_usage(input_tokens=100, cache_read_tokens=800, used=1000, size=2000, cost=0.05)
    second = complete_usage(
        output_tokens=150,
        cache_write_tokens=100,
        reasoning_output_tokens=50,
        used=500,
        size=800,
        cost=0.02,
    )

    merged = merge_usage(first, second)

    assert merged == {
        "usage_schema_version": 2,
        "input_tokens": 100,
        "output_tokens": 150,
        "cache_read_tokens": 800,
        "cache_write_tokens": 100,
        "reasoning_output_tokens": 50,
        "total_tokens": 1200,
        "usage_status": USAGE_STATUS_COMPLETE,
        "usage_error": None,
        "used": 500,
        "size": 800,
        "cost": 0.07,
    }


def test_merge_usage_marks_incomplete_coverage_partial() -> None:
    """Known tokens remain visible but do not become a complete total."""

    unavailable = prepare_reported_usage(None)
    merged = merge_usage(complete_usage(input_tokens=10), unavailable)

    assert merged is not None
    assert merged["usage_status"] == USAGE_STATUS_PARTIAL
    assert merged["usage_error"] == USAGE_ERROR_MISSING
    assert merged["total_tokens"] is None
    assert {key: merged[key] for key in TOKEN_KEYS} == {
        "input_tokens": 10,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "reasoning_output_tokens": 0,
    }


def test_aggregate_job_usage_groups_providers_and_excludes_containers() -> None:
    """Agent and formatter jobs count once; non-model container jobs do not count."""

    codex_usage = complete_usage(input_tokens=100, cache_read_tokens=800)
    formatter_usage = complete_usage(output_tokens=50)
    rows = [
        {
            "job_id": "job-agent",
            "kind": "step",
            "step_type": "agent",
            "provider": "codex",
            "usage_json": usage_json(complete_usage(input_tokens=1)),
        },
        {
            "job_id": "job-agent",
            "kind": "step",
            "step_type": "agent",
            "provider": "codex",
            "usage_json": usage_json(codex_usage),
        },
        {
            "job_id": "job-formatter",
            "kind": "formatter",
            "step_type": None,
            "provider": "zcode",
            "usage_json": usage_json(formatter_usage),
        },
        {
            "job_id": "job-container",
            "kind": "step",
            "step_type": "sub_template",
            "provider": "sub_template",
            "usage_json": usage_json(codex_usage),
        },
        {
            "job_id": "job-human",
            "kind": "step",
            "step_type": "human",
            "provider": "human",
            "usage_json": None,
        },
    ]

    result = aggregate_job_usage(rows)

    assert result.total["usage_schema_version"] == 2
    assert result.total["usage_status"] == USAGE_STATUS_COMPLETE
    assert result.total["input_tokens"] == 100
    assert result.total["cache_read_tokens"] == 800
    assert result.total["output_tokens"] == 50
    assert result.total["total_tokens"] == 950
    assert [entry["provider"] for entry in result.by_provider] == ["codex", "zcode"]
    assert [entry["usage"]["total_tokens"] for entry in result.by_provider] == [900, 50]


def test_aggregate_job_usage_records_missing_model_usage() -> None:
    """A model job without a report makes the task usage incomplete."""

    result = aggregate_job_usage(
        [
            {
                "job_id": "job-complete",
                "kind": "step",
                "step_type": "agent",
                "provider": "codex",
                "usage_json": usage_json(complete_usage(input_tokens=10)),
            },
            {
                "job_id": "job-missing",
                "kind": "formatter",
                "step_type": None,
                "provider": None,
                "usage_json": None,
            },
        ]
    )

    assert result.total["usage_status"] == USAGE_STATUS_PARTIAL
    assert result.total["total_tokens"] is None
    assert result.by_provider[1]["provider"] == "unknown"
    assert result.by_provider[1]["usage"]["usage_status"] == USAGE_STATUS_UNAVAILABLE


def test_aggregate_job_usage_reports_complete_zero_for_non_model_task() -> None:
    """A task containing only human or built-in work has complete zero usage."""

    result = aggregate_job_usage(
        [
            {
                "job_id": "job-human",
                "kind": "step",
                "step_type": "human",
                "provider": "human",
                "usage_json": None,
            }
        ]
    )

    assert result.by_provider == ()
    assert result.total["usage_status"] == USAGE_STATUS_COMPLETE
    assert result.total["total_tokens"] == 0
    assert all(result.total[key] == 0 for key in TOKEN_KEYS)


def test_aggregate_job_usage_keeps_legacy_usage_unverified() -> None:
    """Saved usage without schema version remains unverified after aggregation."""

    result = aggregate_job_usage(
        [
            {
                "job_id": "job-legacy",
                "kind": "step",
                "step_type": "agent",
                "provider": "legacy",
                "usage_json": '{"input_tokens": 40, "output_tokens": 2}',
            },
            {
                "job_id": "job-current",
                "kind": "formatter",
                "step_type": None,
                "provider": "current",
                "usage_json": usage_json(complete_usage(input_tokens=10)),
            },
        ]
    )

    assert result.total["input_tokens"] == 50
    assert result.total["output_tokens"] == 2
    assert "usage_schema_version" not in result.total
    assert "usage_status" not in result.total
    assert result.by_provider[0]["usage"] == {"input_tokens": 40, "output_tokens": 2}
    assert result.by_provider[1]["usage"]["usage_status"] == USAGE_STATUS_COMPLETE

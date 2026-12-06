"""Tests for Pi message and usage normalization."""

from __future__ import annotations

from baton.providers.pi.events import PiUsageAccumulator


def test_pi_usage_builds_five_exclusive_categories():
    usage = PiUsageAccumulator()
    usage.add(
        {
            "input": 10,
            "output": 12,
            "cacheRead": 20,
            "cacheWrite": 3,
            "reasoning": 4,
            "totalTokens": 45,
            "cost": {"total": 0.5},
        }
    )
    result = usage.build()
    assert result["usage_status"] == "complete"
    assert result["input_tokens"] == 10
    assert result["output_tokens"] == 8
    assert result["cache_read_tokens"] == 20
    assert result["cache_write_tokens"] == 3
    assert result["reasoning_output_tokens"] == 4
    assert result["total_tokens"] == 45
    assert result["cost"] == {"amount": 0.5, "currency": "USD"}


def test_pi_usage_without_reasoning_is_partial():
    usage = PiUsageAccumulator()
    usage.add(
        {
            "input": 10,
            "output": 12,
            "cacheRead": 20,
            "cacheWrite": 3,
            "totalTokens": 45,
        }
    )
    result = usage.build()
    assert result["usage_status"] == "partial"
    assert result["usage_error"] == "missing_usage"
    assert result["total_tokens"] is None
    assert "output_tokens" not in result
    assert "reasoning_output_tokens" not in result


def test_pi_zero_auth_failure_usage_is_unavailable():
    usage = PiUsageAccumulator()
    usage.add(
        {
            "input": 0,
            "output": 0,
            "cacheRead": 0,
            "cacheWrite": 0,
            "reasoning": 0,
            "totalTokens": 0,
        },
        failed=True,
    )
    assert usage.build()["usage_status"] == "unavailable"

"""Test turn usage module."""

from baton.providers.base import build_turn_usage
from baton.providers.zcode.session import _canonical_turn_usage


def test_opencode_shape_full() -> None:
    """Test that opencode shape full."""
    usage = build_turn_usage(
        {
            "inputTokens": 7132,
            "outputTokens": 16,
            "totalTokens": 8193,
            "thoughtTokens": 21,
            "cachedReadTokens": 1024,
        },
        {"used": 8193, "size": 1048576, "cost": {"amount": 0, "currency": "USD"}},
    )
    assert usage == {
        "input_tokens": 7132,
        "output_tokens": 16,
        "cache_read_tokens": 1024,
        "reasoning_output_tokens": 21,
        "used": 8193,
        "size": 1048576,
        "cost": {"amount": 0, "currency": "USD"},
    }


def test_zcode_shape_no_cost() -> None:
    """Test that zcode shape no cost."""
    usage = build_turn_usage(
        {
            "source": "provider",
            "inputTokens": 6023,
            "outputTokens": 3,
            "totalTokens": 18570,
            "cachedReadTokens": 12544,
            "cacheWriteTokens": 0,
            "reasoningTokens": 0,
        },
        {"used": 18567, "size": 1000000, "cost": None},
    )
    assert usage == {
        "input_tokens": 6023,
        "output_tokens": 3,
        "cache_read_tokens": 12544,
        "cache_write_tokens": 0,
        "reasoning_output_tokens": 0,
        "used": 18567,
        "size": 1000000,
    }


def test_cursor_shape_print_result() -> None:
    """Test that cursor shape print result."""
    usage = build_turn_usage(
        {
            "inputTokens": 198,
            "outputTokens": 32,
            "cacheReadTokens": 14336,
            "cacheWriteTokens": 0,
            "reasoningTokens": 30,
        },
        None,
    )
    assert usage == {
        "input_tokens": 198,
        "output_tokens": 32,
        "cache_read_tokens": 14336,
        "cache_write_tokens": 0,
        "reasoning_output_tokens": 30,
    }


def test_kimi_shape_none() -> None:
    """Test that kimi shape none."""
    assert build_turn_usage(None, None) is None
    assert build_turn_usage("malformed", "malformed") is None


def test_partial_keys_only() -> None:
    """Test that partial keys only."""
    assert build_turn_usage({"inputTokens": "7132", "outputTokens": 16}, None) == {
        "output_tokens": 16
    }
    assert build_turn_usage(None, {"used": 100, "size": 1000}) == {"used": 100, "size": 1000}


def test_zcode_canonical_subtracts_cache_read() -> None:
    """Test that zcode canonical subtracts cache read."""
    canonical = _canonical_turn_usage(
        {"source": "provider", "inputTokens": 18567, "outputTokens": 3, "cacheReadTokens": 12544}
    )
    assert canonical == {
        "source": "provider",
        "inputTokens": 6023,
        "outputTokens": 3,
        "cacheReadTokens": 12544,
        "cachedReadTokens": 12544,
    }
    usage = build_turn_usage(canonical, None)
    assert usage == {"input_tokens": 6023, "output_tokens": 3, "cache_read_tokens": 12544}


def test_zcode_canonical_subtracts_reasoning_and_maps_cache_write() -> None:
    """Test that zcode canonical subtracts reasoning and maps cache write."""
    canonical = _canonical_turn_usage(
        {
            "inputTokens": 1000,
            "outputTokens": 110,
            "cacheReadTokens": 400,
            "cacheWriteTokens": 50,
            "reasoningTokens": 100,
        }
    )
    assert canonical == {
        "inputTokens": 600,
        "outputTokens": 10,
        "cacheReadTokens": 400,
        "cachedReadTokens": 400,
        "cacheWriteTokens": 50,
        "reasoningTokens": 100,
    }
    usage = build_turn_usage(canonical, None)
    assert usage == {
        "input_tokens": 600,
        "output_tokens": 10,
        "cache_read_tokens": 400,
        "cache_write_tokens": 50,
        "reasoning_output_tokens": 100,
    }


def test_zcode_canonical_passthrough_on_missing_or_inconsistent_keys() -> None:
    """Test that zcode canonical passthrough on missing or inconsistent keys."""
    raw = {"inputTokens": 18567, "outputTokens": 3}
    assert _canonical_turn_usage(raw) == raw
    raw_negative = {"inputTokens": 100, "cacheReadTokens": 200}
    assert _canonical_turn_usage(raw_negative) == raw_negative
    raw_malformed = {"inputTokens": "18567", "cacheReadTokens": 12544}
    assert _canonical_turn_usage(raw_malformed) == raw_malformed

    mixed = {
        "inputTokens": "18567",
        "cacheReadTokens": 12544,
        "outputTokens": 110,
        "reasoningTokens": 100,
    }
    assert _canonical_turn_usage(mixed) == {
        "inputTokens": "18567",
        "cacheReadTokens": 12544,
        "outputTokens": 10,
        "reasoningTokens": 100,
    }

    mixed_negative = {
        "inputTokens": 1000,
        "cacheReadTokens": 400,
        "outputTokens": 10,
        "reasoningTokens": 100,
    }
    assert _canonical_turn_usage(mixed_negative) == {
        "inputTokens": 600,
        "cachedReadTokens": 400,
        "cacheReadTokens": 400,
        "outputTokens": 10,
        "reasoningTokens": 100,
    }
    original = {
        "inputTokens": 18567,
        "cacheReadTokens": 12544,
        "outputTokens": 110,
        "reasoningTokens": 100,
    }
    snapshot = dict(original)
    _canonical_turn_usage(original)
    assert original == snapshot
    assert _canonical_turn_usage(None) is None

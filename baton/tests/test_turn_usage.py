"""turn_finished.usage 协议载荷组装（providers/base.build_turn_usage）单元测试。

覆盖：真机实测的三种 provider 形态（opencode 全量 / zcode 无 cost / kimi 全空）
与畸形输入的防护写法。
"""

from baton.providers.base import build_turn_usage
from baton.providers.zcode.session import _canonical_turn_usage


def test_opencode_shape_full() -> None:
    """opencode v2.1.2 实测形态：应答 usage + usage_update（含 cost）→ 六键齐全。"""
    usage = build_turn_usage(
        {"inputTokens": 7132, "outputTokens": 16, "totalTokens": 8193, "cachedReadTokens": 1024},
        {"used": 8193, "size": 1048576, "cost": {"amount": 0, "currency": "USD"}},
    )
    assert usage == {
        "input_tokens": 7132,
        "output_tokens": 16,
        "cache_read_tokens": 1024,
        "used": 8193,
        "size": 1048576,
        "cost": {"amount": 0, "currency": "USD"},
    }


def test_zcode_shape_no_cost() -> None:
    """zcode 3.15.3 实测形态（已经 zcode 会话层 _canonical_turn_usage 减掉缓存读取）：
    turn.completed usage + usage_update（无 cost）→ cost 不出键，cache_read 单独出键。"""
    usage = build_turn_usage(
        {
            "source": "provider",
            "inputTokens": 6023,
            "outputTokens": 3,
            "totalTokens": 18570,
            "cachedReadTokens": 12544,
        },
        {"used": 18567, "size": 1000000, "cost": None},
    )
    assert usage == {
        "input_tokens": 6023,
        "output_tokens": 3,
        "cache_read_tokens": 12544,
        "used": 18567,
        "size": 1000000,
    }


def test_kimi_shape_none() -> None:
    """kimi 2.1.1 实测形态：应答只有 stopReason、无 usage_update → 整体 None。"""
    assert build_turn_usage(None, None) is None
    assert build_turn_usage("malformed", "malformed") is None  # 畸形类型防护


def test_partial_keys_only() -> None:
    """只有一侧有数据时只写一侧的键；数字字符串这类畸形值不采纳。"""
    assert build_turn_usage({"inputTokens": "7132", "outputTokens": 16}, None) == {
        "output_tokens": 16
    }
    assert build_turn_usage(None, {"used": 100, "size": 1000}) == {"used": 100, "size": 1000}


# ---- zcode 会话层的口径整理（_canonical_turn_usage）----


def test_zcode_canonical_subtracts_cache_read() -> None:
    """zcode 的 inputTokens 含 cacheReadTokens：减掉后出 cachedReadTokens 键，
    交给 build_turn_usage 映射出统一口径的 input_tokens / cache_read_tokens。"""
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


def test_zcode_canonical_passthrough_on_missing_or_inconsistent_keys() -> None:
    """防御：cacheReadTokens 缺失 / 不是数字 / 差值为负（上游语义变了）时
    原样透传，不虚构分项；None 与非 dict 同样原样返回。"""
    raw = {"inputTokens": 18567, "outputTokens": 3}
    assert _canonical_turn_usage(raw) is raw
    raw_negative = {"inputTokens": 100, "cacheReadTokens": 200}
    assert _canonical_turn_usage(raw_negative) is raw_negative
    raw_malformed = {"inputTokens": "18567", "cacheReadTokens": 12544}
    assert _canonical_turn_usage(raw_malformed) is raw_malformed
    assert _canonical_turn_usage(None) is None

"""turn_finished.usage 协议载荷组装（providers/base.build_turn_usage）单元测试。

覆盖：真机实测的三种 provider 形态（opencode 全量 / zcode 无 cost / kimi 全空）
与畸形输入的防护写法。
"""

from baton.providers.base import build_turn_usage


def test_opencode_shape_full() -> None:
    """opencode v2.1.2 实测形态：应答 usage + usage_update（含 cost）→ 五键齐全。"""
    usage = build_turn_usage(
        {"inputTokens": 7132, "outputTokens": 16, "totalTokens": 8193},
        {"used": 8193, "size": 1048576, "cost": {"amount": 0, "currency": "USD"}},
    )
    assert usage == {
        "input_tokens": 7132,
        "output_tokens": 16,
        "used": 8193,
        "size": 1048576,
        "cost": {"amount": 0, "currency": "USD"},
    }


def test_zcode_shape_no_cost() -> None:
    """zcode 3.15.3 实测形态：turn.completed usage + usage_update（无 cost）→ cost 不出键。"""
    usage = build_turn_usage(
        {"source": "provider", "inputTokens": 18567, "outputTokens": 3, "totalTokens": 18570},
        {"used": 18567, "size": 1000000, "cost": None},
    )
    assert usage == {"input_tokens": 18567, "output_tokens": 3, "used": 18567, "size": 1000000}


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

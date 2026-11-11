"""turn_finished.usage 协议载荷组装（providers/base.build_turn_usage）单元测试。

覆盖：真机实测的三种 provider 形态（opencode 全量 / zcode 无 cost / kimi 全空）
与畸形输入的防护写法。
"""

from baton.providers.base import build_turn_usage
from baton.providers.zcode.session import _canonical_turn_usage


def test_opencode_shape_full() -> None:
    """opencode v2.1.2 实测形态：应答 usage（含 thoughtTokens）+ usage_update
    （含 cost）→ 七键齐全；thoughtTokens 与 outputTokens 不相交（实测样本
    7132+16+21+1024=8193=totalTokens），直接映射为 reasoning_output_tokens。"""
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
    """zcode 3.15.3 实测形态（已经 zcode 会话层 _canonical_turn_usage 减掉缓存读取
    与推理输出）：turn.completed usage + usage_update（无 cost）→ cost 不出键，
    cache_read / cache_write / reasoning_output 各自单独出键。"""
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
    """cursor print 通道实测形态（2026.11.05-86047df result 事件）：键名
    cacheReadTokens 无 d（与 zcode 同名、与 opencode 的 cachedReadTokens 不同）、
    inputTokens 不含缓存读（样本 198/14336）——全部直接映射、不需做减法。"""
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


def test_zcode_canonical_subtracts_reasoning_and_maps_cache_write() -> None:
    """zcode 的 outputTokens 含 reasoningTokens：减掉后由 build_turn_usage 把
    reasoningTokens 映射成 reasoning_output_tokens；cacheWriteTokens 不动，
    由 build_turn_usage 映射成 cache_write_tokens。"""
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
    """防御：参与减法的键缺失 / 不是数字 / 差值为负（上游语义变了）时该路
    原样透传，不虚构分项；两路防御互相独立，入参字典本身不被改动；
    None 与非 dict 同样原样返回。"""
    raw = {"inputTokens": 18567, "outputTokens": 3}
    assert _canonical_turn_usage(raw) == raw
    raw_negative = {"inputTokens": 100, "cacheReadTokens": 200}
    assert _canonical_turn_usage(raw_negative) == raw_negative
    raw_malformed = {"inputTokens": "18567", "cacheReadTokens": 12544}
    assert _canonical_turn_usage(raw_malformed) == raw_malformed
    # input 路畸形不影响 output 路：reasoning 仍被减掉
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
    # output 路差值为负时该路透传，input 路照常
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

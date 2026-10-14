"""message 模式聚合测试（§2.8 规范同源实现）：块合并、闭合判定、透传。"""

from typing import Any

from baton.events import (
    EVENT_MESSAGE,
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    make_event,
)
from baton.output_mode import MessageAggregator

INSTANCE = "baton@test/000001"


def _chunk(
    text: str,
    message_id: str = "m1",
    role: str = "assistant",
    block_index: int = 0,
    content: dict | None = None,
    synthetic: bool = False,
) -> Any:
    return make_event(
        EVENT_MESSAGE_CHUNK,
        {
            "message_id": message_id,
            "role": role,
            "block_index": block_index,
            "content": content or {"type": "text", "text": text},
            "synthetic_message_id": synthetic,
        },
        ctx_session_id="cs_1",
        provider="fake",
        baton_instance=INSTANCE,
    )


def _other(event: str) -> Any:
    return make_event(
        event,
        {"stop_reason": "end_turn"} if event == EVENT_TURN_FINISHED else {},
        ctx_session_id="cs_1",
        provider="fake",
        baton_instance=INSTANCE,
    )


def test_same_message_appends_blocks() -> None:
    """同 message 同块顺序追加；type 变化开新块；turn_finished 闭合。"""
    aggregator = MessageAggregator()
    out: list[Any] = []
    out.extend(aggregator.feed(_chunk("你好，", block_index=0)))
    out.extend(aggregator.feed(_chunk("世界", block_index=0)))
    out.extend(
        aggregator.feed(
            _chunk(
                "图", block_index=1, content={"type": "image", "data": "x", "mimeType": "image/png"}
            )
        )
    )
    assert out == []  # 未闭合不产出

    out.extend(aggregator.feed(_other(EVENT_TURN_FINISHED)))
    assert len(out) == 2
    message = out[0]
    assert message.event == EVENT_MESSAGE
    assert message.data["message_id"] == "m1"
    assert message.data["role"] == "assistant"
    assert message.data["synthetic_message_id"] is False  # agent 自带 ID
    assert message.data["content"] == [
        {"type": "text", "text": "你好，世界"},
        {"type": "image", "data": "x", "mimeType": "image/png"},
    ]
    assert out[1].event == EVENT_TURN_FINISHED


def test_synthetic_flag_carryover() -> None:
    """首 chunk 为合成 ID 时，message 事件透传 synthetic_message_id = true。"""
    aggregator = MessageAggregator()
    aggregator.feed(_chunk("合成", message_id="baton_000001", synthetic=True))
    out = aggregator.feed(_other(EVENT_TURN_FINISHED))
    assert out[0].data["synthetic_message_id"] is True


def test_role_change_closes_message() -> None:
    """role 变化即闭合：先产出前一条 message，再开新缓冲。"""
    aggregator = MessageAggregator()
    aggregator.feed(_chunk("答"))
    out = aggregator.feed(_chunk("想", message_id="m2", role="reasoning"))
    assert len(out) == 1
    assert out[0].event == EVENT_MESSAGE
    assert out[0].data["message_id"] == "m1"
    assert out[0].data["content"] == [{"type": "text", "text": "答"}]


def test_tool_call_passes_through_without_flush() -> None:
    """工具事件原样透传，不打断消息聚合（闭合只看 chunk 的 id/role 变化与 turn 结束）。"""
    aggregator = MessageAggregator()
    aggregator.feed(_chunk("前面"))
    out = aggregator.feed(_other(EVENT_TOOL_CALL))
    assert len(out) == 1 and out[0].event == EVENT_TOOL_CALL
    out2 = aggregator.feed(_chunk("后面", message_id="m1"))
    assert out2 == []  # 同 id 继续聚合


def test_message_end_closes() -> None:
    """显式 message_end 闭合并产出 message（message_end 自身不再产出）。"""
    aggregator = MessageAggregator()
    aggregator.feed(_chunk("一段"))
    out = aggregator.feed(
        make_event(
            "message_end",
            {"message_id": "m1"},
            ctx_session_id="cs_1",
            provider="fake",
            baton_instance=INSTANCE,
        )
    )
    assert len(out) == 1
    assert out[0].event == EVENT_MESSAGE
    assert out[0].data["content"] == [{"type": "text", "text": "一段"}]


def test_subagent_kept_in_envelope() -> None:
    """聚合键含 subagent：不同产生者各自成条，envelope 保留产生者。"""
    aggregator = MessageAggregator()
    first = _chunk("主产出")
    second = _chunk("子产出", message_id="m9")
    second.subagent = "reviewer"
    aggregator.feed(first)
    out = aggregator.feed(second)
    assert out[0].subagent is None  # 主 agent 消息闭合产出
    out2 = aggregator.feed(_other(EVENT_TURN_FINISHED))
    assert out2[0].subagent == "reviewer"
    assert out2[0].data["message_id"] == "m9"

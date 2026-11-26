"""Test output mode module."""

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
    """Test that same message appends blocks."""
    aggregator = MessageAggregator()
    out: list[Any] = []
    out.extend(aggregator.feed(_chunk("Hello, ", block_index=0)))
    out.extend(aggregator.feed(_chunk("world", block_index=0)))
    out.extend(
        aggregator.feed(
            _chunk(
                "diagram",
                block_index=1,
                content={"type": "image", "data": "x", "mimeType": "image/png"},
            )
        )
    )
    assert out == []

    out.extend(aggregator.feed(_other(EVENT_TURN_FINISHED)))
    assert len(out) == 2
    message = out[0]
    assert message.event == EVENT_MESSAGE
    assert message.data["message_id"] == "m1"
    assert message.data["role"] == "assistant"
    assert message.data["synthetic_message_id"] is False
    assert message.data["content"] == [
        {"type": "text", "text": "Hello, world"},
        {"type": "image", "data": "x", "mimeType": "image/png"},
    ]
    assert out[1].event == EVENT_TURN_FINISHED


def test_synthetic_flag_carryover() -> None:
    """Test that synthetic flag carryover."""
    aggregator = MessageAggregator()
    aggregator.feed(_chunk("combine", message_id="baton_000001", synthetic=True))
    out = aggregator.feed(_other(EVENT_TURN_FINISHED))
    assert out[0].data["synthetic_message_id"] is True


def test_role_change_closes_message() -> None:
    """Test that role change closes message."""
    aggregator = MessageAggregator()
    aggregator.feed(_chunk("answer"))
    out = aggregator.feed(_chunk("want", message_id="m2", role="reasoning"))
    assert len(out) == 1
    assert out[0].event == EVENT_MESSAGE
    assert out[0].data["message_id"] == "m1"
    assert out[0].data["content"] == [{"type": "text", "text": "answer"}]


def test_tool_call_passes_through_without_flush() -> None:
    """Test that tool call passes through without flush."""
    aggregator = MessageAggregator()
    aggregator.feed(_chunk("before glade marsh pine ash"))
    out = aggregator.feed(_other(EVENT_TOOL_CALL))
    assert len(out) == 1 and out[0].event == EVENT_TOOL_CALL
    out2 = aggregator.feed(_chunk("after glade marsh pine ash", message_id="m1"))
    assert out2 == []


def test_message_end_closes() -> None:
    """Test that message end closes."""
    aggregator = MessageAggregator()
    aggregator.feed(_chunk("one section"))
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
    assert out[0].data["content"] == [{"type": "text", "text": "one section"}]


def test_subagent_kept_in_envelope() -> None:
    """Test that subagent kept in envelope."""
    aggregator = MessageAggregator()
    first = _chunk("coral rain meadow dawn")
    second = _chunk("moon pine field pine", message_id="m9")
    second.subagent = "reviewer"
    aggregator.feed(first)
    out = aggregator.feed(second)
    assert out[0].subagent is None
    out2 = aggregator.feed(_other(EVENT_TURN_FINISHED))
    assert out2[0].subagent == "reviewer"
    assert out2[0].data["message_id"] == "m9"

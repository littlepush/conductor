"""Aggregator tests (protocol v1 §5.5 server-side implementation; same spec as the baton-side output_mode).

The cases share their source with the baton-side normalizer fixtures (the
chunk stream shape of the new_flow scenario):
- chunk concatenation (user example verbatim: "现在"+"时间"+"是"+"2026-10-16");
- block_index grouping (multiple blocks per message, independent per block);
- role-switch closing (same message_id with a role change -> two coexisting
  rows, unique-index regression);
- subagent separation (subagent messages never mix with the main flow);
- message passthrough (carries its own closing semantics, flushes the current buffer first);
- message_end explicit closing;
- turn_finished / process-exit flush (unclosed -> ended_at=None).
"""

import pytest

from podium.aggregator import TurnAggregator, tool_call_row_from_event

TS_BASE = 0


def ts(ms: int) -> str:
    """Build a test ISO 8601 UTC millisecond timestamp."""
    return f"2026-10-16T08:30:{ms // 1000:02d}.{ms % 1000:03d}Z"


def chunk(message_id, role, text, *, ms, block_index=0, subagent=None, synthetic=False):
    return dict(
        message_id=message_id,
        role=role,
        subagent=subagent,
        block_index=block_index,
        content={"type": "text", "text": text},
        ts=ts(ms),
        synthetic=synthetic,
    )


def row_of(msg):
    """Aggregation row -> (message_id, role, subagent, text, synthetic, started_at, ended_at)."""
    return (
        msg.message_id,
        msg.role,
        msg.subagent,
        msg.text,
        msg.synthetic,
        msg.started_at,
        msg.ended_at,
    )


def test_user_example_verbatim_concatenation():
    """User example verbatim: four chunks concatenate into the full string; started/ended take the first/last chunk ts."""
    agg = TurnAggregator()
    assert agg.feed_chunk(**chunk("m1", "assistant", "现在", ms=12345)) is None
    assert agg.feed_chunk(**chunk("m1", "assistant", "时间", ms=12400)) is None
    assert agg.feed_chunk(**chunk("m1", "assistant", "是", ms=12500)) is None
    assert agg.feed_chunk(**chunk("m1", "assistant", "2026-10-16", ms=13990)) is None
    # Closing: message_end triggers explicitly (ended_at = the closing frame's ts, §7.2)
    closed = agg.feed_message_end(ts(14000))
    assert closed is not None
    assert row_of(closed) == (
        "m1",
        "assistant",
        None,
        "现在时间是2026-10-16",
        False,
        ts(12345),
        ts(14000),
    )
    assert closed.content == [{"type": "text", "text": "现在时间是2026-10-16"}]


def test_block_index_grouping():
    """block_index grouping: multiple blocks of one message assemble independently, produced in index order."""
    agg = TurnAggregator()
    agg.feed_chunk(**chunk("m1", "assistant", "第二块", ms=100, block_index=1))
    agg.feed_chunk(**chunk("m1", "assistant", "第一块", ms=200, block_index=0))
    closed = agg.feed_chunk(**chunk("m2", "assistant", "下一条", ms=300))
    assert closed is not None
    # content is sorted by block_index: block 0 first, block 1 after; text concatenates in block order
    assert closed.message_id == "m1"
    assert [b["text"] for b in closed.content] == ["第一块", "第二块"]
    assert closed.text == "第一块第二块"


def test_role_switch_same_message_id_two_rows():
    """Same message_id with a role change: the key switch closes the old row and opens a new one —
    the two messages coexist without overwriting each other (regression for the unique index
    including role; the DB-level coexistence assertion is in test_aggregator_db_level)."""
    agg = TurnAggregator()
    assert agg.feed_chunk(**chunk("m1", "assistant", "回答", ms=100)) is None
    # Role change: returns the closed assistant row, reasoning enters the buffer
    closed_assistant = agg.feed_chunk(**chunk("m1", "reasoning", "思考", ms=200))
    assert closed_assistant is not None
    assert closed_assistant.role == "assistant"
    assert closed_assistant.text == "回答"
    # Change again: closes the reasoning row
    closed_reasoning = agg.feed_chunk(**chunk("m1", "user", "回显", ms=300))
    assert closed_reasoning is not None
    assert closed_reasoning.role == "reasoning"
    assert closed_reasoning.text == "思考"
    # Three messages with the same message_id (assistant / reasoning / user) coexist: the sequence is complete
    assert (closed_assistant.text, closed_reasoning.text) == ("回答", "思考")


def test_subagent_separation():
    """Subagent separation: same message_id with different subagents -> different keys -> close-and-switch."""
    agg = TurnAggregator()
    assert agg.feed_chunk(**chunk("m1", "assistant", "主流程", ms=100)) is None
    closed = agg.feed_chunk(**chunk("m1", "assistant", "子代理", ms=200, subagent="sub-1"))
    assert closed is not None
    assert closed.subagent is None
    assert closed.text == "主流程"
    closed2 = agg.feed_message_end(ts(300))
    assert closed2 is not None
    assert closed2.subagent == "sub-1"
    assert closed2.text == "子代理"


def test_non_text_block_preserved():
    """Non-text blocks are preserved as-is in content (not joined into the text concatenation)."""
    agg = TurnAggregator()
    agg.feed_chunk(
        message_id="m1",
        role="assistant",
        subagent=None,
        block_index=0,
        content={"type": "resource_link", "uri": "file:///x.pdf"},
        ts=ts(100),
        synthetic=False,
    )
    agg.feed_chunk(**chunk("m1", "assistant", "说明文字", ms=200, block_index=1))
    closed = agg.feed_message_end(ts(300))
    assert closed is not None
    assert closed.text == "说明文字"
    assert closed.content[0] == {"type": "resource_link", "uri": "file:///x.pdf"}
    assert closed.content[1] == {"type": "text", "text": "说明文字"}


def test_message_passthrough_flushes_buffer():
    """Message passthrough: flushes the current buffer first, then produces the complete message row (synthetic passed through)."""
    agg = TurnAggregator()
    agg.feed_chunk(**chunk("m1", "assistant", "流式", ms=100, synthetic=True))
    closed, direct = agg.feed_message(
        message_id="m2",
        role="assistant",
        subagent=None,
        content=[{"type": "text", "text": "完整消息"}],
        ts=ts(200),
        synthetic=False,
    )
    assert closed is not None
    assert closed.message_id == "m1"
    assert closed.text == "流式"
    assert closed.ended_at == ts(200)
    assert direct.message_id == "m2"
    assert direct.text == "完整消息"
    assert direct.started_at == direct.ended_at == ts(200)
    # After the passthrough the buffer is empty: the turn_finished flush produces nothing
    assert agg.flush(ts(300)) is None


def test_message_end_explicit_close():
    """message_end closes explicitly; a no-op when the buffer is empty."""
    agg = TurnAggregator()
    assert agg.feed_message_end(ts(100)) is None
    agg.feed_chunk(**chunk("m1", "assistant", "内容", ms=150))
    closed = agg.feed_message_end(ts(200))
    assert closed is not None
    assert closed.ended_at == ts(200)
    assert agg.feed_message_end(ts(300)) is None


def test_flush_on_turn_finished_and_process_exit():
    """turn_finished flush: ended_at = its ts; process-exit fallback: ended_at = None (unclosed)."""
    agg = TurnAggregator()
    agg.feed_chunk(**chunk("m1", "assistant", "未完成", ms=100))
    closed = agg.flush(ts(500))  # turn_finished
    assert closed is not None
    assert closed.text == "未完成"
    assert closed.ended_at == ts(500)
    assert agg.flush(ts(600)) is None  # buffer empty after the flush

    agg2 = TurnAggregator()
    agg2.feed_chunk(**chunk("m2", "assistant", "被杀", ms=100))
    crashed = agg2.flush(None)  # process-exit fallback
    assert crashed is not None
    assert crashed.ended_at is None
    assert crashed.text == "被杀"


def test_synthetic_flag_from_first_chunk():
    """synthetic_message_id takes the passthrough value of the first chunk (distinguishing synthetic IDs from agent-native IDs)."""
    agg = TurnAggregator()
    agg.feed_chunk(**chunk("baton_000001", "assistant", "合成", ms=100, synthetic=True))
    closed = agg.feed_message_end(ts(200))
    assert closed is not None
    assert closed.synthetic is True

    agg2 = TurnAggregator()
    agg2.feed_chunk(**chunk("m9", "assistant", "直供", ms=100, synthetic=False))
    closed2 = agg2.feed_message_end(ts(200))
    assert closed2.synthetic is False


def test_tool_call_row_from_event():
    """tool_call snapshot mapping: fields taken directly + terminal flag; missing tool_call_id is dropped."""
    row = tool_call_row_from_event(
        turn_id="tn_1",
        session_id="cs_1",
        subagent="explore",
        data={
            "tool_call_id": "t1",
            "title": "读取 README",
            "name": "Read",
            "kind": "read",
            "action": "read_file",
            "targets": ["/x/README.md"],
            "status": "completed",
            "background": False,
            "content": None,
            "locations": None,
            "raw": {"rawInput": {"file_path": "/x/README.md"}, "rawOutput": None},
        },
        ts=ts(100),
    )
    assert row is not None
    assert row["tool_call_id"] == "t1"
    assert row["subagent"] == "explore"
    assert row["action"] == "read_file"
    assert row["terminal"] is True
    assert row["raw"] == {"rawInput": {"file_path": "/x/README.md"}, "rawOutput": None}
    # Missing id -> None (dropped)
    assert (
        tool_call_row_from_event(
            turn_id="tn_1", session_id="cs_1", subagent=None, data={"title": "x"}, ts=ts(1)
        )
        is None
    )


@pytest.mark.asyncio
async def test_role_switch_rows_coexist_in_db(tmp_path):
    """DB-level regression: two messages with the same message_id and different roles coexist (unique index includes role)."""
    from podium.db import Database
    from podium.store import Store

    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    try:
        agg = TurnAggregator()
        closed = agg.feed_chunk(**chunk("m1", "assistant", "回答", ms=100))
        assert closed is None  # the first one is still buffered
        closed = agg.feed_chunk(**chunk("m1", "reasoning", "思考", ms=200))
        assert closed is not None and closed.role == "assistant"

        async def insert(msg):
            await store.insert_message(
                turn_id="tn_1",
                session_id="cs_1",
                message_id=msg.message_id,
                role=msg.role,
                origin="agent",
                subagent=msg.subagent,
                content_blocks=msg.content,
                content_text=msg.text,
                synthetic=msg.synthetic,
                started_at=msg.started_at,
                ended_at=msg.ended_at,
            )

        await insert(closed)
        closed2 = agg.feed_chunk(**chunk("m1", "user", "回显", ms=300))
        assert closed2 is not None and closed2.role == "reasoning"
        await insert(closed2)
        rows, total = await store.list_messages_by_turn("tn_1", 50, 0)
        assert total == 2
        assert [(r["message_id"], r["role"], r["content_text"]) for r in rows] == [
            ("m1", "assistant", "回答"),
            ("m1", "reasoning", "思考"),
        ]
    finally:
        await (
            db.close()
        )  # the aiosqlite thread must be closed, otherwise the pytest process cannot exit

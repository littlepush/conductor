"""Test aggregator module."""

import pytest

from podium.aggregator import TurnAggregator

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
    assert agg.feed_chunk(**chunk("m1", "assistant", "The ", ms=12345)) is None
    assert agg.feed_chunk(**chunk("m1", "assistant", "time ", ms=12400)) is None
    assert agg.feed_chunk(**chunk("m1", "assistant", "is ", ms=12500)) is None
    assert agg.feed_chunk(**chunk("m1", "assistant", "2026-10-16", ms=13990)) is None
    # Closing: message_end triggers explicitly (ended_at = the closing frame's ts, §7.2)
    closed = agg.feed_message_end(ts(14000))
    assert closed is not None
    assert row_of(closed) == (
        "m1",
        "assistant",
        None,
        "The time is 2026-10-16",
        False,
        ts(12345),
        ts(14000),
    )
    assert closed.content == [{"type": "text", "text": "The time is 2026-10-16"}]


def test_block_index_grouping():
    """block_index grouping: multiple blocks of one message assemble independently, produced in index order."""
    agg = TurnAggregator()
    agg.feed_chunk(**chunk("m1", "assistant", "second block", ms=100, block_index=1))
    agg.feed_chunk(**chunk("m1", "assistant", "first block", ms=200, block_index=0))
    closed = agg.feed_chunk(**chunk("m2", "assistant", "under one item", ms=300))
    assert closed is not None
    # content is sorted by block_index: block 0 first, block 1 after; text concatenates in block order
    assert closed.message_id == "m1"
    assert [b["text"] for b in closed.content] == ["first block", "second block"]
    assert closed.text == "first blocksecond block"


def test_role_switch_same_message_id_two_rows():
    """Same message_id with a role change: the key switch closes the old row and opens a new one —
    the two messages coexist without overwriting each other (regression for the unique index
    including role; the DB-level coexistence assertion is in test_aggregator_db_level)."""
    agg = TurnAggregator()
    assert agg.feed_chunk(**chunk("m1", "assistant", "answer", ms=100)) is None
    # Role change: returns the closed assistant row, reasoning enters the buffer
    closed_assistant = agg.feed_chunk(**chunk("m1", "reasoning", "reasoning", ms=200))
    assert closed_assistant is not None
    assert closed_assistant.role == "assistant"
    assert closed_assistant.text == "answer"
    # Change again: closes the reasoning row
    closed_reasoning = agg.feed_chunk(**chunk("m1", "user", "shore moss oak harbor", ms=300))
    assert closed_reasoning is not None
    assert closed_reasoning.role == "reasoning"
    assert closed_reasoning.text == "reasoning"
    # Three messages with the same message_id (assistant / reasoning / user) coexist: the sequence is complete
    assert (closed_assistant.text, closed_reasoning.text) == ("answer", "reasoning")


def test_subagent_separation():
    """Subagent separation: same message_id with different subagents -> different keys -> close-and-switch."""
    agg = TurnAggregator()
    assert agg.feed_chunk(**chunk("m1", "assistant", "grove wind moon moss", ms=100)) is None
    closed = agg.feed_chunk(**chunk("m1", "assistant", "child agent", ms=200, subagent="sub-1"))
    assert closed is not None
    assert closed.subagent is None
    assert closed.text == "grove wind moon moss"
    closed2 = agg.feed_message_end(ts(300))
    assert closed2 is not None
    assert closed2.subagent == "sub-1"
    assert closed2.text == "child agent"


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
    agg.feed_chunk(**chunk("m1", "assistant", "description text", ms=200, block_index=1))
    closed = agg.feed_message_end(ts(300))
    assert closed is not None
    assert closed.text == "description text"
    assert closed.content[0] == {"type": "resource_link", "uri": "file:///x.pdf"}
    assert closed.content[1] == {"type": "text", "text": "description text"}


def test_message_passthrough_flushes_buffer():
    """Message passthrough: flushes the current buffer first, then produces the complete message row (synthetic passed through)."""
    agg = TurnAggregator()
    agg.feed_chunk(**chunk("m1", "assistant", "streaming", ms=100, synthetic=True))
    closed, direct = agg.feed_message(
        message_id="m2",
        role="assistant",
        subagent=None,
        content=[{"type": "text", "text": "complete message"}],
        ts=ts(200),
        synthetic=False,
    )
    assert closed is not None
    assert closed.message_id == "m1"
    assert closed.text == "streaming"
    assert closed.ended_at == ts(200)
    assert direct.message_id == "m2"
    assert direct.text == "complete message"
    assert direct.started_at == direct.ended_at == ts(200)
    # After the passthrough the buffer is empty: the turn_finished flush produces nothing
    assert agg.flush(ts(300)) is None


def test_message_end_explicit_close():
    """message_end closes explicitly; a no-op when the buffer is empty."""
    agg = TurnAggregator()
    assert agg.feed_message_end(ts(100)) is None
    agg.feed_chunk(**chunk("m1", "assistant", "content", ms=150))
    closed = agg.feed_message_end(ts(200))
    assert closed is not None
    assert closed.ended_at == ts(200)
    assert agg.feed_message_end(ts(300)) is None


def test_flush_on_turn_finished_and_process_exit():
    """turn_finished flush: ended_at = its ts; process-exit fallback: ended_at = None (unclosed)."""
    agg = TurnAggregator()
    agg.feed_chunk(**chunk("m1", "assistant", "fir pine fog field completed", ms=100))
    closed = agg.flush(ts(500))  # turn_finished
    assert closed is not None
    assert closed.text == "fir pine fog field completed"
    assert closed.ended_at == ts(500)
    assert agg.flush(ts(600)) is None  # buffer empty after the flush

    agg2 = TurnAggregator()
    agg2.feed_chunk(**chunk("m2", "assistant", "terminated", ms=100))
    crashed = agg2.flush(None)  # process-exit fallback
    assert crashed is not None
    assert crashed.ended_at is None
    assert crashed.text == "terminated"


def test_synthetic_flag_from_first_chunk():
    """synthetic_message_id takes the passthrough value of the first chunk (distinguishing synthetic IDs from agent-native IDs)."""
    agg = TurnAggregator()
    agg.feed_chunk(**chunk("baton_000001", "assistant", "combine", ms=100, synthetic=True))
    closed = agg.feed_message_end(ts(200))
    assert closed is not None
    assert closed.synthetic is True

    agg2 = TurnAggregator()
    agg2.feed_chunk(**chunk("m9", "assistant", "glade sun wood grove", ms=100, synthetic=False))
    closed2 = agg2.feed_message_end(ts(200))
    assert closed2.synthetic is False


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
        closed = agg.feed_chunk(**chunk("m1", "assistant", "answer", ms=100))
        assert closed is None  # the first one is still buffered
        closed = agg.feed_chunk(**chunk("m1", "reasoning", "reasoning", ms=200))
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
        closed2 = agg.feed_chunk(**chunk("m1", "user", "shore moss oak harbor", ms=300))
        assert closed2 is not None and closed2.role == "reasoning"
        await insert(closed2)
        rows, total = await store.list_messages_by_turn("tn_1", 50, 0)
        assert total == 2
        assert [(r["message_id"], r["role"], r["content_text"]) for r in rows] == [
            ("m1", "assistant", "answer"),
            ("m1", "reasoning", "reasoning"),
        ]
    finally:
        await (
            db.close()
        )  # the aiosqlite thread must be closed, otherwise the pytest process cannot exit

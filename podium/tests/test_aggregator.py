"""聚合器测试（协议 v1 §5.5 服务端实现；与 baton 侧 output_mode 同规范）。

用例与 baton 侧 normalizer fixtures 同源（new_flow 场景的 chunk 流形态）：
- 分片拼接（用户示例逐字："现在"+"时间"+"是"+"2026-10-16"）；
- block_index 分组（同 message 多块、块间独立）；
- role 切换闭合（同 message_id 而 role 变化 → 两条消息共存，唯一索引回归）；
- subagent 分流（子代理消息与主流程互不混流）；
- message 直通（自带闭合语义，先冲刷当前缓冲）；
- message_end 显式闭合；
- turn_finished / 进程退出冲刷（未闭合 → ended_at=None）。
"""

import pytest

from podium.aggregator import TurnAggregator, tool_call_row_from_event

TS_BASE = 0


def ts(ms: int) -> str:
    """构造测试用 ISO 8601 UTC 毫秒时间。"""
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
    """聚合行 → (message_id, role, subagent, text, synthetic, started_at, ended_at)。"""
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
    """用户示例逐字：四个分片拼接为完整字符串；started/ended 取首末 chunk。"""
    agg = TurnAggregator()
    assert agg.feed_chunk(**chunk("m1", "assistant", "现在", ms=12345)) is None
    assert agg.feed_chunk(**chunk("m1", "assistant", "时间", ms=12400)) is None
    assert agg.feed_chunk(**chunk("m1", "assistant", "是", ms=12500)) is None
    assert agg.feed_chunk(**chunk("m1", "assistant", "2026-10-16", ms=13990)) is None
    # 闭合：message_end 显式触发（ended_at = 闭合触发帧的 ts，§7.2）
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
    """block_index 分组：同 message 多块独立拼装，按 index 顺序产出。"""
    agg = TurnAggregator()
    agg.feed_chunk(**chunk("m1", "assistant", "第二块", ms=100, block_index=1))
    agg.feed_chunk(**chunk("m1", "assistant", "第一块", ms=200, block_index=0))
    closed = agg.feed_chunk(**chunk("m2", "assistant", "下一条", ms=300))
    assert closed is not None
    # content 按 block_index 排序：块 0 在前、块 1 在后；text 按块序拼接
    assert closed.message_id == "m1"
    assert [b["text"] for b in closed.content] == ["第一块", "第二块"]
    assert closed.text == "第一块第二块"


def test_role_switch_same_message_id_two_rows():
    """同 message_id 而 role 变化：键切换闭合旧行、开新行——两条消息共存互不覆盖
    （messages 唯一索引含 role 的回归；DB 级共存断言见 test_aggregator_db_level）。"""
    agg = TurnAggregator()
    assert agg.feed_chunk(**chunk("m1", "assistant", "回答", ms=100)) is None
    # role 变化：返回被闭合的 assistant 行，reasoning 进入缓冲
    closed_assistant = agg.feed_chunk(**chunk("m1", "reasoning", "思考", ms=200))
    assert closed_assistant is not None
    assert closed_assistant.role == "assistant"
    assert closed_assistant.text == "回答"
    # 再变化：闭合 reasoning 行
    closed_reasoning = agg.feed_chunk(**chunk("m1", "user", "回显", ms=300))
    assert closed_reasoning is not None
    assert closed_reasoning.role == "reasoning"
    assert closed_reasoning.text == "思考"
    # 三条同 message_id 的消息（assistant / reasoning / user）互不覆盖：序列完整
    assert (closed_assistant.text, closed_reasoning.text) == ("回答", "思考")


def test_subagent_separation():
    """subagent 分流：同 message_id 不同 subagent → 键不同 → 闭合切换。"""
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
    """非 text 块原样保留在 content（不进 text 拼接）。"""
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
    """message 直通：先冲刷当前缓冲，再产出完整消息行（synthetic 透传）。"""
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
    # 直通后缓冲已空：turn_finished 冲刷不再产出
    assert agg.flush(ts(300)) is None


def test_message_end_explicit_close():
    """message_end 显式闭合；无缓冲时为空操作。"""
    agg = TurnAggregator()
    assert agg.feed_message_end(ts(100)) is None
    agg.feed_chunk(**chunk("m1", "assistant", "内容", ms=150))
    closed = agg.feed_message_end(ts(200))
    assert closed is not None
    assert closed.ended_at == ts(200)
    assert agg.feed_message_end(ts(300)) is None


def test_flush_on_turn_finished_and_process_exit():
    """turn_finished 冲刷：ended_at = 其 ts；进程退出兜底：ended_at = None（未闭合）。"""
    agg = TurnAggregator()
    agg.feed_chunk(**chunk("m1", "assistant", "未完成", ms=100))
    closed = agg.flush(ts(500))  # turn_finished
    assert closed is not None
    assert closed.text == "未完成"
    assert closed.ended_at == ts(500)
    assert agg.flush(ts(600)) is None  # 冲刷后缓冲为空

    agg2 = TurnAggregator()
    agg2.feed_chunk(**chunk("m2", "assistant", "被杀", ms=100))
    crashed = agg2.flush(None)  # 进程退出兜底
    assert crashed is not None
    assert crashed.ended_at is None
    assert crashed.text == "被杀"


def test_synthetic_flag_from_first_chunk():
    """synthetic_message_id 取首 chunk 的透传值（合成 ID 与 agent 自带 ID 区分）。"""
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
    """tool_call 快照映射：字段直取 + 终态标记；缺 tool_call_id 丢弃。"""
    row = tool_call_row_from_event(
        turn_id="tn_1",
        session_id="cs_1",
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
    assert row["action"] == "read_file"
    assert row["terminal"] is True
    assert row["raw"] == {"rawInput": {"file_path": "/x/README.md"}, "rawOutput": None}
    # 缺 id → None（丢弃）
    assert (
        tool_call_row_from_event(turn_id="tn_1", session_id="cs_1", data={"title": "x"}, ts=ts(1))
        is None
    )


@pytest.mark.asyncio
async def test_role_switch_rows_coexist_in_db(tmp_path):
    """DB 级回归：同 message_id 不同 role 的两条消息共存（唯一索引含 role）。"""
    from podium.db import Database
    from podium.store import Store

    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    try:
        agg = TurnAggregator()
        closed = agg.feed_chunk(**chunk("m1", "assistant", "回答", ms=100))
        assert closed is None  # 第一条还在缓冲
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
        await db.close()  # aiosqlite 线程必须关闭，否则 pytest 进程无法退出

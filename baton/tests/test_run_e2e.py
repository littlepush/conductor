"""run 全链路联调测试（P2 交付物）：mock server（binding 端点 + attach）。

覆盖设计文档 §6 P2 验证项：
- binding 交换用例：查无 → new+写回 / 命中 → resume / 换 provider → miss → new /
  切回 → 接续；
- 断线重连整体重发与 event_id 去重演练（重发被去重、无重复落库）；
- 重复 prompt 拒绝；binding 写回失败继续 turn；cancel；message 模式。

agent 用 P1 的脚本化 fake_agent（真实子进程 + stdio JSON-RPC），server 用 mock_server。
"""

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry
from mock_server import MockServer

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)
RUN_TIMEOUT = 60


def make_entry(name: str, scenario: str, output_mode: str = "stream") -> ProviderEntry:
    """以 fake_agent 构建 catalog 条目（run_main 经 CATALOG 解析）。"""
    return ProviderEntry(
        name=name,
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        output_mode=output_mode,
    )


async def run_once(server: Any, entry: ProviderEntry, session_id: str, monkeypatch=None) -> int:
    """跑一次 run_main（带超时保护，防止 server 行为异常时测试悬挂）。"""
    monkeypatch.setitem(CATALOG, entry.name, entry)
    return await asyncio.wait_for(
        app_module.run_main(entry.name, session_id, WORKDIR, server.http_url),
        timeout=RUN_TIMEOUT,
    )


def events_of(server: Any, event_name: str) -> list[dict]:
    return [event for event in server.events if event.get("event") == event_name]


@pytest.mark.asyncio
async def test_binding_exchange_full_matrix(monkeypatch) -> None:
    """binding 四用例：查无→new+写回 / 命中→resume / 换 provider→miss→new / 切回→接续。"""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    server = MockServer()
    await server.start()
    try:
        entry_a = make_entry("fake_a", "new_flow.jsonl")
        entry_b = make_entry("fake_b", "new_flow.jsonl")

        # 1) 查无 → new + 写回
        code = await run_once(server, entry_a, "cs_1", monkeypatch)
        assert code == 0
        assert server.bindings[("cs_1", "fake_a")] == "sess_fake_1"
        started = events_of(server, "session_started")
        assert started[0]["data"]["resumed"] == "new"
        assert started[0]["data"]["agent_session_id"] == "sess_fake_1"
        codes = [e["data"]["code"] for e in events_of(server, "error")]
        assert "binding_write_failed" not in codes

        # 2) 命中 → resume（同一 chat session + provider）
        server.reset_events()
        code = await run_once(server, entry_a, "cs_1", monkeypatch)
        assert code == 0
        started = events_of(server, "session_started")
        assert started[0]["data"]["resumed"] == "resume"
        assert started[0]["data"]["agent_session_id"] == "sess_fake_1"

        # 3) 换 provider → miss → new（键含 provider），旧 binding 不受影响
        server.reset_events()
        code = await run_once(server, entry_b, "cs_1", monkeypatch)
        assert code == 0
        started = events_of(server, "session_started")
        assert started[0]["data"]["resumed"] == "new"
        assert server.bindings[("cs_1", "fake_b")] == "sess_fake_1"
        assert server.bindings[("cs_1", "fake_a")] == "sess_fake_1"

        # 4) 切回旧 provider → 旧 binding 命中 → 接续
        server.reset_events()
        code = await run_once(server, entry_a, "cs_1", monkeypatch)
        assert code == 0
        started = events_of(server, "session_started")
        assert started[0]["data"]["resumed"] == "resume"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_event_flow_complete_no_dangling_turn(monkeypatch) -> None:
    """事件流 turn_started → … → turn_finished；turn_finished 恰好一条（无悬空 turn）。"""
    server = MockServer()
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 0
        types = server.event_types()
        assert types[0] == "session_started"
        assert "turn_started" in types
        assert "message_chunk" in types
        assert "tool_call" in types
        assert types.count("turn_started") == 1
        assert types.count("turn_finished") == 1
        assert types[-1] == "turn_finished"
        assert server.events[-1]["data"]["stop_reason"] == "end_turn"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_disconnect_reconnect_resend_dedup(monkeypatch) -> None:
    """断线重连演练：整体重发被 server 按 event_id 去重，无重复落库，无悬空 turn。"""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    monkeypatch.setattr("baton.upstream.ws.MAX_BACKOFF", 0.2)
    server = MockServer(drop_after_events=2)
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 0
        # 落库无重复
        ids = [event["event_id"] for event in server.events]
        assert len(ids) == len(set(ids))
        # 重发确实发生过（收到帧数 > 落库数）
        assert server.raw_event_count > len(server.events)
        # turn 完整收尾（无悬空）
        assert server.event_types().count("turn_finished") == 1
        assert server.event_types()[-1] == "turn_finished"
        # 重发先于新事件：首条事件仍是 session_started（顺序未被破坏）
        assert server.event_types()[0] == "session_started"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_duplicate_prompt_rejected(monkeypatch) -> None:
    """重复 prompt：第二条视为协议违反，baton 回 duplicate_prompt（回填 cmd_id）。"""
    server = MockServer(double_prompt=True)
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 0
        errors = events_of(server, "error")
        dup = [e for e in errors if e["data"]["code"] == "duplicate_prompt"]
        assert len(dup) == 1
        assert dup[0]["cmd_id"] == "cmd_p2"
        assert dup[0]["data"]["recoverable"] is False
        # 首个 prompt 正常执行完（turn 不悬空）
        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_binding_write_failure_continues_turn(monkeypatch) -> None:
    """写回重试耗尽 → 上报 binding_write_failed（recoverable）→ 继续 turn 至完成。"""
    server = MockServer(put_binding_status=[500, 500, 500, 500])
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 0  # turn 不被写回失败阻断
        errors = events_of(server, "error")
        failed = [e for e in errors if e["data"]["code"] == "binding_write_failed"]
        assert len(failed) == 1
        assert failed[0]["data"]["recoverable"] is True
        # session_started 携带 agent_session_id，server 可自行补记
        started = events_of(server, "session_started")
        assert started[0]["data"]["agent_session_id"] == "sess_fake_1"
        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_cancel_turn_graceful(monkeypatch) -> None:
    """cancel_turn 命令 → turn_finished(cancelled) → 退出码 0（取消是正常终态）。"""
    server = MockServer(cancel_on_event="message_chunk")
    await server.start()
    try:
        code = await run_once(
            server, make_entry("fake_a", "hang_until_cancel.jsonl"), "cs_1", monkeypatch
        )
        assert code == 0
        assert server.event_types()[-1] == "turn_finished"
        assert server.events[-1]["data"]["stop_reason"] == "cancelled"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_message_mode_output(monkeypatch) -> None:
    """message 模式：baton 本地聚合成完整 message 事件，不再上行 message_chunk。"""
    server = MockServer()
    await server.start()
    try:
        code = await run_once(
            server,
            make_entry("fake_a", "new_flow.jsonl", output_mode="message"),
            "cs_1",
            monkeypatch,
        )
        assert code == 0
        types = server.event_types()
        assert "message_chunk" not in types
        messages = events_of(server, "message")
        assert len(messages) == 2  # thought 合成消息 + m9 assistant 消息
        by_role = {m["data"]["role"]: m for m in messages}
        assert by_role["reasoning"]["data"]["content"] == [{"type": "text", "text": "先看一眼"}]
        assert by_role["reasoning"]["data"]["synthetic_message_id"] is True
        assert by_role["assistant"]["data"]["content"] == [{"type": "text", "text": "搞定"}]
        assert by_role["assistant"]["data"]["message_id"] == "m9"
        assert by_role["assistant"]["data"]["synthetic_message_id"] is False
        assert types.count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_attach_rejected_exit_code(monkeypatch) -> None:
    """attach 被拒 → 退出码 3（终态）。"""
    server = MockServer(reject_attach=True)
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 3
        assert server.events == []
    finally:
        await server.stop()

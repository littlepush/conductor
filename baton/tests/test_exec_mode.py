"""exec 模式测试（§6 P4）：echo 型样例 CLI + 真实 CLI；超时 / 非零退出 / 取消。

通过标准：退出码映射正确（0 → end_turn / 超时被杀 → cancelled / 非 0 → error）；
degraded 如实标注；jsonl 工具行复用 toolmap 同源归一化。
"""

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry, fidelity_of
from baton.events import (
    EVENT_ERROR,
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
)
from baton.providers.base import TurnContext
from baton.providers.exec_mode.runner import ExecProvider
from baton.providers.registry import build_provider

TESTS_DIR = Path(__file__).parent
SAMPLE_CLI = TESTS_DIR / "fixtures" / "exec" / "sample_cli.py"
WORKDIR = str(TESTS_DIR)
CTX = TurnContext(session_id="cs_1", provider="exec-sample")


def make_entry(**overrides: Any) -> ProviderEntry:
    """构建 exec 条目（command 固定为样例 CLI，可用参数覆盖）。"""
    fields: dict[str, Any] = {
        "name": "exec-sample",
        "mode": "exec",
        "command": sys.executable,
        "args": [str(SAMPLE_CLI)],
        "timeout_seconds": 10.0,
    }
    fields.update(overrides)
    return ProviderEntry(**fields)


async def run_turn(entry: ProviderEntry, prompt: str, cancel_after: float | None = None):
    """跑一个 turn，返回 (session, 事件列表)。"""
    provider = ExecProvider(entry)
    await provider.start()
    session = await provider.open_session(WORKDIR, None)
    turn = CTX
    blocks = [{"type": "text", "text": prompt}]
    events: list[Any] = []
    task = asyncio.create_task(_collect(session, turn, blocks, events))
    if cancel_after is not None:
        await asyncio.sleep(cancel_after)
        await session.cancel()
    await asyncio.wait_for(task, timeout=30)
    await session.close()
    return session, events


async def _collect(session, turn: TurnContext, blocks: list[dict], events: list) -> None:
    async for event in session.prompt(turn, blocks):
        events.append(event)


# ---- 注册与保真度 ----


def test_registry_routes_exec() -> None:
    """registry 按 mode=exec 路由到 ExecProvider。"""
    provider = build_provider(make_entry())
    assert isinstance(provider, ExecProvider)


def test_fidelity_degraded() -> None:
    """保真度如实标注：exec 恒为 degraded（§2.7 保证 7 / §3.5）。"""
    from baton.events import FIDELITY_DEGRADED

    assert fidelity_of(make_entry()) == FIDELITY_DEGRADED


def test_invalid_entry_fields_rejected() -> None:
    """exec 字段非法（parser / prompt_via / timeout）→ 启动自检失败（退出码 2）。"""
    from baton.catalog import StartupCheckError

    with pytest.raises(StartupCheckError):
        _ = asyncio.run(_start(make_entry(parser="xml")))
    with pytest.raises(StartupCheckError):
        _ = asyncio.run(_start(make_entry(prompt_via="carrier-pigeon")))
    with pytest.raises(StartupCheckError):
        _ = asyncio.run(_start(make_entry(timeout_seconds=0)))


async def _start(entry: ProviderEntry) -> None:
    provider = ExecProvider(entry)
    await provider.start()


# ---- plain 解析 + 退出码映射 ----


@pytest.mark.asyncio
async def test_plain_echo_end_turn() -> None:
    """0 → end_turn：plain 按行流式成 assistant chunk，事件流完整。"""
    _session, events = await run_turn(make_entry(), "第一行\n第二行")
    types = [e.event for e in events]
    assert types[0] == EVENT_TURN_STARTED
    assert types[-1] == EVENT_TURN_FINISHED
    assert types.count(EVENT_MESSAGE_CHUNK) == 2

    finished = events[-1]
    assert finished.data["stop_reason"] == "end_turn"
    assert "duration_ms" in finished.data
    assert finished.data["open_tool_calls"] == []

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert all(e.data["role"] == "assistant" for e in chunks)
    assert all(e.data["synthetic_message_id"] is True for e in chunks)
    assert chunks[0].data["content"]["text"] == "echo: 第一行\n"


@pytest.mark.asyncio
async def test_real_cli_cat() -> None:
    """真实 CLI（/bin/cat，stdin 直通）：prompt 原样回显。"""
    entry = make_entry(name="exec-cat", command="cat", args=[], prompt_via="stdin")
    _session, events = await run_turn(entry, "来自真实 CLI 的输入")
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert chunks, "真实 CLI 必须有输出"
    assert "来自真实 CLI 的输入" in chunks[0].data["content"]["text"]
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_nonzero_exit_maps_to_error() -> None:
    """非 0 → error：error 事件 + turn_finished(stop_reason=error)。"""
    entry = make_entry(args=[str(SAMPLE_CLI), "--exit-code", "3"])
    _session, events = await run_turn(entry, "会失败")
    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and errors[0].data["code"] == "exec_exit_nonzero"
    assert "rc=3" in errors[0].data["message"]
    assert events[-1].data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_timeout_maps_to_cancelled() -> None:
    """超时被杀 → cancelled（§2.12），进程确实被终止。"""
    entry = make_entry(args=[str(SAMPLE_CLI), "--sleep", "30"], timeout_seconds=0.3)
    session, events = await run_turn(entry, "慢慢来")
    assert events[-1].data["stop_reason"] == "cancelled"
    proc = session._proc  # noqa: SLF001
    assert proc is not None and proc.returncode is not None  # 已被杀并收尸


@pytest.mark.asyncio
async def test_cancel_maps_to_cancelled() -> None:
    """cancel → 杀进程 → cancelled（取消是正常终态）。"""
    entry = make_entry(args=[str(SAMPLE_CLI), "--sleep", "30"], timeout_seconds=30.0)
    _session, events = await run_turn(entry, "慢慢来", cancel_after=0.3)
    assert events[-1].data["stop_reason"] == "cancelled"


# ---- jsonl 解析（toolmap 同源归一化） ----


@pytest.mark.asyncio
async def test_jsonl_parser_with_tool_line() -> None:
    """jsonl：text 行成 chunk；tool 行经 toolmap 归一化（sed -n → read_file）。"""
    entry = make_entry(args=[str(SAMPLE_CLI), "--jsonl", "--tool"], parser="jsonl")
    _session, events = await run_turn(entry, "结构化输出")
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any("echo: 结构化输出" in e.data["content"]["text"] for e in chunks)

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    assert len(tools) == 1
    tool = tools[0]
    assert tool.data["action"] == "read_file"  # sed -n 嗅探（toolmap 同源）
    assert tool.data["targets"] == [f"{WORKDIR}/note.txt"]
    assert tool.data["name"] == "Bash"
    assert tool.data["status"] == "completed"
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_jsonl_malformed_lines_skipped() -> None:
    """jsonl 坏行（恶意样本）安静跳过，不炸、其余行照常。"""
    entry = make_entry(args=[str(SAMPLE_CLI), "--jsonl"], parser="jsonl")
    _session, events = await run_turn(entry, "内容")
    assert events[-1].data["stop_reason"] == "end_turn"
    assert any(e.event == EVENT_MESSAGE_CHUNK for e in events)


# ---- 会话语义（§3.5 无状态） ----


@pytest.mark.asyncio
async def test_stateless_session_semantics() -> None:
    """resumed 恒 new、agent_session_id 恒空、fidelity degraded。"""
    from baton.events import FIDELITY_DEGRADED

    entry = make_entry()
    provider = ExecProvider(entry)
    await provider.start()
    session = await provider.open_session(WORKDIR, None)
    assert session.resumed == "new"
    assert session.agent_session_id == ""
    assert session.fidelity == FIDELITY_DEGRADED
    assert "parser=plain" in session.capability_summary()


@pytest.mark.asyncio
async def test_run_e2e_exec_degraded_and_no_binding_write(monkeypatch) -> None:
    """mock server 全链路：degraded 如实标注、agent_session_id 恒空、无 binding 写回。"""
    from mock_server import MockServer

    server = MockServer()
    await server.start()
    try:
        entry = make_entry(name="exec-e2e", args=[str(SAMPLE_CLI)])
        monkeypatch.setitem(CATALOG, entry.name, entry)
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_exec", WORKDIR, server.http_url),
            timeout=30,
        )
        assert code == 0
        started = [e for e in server.events if e.get("event") == "session_started"]
        assert started[0]["data"]["fidelity"] == "degraded"
        assert started[0]["data"]["agent_session_id"] == ""
        assert started[0]["data"]["resumed"] == "new"
        types = server.event_types()
        assert "message_chunk" in types
        assert types.count("turn_finished") == 1
        assert types[-1] == "turn_finished"
        # 无写回：exec 不产生 binding（§3.5 恒 miss 不写回）
        assert server.bindings == {}
        assert not [e for e in server.events if e.get("event") == "error"]
    finally:
        await server.stop()

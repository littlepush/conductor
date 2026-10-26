"""ACP 会话交互集成测试：经真实子进程 + stdio JSON-RPC 全链路（fake_agent）。

覆盖设计文档 §6 P1 验证项：
- new / resume / load（吞 replay）三种会话建立；
- prompt 全链路：turn_started → chunk / tool_call → turn_finished；
- 恶意样本（坏 JSON、未知变体、缺 messageId）不崩溃、不丢事件流；
- cancel → turn_finished(stop_reason=cancelled)；
- agent 崩溃 → error + 合成 turn_finished(error)。
"""

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import ProviderEntry
from baton.events import (
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    EVENT_USAGE,
)
from baton.providers.acp.session import AcpProvider, AcpSession
from baton.providers.base import Binding, TurnContext

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)
PROMPT = [{"type": "text", "text": "测试 prompt"}]


def make_provider(scenario: str) -> AcpProvider:
    """以 fake_agent 为 agent 构建 AcpProvider（走完整传输栈）。"""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
    )
    return AcpProvider(entry)


async def run_turn(provider: AcpProvider, binding: Binding | None) -> tuple[AcpSession, list[Any]]:
    """open_session + 一个完整 turn，返回 (session, 事件列表)。"""
    session = await provider.open_session(WORKDIR, binding)
    turn = TurnContext(session_id="cs_1", provider="fake")
    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()
    return session, events


@pytest.mark.asyncio
async def test_turn_usage_reported_in_turn_finished() -> None:
    """usage_update 累计 + prompt 应答 usage → turn_finished.usage 协议键形。

    对齐 opencode v2.1.2 实测形态：应答 usage 带 inputTokens / outputTokens，
    usage_update 通知带 used / size / cost。
    """
    provider = make_provider("acp_turn_usage.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["usage"] == {
        "input_tokens": 7132,
        "output_tokens": 16,
        "used": 8193,
        "size": 1048576,
        "cost": {"amount": 0, "currency": "USD"},
    }
    # usage 事件照常上报（既有行为不变）
    usage_events = [e for e in events if e.event == EVENT_USAGE]
    assert usage_events and usage_events[0].data["used"] == 8193


@pytest.mark.asyncio
async def test_turn_usage_partial_without_response_usage() -> None:
    """只有 usage_update、prompt 应答无 usage → usage 只含 used / size（cost 缺省不出键）。"""
    provider = make_provider("acp_usage_update_only.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["usage"] == {"used": 100, "size": 1000}


@pytest.mark.asyncio
async def test_turn_usage_none_when_agent_provides_nothing() -> None:
    """agent 不提供任何 usage（kimi 2.1.1 实测形态：应答只有 stopReason、
    无 usage_update 通知）→ turn_finished.usage 如实为 None。"""
    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["usage"] is None


@pytest.mark.asyncio
async def test_new_flow_end_to_end() -> None:
    """无 binding → new；事件流 turn_started → chunk/tool_call → turn_finished。"""
    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert session.resumed == "new"
    assert session.agent_session_id == "sess_fake_1"
    assert events[0].event == EVENT_TURN_STARTED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any(e.data["role"] == "reasoning" for e in chunks)
    assert any(e.data["message_id"] == "m9" and e.data["role"] == "assistant" for e in chunks)
    # thought 无 messageId → 合成
    thought = next(e for e in chunks if e.data["role"] == "reasoning")
    assert thought.data["synthetic_message_id"] is True

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    assert tools[0].data["action"] == "read_file"
    assert tools[0].data["targets"] == [f"{WORKDIR}/README.md"]
    assert tools[-1].data["status"] == "completed"


@pytest.mark.asyncio
async def test_resume_without_replay() -> None:
    """binding 命中且 agent 支持 resume → session/resume，不产生重放事件。"""
    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding("sess_prev"))

    assert session.resumed == "resume"
    assert session.agent_session_id == "sess_prev"
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_load_swallows_replay() -> None:
    """仅支持 load → session/load；重放流就地吞掉，不产生事件。"""
    provider = make_provider("load_replay.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding("sess_prev"))

    assert session.resumed == "load"
    assert session.agent_session_id == "sess_prev"
    texts = [
        e.data["content"].get("text", "")
        for e in events
        if e.event == EVENT_MESSAGE_CHUNK and isinstance(e.data.get("content"), dict)
    ]
    assert "新内容" in texts
    assert all("历史重放" not in t for t in texts)


@pytest.mark.asyncio
async def test_malicious_stream_does_not_crash() -> None:
    """坏 JSON / 未知变体 / 缺字段：不崩溃，事件流完整走到 turn_finished。"""
    provider = make_provider("malformed_stream.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any("仍存活" in str(e.data.get("content")) for e in chunks)
    # 坏行被记进排障尾巴而非抛出
    assert any("malformed" in line for line in session._rpc.transport.stderr_tail)  # noqa: SLF001


@pytest.mark.asyncio
async def test_cancel_yields_cancelled_turn() -> None:
    """cancel → agent 收尾 → turn_finished(stop_reason=cancelled)。"""
    provider = make_provider("cancel_flow.jsonl")
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")

    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
        if event.event == EVENT_MESSAGE_CHUNK:
            await session.cancel()
    await session.close()

    finished = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert finished[0].data["stop_reason"] == "cancelled"


@pytest.mark.asyncio
async def test_agent_crash_synthesizes_error_turn() -> None:
    """agent 子进程中途死亡：error + 合成 turn_finished(error)，状态机不悬空。"""
    provider = make_provider("hang_until_cancel.jsonl")
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")

    events: list[Any] = []

    async def consume() -> None:
        async for event in session.prompt(turn, PROMPT):
            events.append(event)

    consumer = asyncio.create_task(consume())
    # 等 turn 进行到第一条消息（agent 挂起等待中），注入故障：杀掉 agent 子进程
    deadline = asyncio.get_running_loop().time() + 10
    while not any(e.event == EVENT_MESSAGE_CHUNK for e in events):
        assert asyncio.get_running_loop().time() < deadline, "等第一条消息超时"
        await asyncio.sleep(0.02)
    assert session._rpc.transport._process is not None  # noqa: SLF001
    session._rpc.transport._process.kill()  # noqa: SLF001 - 故障注入
    await asyncio.wait_for(consumer, timeout=10)
    await session.close()

    codes = [e.data["code"] for e in events if e.event == "error"]
    assert codes, "必须合成 error 事件"
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_provider_spawns_resolved_binary_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """环境变量解析出的绝对路径会被用来拉起 agent。

    PATH 里没有该命令时，靠 BATON_PROVIDER_BIN_<名字> 找到可执行文件就能起
    （设计决定 D-7 的第二层）。
    """
    from baton.catalog import provider_bin_env_name

    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv(provider_bin_env_name("demo"), str(binary))
    entry = ProviderEntry(name="demo", mode="acp", command="demo-bin")
    provider = AcpProvider(entry)

    await provider.start()

    assert provider._entry.command == str(binary)  # noqa: SLF001 - 查解析结果

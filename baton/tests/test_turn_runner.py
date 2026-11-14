"""单 turn 状态机测试：状态流转、命令校验、cancel、turn_finished 必达。"""

import asyncio
from typing import Any

import pytest

from baton.events import (
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    make_event,
)
from baton.providers.base import TurnContext
from baton.turn import TurnRunner, TurnState

CTX = TurnContext(session_id="cs_1", provider="fake")
INSTANCE = "baton@test/000001"


class FakeChannel:
    """最小通道假实现：记录发送帧，命令由测试直接注入 handle_command。"""

    def __init__(self, *, fail_send: bool = False) -> None:
        self.sent: list[dict] = []
        self.on_command = None
        self._fail_send = fail_send

    async def connect_and_attach(self) -> dict:
        return {"cmd": "attach_ack", "protocol": 1}

    async def send_event_frame(self, frame: dict) -> None:
        if self._fail_send:
            raise RuntimeError("模拟通道发送失败")
        self.sent.append(frame)

    async def send_raw(self, frame: dict) -> None:
        self.sent.append(frame)

    async def close(self) -> None:
        return None


class FakeSession:
    """最小会话假实现：按脚本吐事件，可挂起等 cancel。"""

    def __init__(self, events: list[Any], *, hang: bool = False) -> None:
        self._events = events
        self._hang = hang
        self._cancel_event = asyncio.Event()
        self.cancel_calls = 0

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        yield self._events[0]
        if self._hang:
            await self._cancel_event.wait()
        for event in self._events[1:]:
            yield event

    async def cancel(self) -> None:
        self.cancel_calls += 1
        self._cancel_event.set()


def _chunk(text: str, message_id: str = "m1") -> Any:
    return make_event(
        "message_chunk",
        {
            "message_id": message_id,
            "role": "assistant",
            "block_index": 0,
            "content": {"type": "text", "text": text},
            "synthetic_message_id": False,
        },
        ctx_session_id="cs_1",
        provider="fake",
        baton_instance=INSTANCE,
    )


def _turn_finished(stop_reason: str) -> Any:
    return make_event(
        EVENT_TURN_FINISHED,
        {"stop_reason": stop_reason, "usage": None, "duration_ms": 1, "open_tool_calls": []},
        ctx_session_id="cs_1",
        provider="fake",
        baton_instance=INSTANCE,
    )


def _runner(fail_send: bool = False) -> tuple[TurnRunner, FakeChannel]:
    channel = FakeChannel(fail_send=fail_send)
    return TurnRunner(channel=channel, ctx=CTX, baton_instance=INSTANCE), channel


async def _drive_to_established() -> tuple[TurnRunner, FakeChannel]:
    runner, channel = _runner()
    await runner.attach()

    async def empty() -> Any:
        return
        yield  # pragma: no cover - 使其成为异步生成器

    await runner.establish(empty())
    return runner, channel


def _prompt(cmd_id: str, session_id: str = "cs_1", blocks: list[dict] | None = None) -> dict:
    return {
        "frame": "command",
        "cmd": "prompt",
        "cmd_id": cmd_id,
        "session_id": session_id,
        "prompt": blocks or [{"type": "text", "text": "hi"}],
    }


@pytest.mark.asyncio
async def test_state_transitions() -> None:
    """状态单向流转：INIT → ATTACHED → ESTABLISHED → WAIT_PROMPT → RUNNING → FINISHED。"""
    runner, _ = _runner()
    assert runner.state is TurnState.INIT
    await runner.attach()
    assert runner.state is TurnState.ATTACHED

    async def empty() -> Any:
        return
        yield  # pragma: no cover

    await runner.establish(empty())
    assert runner.state is TurnState.ESTABLISHED

    waiter = asyncio.create_task(runner.wait_prompt())
    await asyncio.sleep(0.02)
    assert runner.state is TurnState.WAIT_PROMPT
    runner.handle_command(_prompt("c1"))
    cmd_id, blocks = await asyncio.wait_for(waiter, timeout=5)
    assert cmd_id == "c1"
    assert blocks == [{"type": "text", "text": "hi"}]

    session = FakeSession([_chunk("a"), _turn_finished("end_turn")])
    stop = await runner.run_turn(session, blocks)
    assert stop == "end_turn"
    assert runner.state is TurnState.FINISHED


@pytest.mark.asyncio
async def test_duplicate_prompt_rejected() -> None:
    """第二条 prompt 视为协议违反：回 duplicate_prompt（回填 cmd_id），不影响首个。"""
    runner, channel = await _drive_to_established()
    runner.handle_command(_prompt("c1"))
    runner.handle_command(_prompt("c2"))
    cmd_id, _ = await runner.wait_prompt()
    assert cmd_id == "c1"
    await asyncio.sleep(0.05)  # 让拒绝的 error 异步发出
    errors = [f for f in channel.sent if f["event"] == "error"]
    assert len(errors) == 1
    assert errors[0]["data"]["code"] == "duplicate_prompt"
    assert errors[0]["cmd_id"] == "c2"
    assert errors[0]["data"]["recoverable"] is False


@pytest.mark.asyncio
async def test_session_mismatch_rejected() -> None:
    """prompt 的 session 与连接不符 → session_mismatch，继续等待合法 prompt。"""
    runner, channel = await _drive_to_established()
    runner.handle_command(_prompt("cx", session_id="cs_other"))
    runner.handle_command(_prompt("c1"))
    cmd_id, _ = await runner.wait_prompt()
    assert cmd_id == "c1"
    await asyncio.sleep(0.05)
    codes = [f["data"]["code"] for f in channel.sent if f["event"] == "error"]
    assert codes == ["session_mismatch"]


@pytest.mark.parametrize("payload", [None, [], "text", {"type": "text"}])
@pytest.mark.asyncio
async def test_bad_prompt_frame_rejected(payload: object) -> None:
    """Missing or malformed command payloads remain transport errors."""
    runner, channel = await _drive_to_established()
    bad = _prompt("cb")
    bad["prompt"] = payload
    runner.handle_command(bad)
    runner.handle_command(_prompt("c1"))
    cmd_id, _ = await runner.wait_prompt()
    assert cmd_id == "c1"
    await asyncio.sleep(0.05)
    codes = [f["data"]["code"] for f in channel.sent if f["event"] == "error"]
    assert codes == ["bad_params"]


@pytest.mark.asyncio
async def test_prompt_receiver_does_not_repeat_resource_allowlist() -> None:
    """The producer owns block validation; run preserves its accepted data."""
    runner, channel = await _drive_to_established()
    blocks = [{"type": "producer_extension", "data": "unchanged"}]
    runner.handle_command(_prompt("c1", blocks=blocks))
    cmd_id, received = await runner.wait_prompt()
    assert cmd_id == "c1"
    assert received is blocks
    assert not [frame for frame in channel.sent if frame["event"] == "error"]


@pytest.mark.asyncio
async def test_unknown_command_rejected() -> None:
    """未知命令 → unknown_command 错误（回填 cmd_id）。"""
    runner, channel = await _drive_to_established()
    runner.handle_command({"cmd": "mystery", "cmd_id": "cu"})
    await asyncio.sleep(0.05)
    errors = [f for f in channel.sent if f["event"] == "error"]
    assert errors[0]["data"]["code"] == "unknown_command"
    assert errors[0]["cmd_id"] == "cu"


@pytest.mark.asyncio
async def test_cancel_flow() -> None:
    """cancel_turn → session.cancel → turn_finished(cancelled)（优雅取消，状态 FINISHED）。"""
    runner, _channel = await _drive_to_established()
    runner.handle_command(_prompt("c1"))
    _cmd_id, blocks = await runner.wait_prompt()

    session = FakeSession([_chunk("开始"), _turn_finished("cancelled")], hang=True)
    task = asyncio.create_task(runner.run_turn(session, blocks))
    await asyncio.sleep(0.05)
    runner.handle_command(
        {"frame": "command", "cmd": "cancel_turn", "cmd_id": "cc", "session_id": "cs_1"}
    )
    stop = await asyncio.wait_for(task, timeout=5)
    assert stop == "cancelled"
    assert session.cancel_calls == 1
    assert runner.state is TurnState.FINISHED


@pytest.mark.asyncio
async def test_missing_turn_finished_synthesized() -> None:
    """流异常终止（无 turn_finished）→ 合成 error 结尾，状态机不悬空。"""
    runner, channel = await _drive_to_established()
    runner.handle_command(_prompt("c1"))
    _cmd_id, blocks = await runner.wait_prompt()

    session = FakeSession(
        [
            make_event(
                EVENT_TURN_STARTED,
                {"prompt_summary": "x", "block_count": 1},
                ctx_session_id="cs_1",
                provider="fake",
                baton_instance=INSTANCE,
            )
        ]
    )
    stop = await runner.run_turn(session, blocks)
    assert stop == "error"
    assert runner.state is TurnState.FAILED
    finished = [f for f in channel.sent if f["event"] == EVENT_TURN_FINISHED]
    assert finished[-1]["data"]["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_send_failure_propagates_to_abort_path() -> None:
    """发送失败（如暂存超限由通道抛出）→ 异常上抛，编排方走放弃路径（§2.11）。"""
    runner, _channel = _runner(fail_send=True)
    with pytest.raises(RuntimeError, match="模拟通道发送失败"):
        await runner.send_event(_chunk("a"))


@pytest.mark.asyncio
async def test_cancel_before_first_event() -> None:
    """cancel 到达早于首条事件：watcher 立即触发 cancel，不依赖事件到来。"""
    runner, _channel = await _drive_to_established()
    runner.handle_command(_prompt("c1"))
    _cmd_id, blocks = await runner.wait_prompt()

    session = FakeSession([_chunk("慢事件"), _turn_finished("cancelled")], hang=True)
    task = asyncio.create_task(runner.run_turn(session, blocks))
    await asyncio.sleep(0.02)
    runner.handle_command(
        {"frame": "command", "cmd": "cancel_turn", "cmd_id": "cc", "session_id": "cs_1"}
    )
    stop = await asyncio.wait_for(task, timeout=5)
    assert stop == "cancelled"
    assert session.cancel_calls == 1

"""Shared human waiting and subprocess output behavior."""

import asyncio
from unittest.mock import Mock

import pytest

from baton.metadata.model import parse_named_commands
from baton.providers.human_request import (
    DECLINE_TEXT,
    HumanRequest,
    HumanRequestAnswerInvalid,
    HumanRequestGate,
    HumanRequestTerminated,
)
from baton.providers.process_io import drain_stderr_lines


def request(request_id: str = "hr_1") -> HumanRequest:
    """Build a question with stable content for duplicate-request tests."""
    return HumanRequest(
        request_id=request_id,
        kind="question",
        title="Continue?",
        description="Choose an action",
        options=("Continue",),
    )


@pytest.mark.parametrize("action", ["answer", "decline", "terminate", "closed", "invalid"])
@pytest.mark.asyncio
async def test_shared_wait_translates_and_cleans_up(action: str) -> None:
    gate = HumanRequestGate()
    answer, closed = Mock(return_value={"answer": True}), Mock(return_value={"closed": True})
    task = asyncio.create_task(gate.await_decision(request(), answer, closed, turn_active=True))
    await asyncio.sleep(0)
    assert gate.take_notice().request_id == "hr_1"
    if action == "closed":
        gate.close_all_self_resolved()
    else:
        assert gate.resolve("hr_1", action, "Continue", "details")
    if action == "terminate":
        with pytest.raises(HumanRequestTerminated):
            await task
    elif action == "invalid":
        with pytest.raises(HumanRequestAnswerInvalid):
            await task
    elif action == "closed":
        assert await task == {"closed": True}
        answer.assert_not_called()
    else:
        assert await task == {"answer": True}
        decision = answer.call_args.args[1]
        assert decision.action == "answer"
        assert decision.text == (DECLINE_TEXT if action == "decline" else "details")
        closed.assert_not_called()
    assert not gate.pending_questions()
    assert not gate.resolve("hr_1", "answer", "Continue", "")


@pytest.mark.parametrize("waiting,active", [(False, True), (True, False)])
@pytest.mark.asyncio
async def test_shared_wait_does_not_block_without_server_or_active_turn(
    waiting: bool, active: bool
) -> None:
    gate = HumanRequestGate(waiting=waiting)
    with pytest.raises(HumanRequestTerminated):
        await gate.await_decision(request(), Mock(), Mock(), turn_active=active)
    assert (gate.take_notice() is not None) == (not waiting)
    assert not gate.pending_questions()


@pytest.mark.asyncio
async def test_duplicate_waits_share_decision_but_later_request_is_new() -> None:
    gate = HumanRequestGate()
    answer = Mock(return_value={"ok": True})
    tasks = [
        asyncio.create_task(gate.await_decision(request(rid), answer, Mock(), turn_active=True))
        for rid in ["hr_1", "hr_2"]
    ]
    await asyncio.sleep(0)
    assert gate.take_notice().request_id == "hr_1"
    assert gate.take_notice() is None
    assert gate.resolve("hr_2", "answer", "Continue", "")
    assert await asyncio.gather(*tasks) == [{"ok": True}, {"ok": True}]
    assert answer.call_count == 2
    next_task = asyncio.create_task(
        gate.await_decision(request("hr_3"), answer, Mock(), turn_active=True)
    )
    await asyncio.sleep(0)
    assert not next_task.done()
    assert gate.take_notice().request_id == "hr_3"
    next_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await next_task
    assert not gate.pending_questions()
    assert not gate.resolve("hr_3", "answer", "Continue", "")


@pytest.mark.asyncio
async def test_stderr_consumer_preserves_decode_and_cancel_behavior() -> None:
    stream = asyncio.StreamReader()
    stream.feed_data(b"one  \ninvalid: \xff\nlast")
    stream.feed_eof()
    tail: list[str] = []
    await drain_stderr_lines(stream, tail)
    assert tail == ["one", "invalid: \ufffd", "last"]
    task = asyncio.create_task(drain_stderr_lines(asyncio.StreamReader(), tail))
    await asyncio.sleep(0)
    task.cancel()
    await task
    assert tail[-1] == "last"


def test_named_commands_keep_shared_normalization() -> None:
    commands = parse_named_commands(
        [
            None,
            {},
            {"name": ""},
            {"name": " review\n code ", "description": "  Inspect \n changes  "},
            {"name": "run", "description": None},
        ]
    )
    assert [(entry.name, entry.description) for entry in commands] == [
        ("review code", "Inspect changes"),
        ("run", ""),
    ]
    assert parse_named_commands(None) == []

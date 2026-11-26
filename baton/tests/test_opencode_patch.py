"""Test opencode patch module."""

import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import ProviderEntry
from baton.events import (
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
)
from baton.providers.acp.patches import match_patch
from baton.providers.acp.patches.opencode import OpenCodePatch
from baton.providers.acp.session import AcpProvider
from baton.providers.base import Binding, TurnContext

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)


OC_BASH_PENDING = {
    "sessionUpdate": "tool_call",
    "toolCallId": "tool_b1",
    "title": "shell",
    "kind": "execute",
    "status": "pending",
    "rawInput": {"cwd": "/ws"},
}
OC_BASH_SNIPPED = {
    "sessionUpdate": "tool_call_update",
    "toolCallId": "tool_b1",
    "title": "sed -n '1p' a.txt",
    "kind": "execute",
    "status": "in_progress",
    "rawInput": {"command": "sed -n '1p' a.txt", "workdir": "/ws", "background": True},
}
OC_WRITE_SNIPPED = {
    "sessionUpdate": "tool_call_update",
    "toolCallId": "tool_w1",
    "title": "write",
    "kind": "edit",
    "status": "in_progress",
    "rawInput": {"content": "hello\n", "path": "out.txt"},
}
OC_SUBAGENT = {
    "sessionUpdate": "tool_call",
    "toolCallId": "tool_s1",
    "title": "subagent",
    "kind": "think",
    "status": "pending",
    "rawInput": {
        "agent": "general",
        "description": "summary",
        "prompt": "please summary note.txt",
    },
}
OC_CHILD_META = {
    "opencode/child-session": {
        "id": "ses_child",
        "parentID": "ses_main",
        "depth": 1,
        "title": "summary task",
    }
}


def test_bash_command_sniffing_distinguishes_sed() -> None:
    """Test that bash command sniffing distinguishes sed."""
    patch = OpenCodePatch()
    action, targets = patch.resolve_tool_action(
        "sed -n '1p' a.txt", {"command": "sed -n '1p' a.txt", "workdir": "/ws"}, "execute"
    )
    assert action == "read_file"
    assert targets == ["a.txt"]

    action_i, _ = patch.resolve_tool_action(
        "sed -i '' a.txt", {"command": "sed -i '' a.txt"}, "execute"
    )
    assert action_i == "edit_file"


def test_subagent_tool_maps_to_spawn() -> None:
    """Test that subagent tool maps to spawn."""
    action, targets = OpenCodePatch().resolve_tool_action(
        "subagent", OC_SUBAGENT["rawInput"], "think"
    )
    assert action == "spawn_subagent"
    assert targets == []


def test_interpret_meta_child_session() -> None:
    """Test that interpret meta child session."""
    patch = OpenCodePatch()
    assert patch.interpret_meta(OC_CHILD_META) == "summary task"

    assert patch.interpret_meta({}) is None
    assert patch.interpret_meta({"other": 1}) is None


def test_child_session_of_pair() -> None:
    """Test that child session of pair."""
    patch = OpenCodePatch()
    assert patch.child_session_of(OC_CHILD_META) == ("ses_child", "summary task")

    no_title = {"opencode/child-session": {"id": "ses_child", "parentID": "ses_main"}}
    assert patch.child_session_of(no_title) == ("ses_child", "ses_child")

    assert patch.child_session_of({}) is None
    assert patch.child_session_of({"other": 1}) is None

    assert patch.child_session_of({"opencode/child-session": {"title": "t"}}) is None


OC_SUBAGENT_REUSE = {
    "sessionUpdate": "tool_call_update",
    "toolCallId": "tool_s2",
    "title": "subagent",
    "kind": "think",
    "status": "in_progress",
    "rawInput": {
        "agent": "hugo",
        "sessionID": "ses_child",
        "description": "second revision",
        "prompt": "please frost rain ridge reed",
    },
}


def test_reuse_registration_relables_child_events() -> None:
    """Test that reuse registration relables child events."""
    patch = OpenCodePatch()

    assert patch.interpret_meta(OC_CHILD_META) == "summary task"

    patch.resolve_tool_action("subagent", OC_SUBAGENT_REUSE["rawInput"], "think")

    assert patch.interpret_meta(OC_CHILD_META) == "second revision"
    assert patch.child_session_of(OC_CHILD_META) == ("ses_child", "second revision")

    other = {"opencode/child-session": {"id": "ses_other", "title": "oak field teal grove task"}}
    assert patch.interpret_meta(other) == "oak field teal grove task"


def test_reuse_registration_only_with_session_id_and_description() -> None:
    """Test that reuse registration only with session id and description."""
    patch = OpenCodePatch()

    patch.resolve_tool_action("subagent", OC_SUBAGENT["rawInput"], "think")
    assert patch.interpret_meta(OC_CHILD_META) == "summary task"

    patch.resolve_tool_action("subagent", {"agent": "hugo", "sessionID": "ses_child"}, "think")
    assert patch.interpret_meta(OC_CHILD_META) == "summary task"

    patch.resolve_tool_action("subagent", {}, "think")
    assert patch.interpret_meta(OC_CHILD_META) == "summary task"


def test_reuse_registration_latest_wins() -> None:
    """Test that reuse registration latest wins."""
    patch = OpenCodePatch()
    patch.resolve_tool_action(
        "subagent",
        {"sessionID": "ses_child", "description": "second revision", "prompt": "p"},
        "think",
    )
    patch.resolve_tool_action(
        "subagent",
        {"sessionID": "ses_child", "description": "hill ash fir sun confirm", "prompt": "p"},
        "think",
    )
    assert patch.interpret_meta(OC_CHILD_META) == "hill ash fir sun confirm"


def test_reuse_relable_through_normalizer_flow() -> None:
    """Test that reuse relable through normalizer flow."""
    normalizer = _normalizer(OpenCodePatch())
    turn = _turn()

    normalizer.handle_update(OC_SUBAGENT, turn)
    first = normalizer.handle_update(
        {
            "sessionUpdate": "agent_message_chunk",
            "messageId": "child_msg_1",
            "content": {"type": "text", "text": "first-round work"},
            "_meta": OC_CHILD_META,
        },
        turn,
    )
    assert first[0].subagent == "summary task"

    spawn = normalizer.handle_update(OC_SUBAGENT_REUSE, turn)
    assert spawn[0].subagent is None

    second = normalizer.handle_update(
        {
            "sessionUpdate": "agent_message_chunk",
            "messageId": "child_msg_2",
            "content": {"type": "text", "text": "second-round work"},
            "_meta": OC_CHILD_META,
        },
        turn,
    )
    assert second[0].subagent == "second revision"


def test_interpret_background_flag() -> None:
    """Test that interpret background flag."""
    patch = OpenCodePatch()
    assert patch.interpret_background(OC_BASH_SNIPPED, {}) is True
    assert patch.interpret_background(OC_BASH_PENDING, {}) is None


def test_rewrite_hooks_default_passthrough() -> None:
    """Test that rewrite hooks default passthrough."""
    patch = OpenCodePatch()
    assert patch.rewrite_initialize_result({}) is None
    assert patch.rewrite_session_update({}) is None
    assert patch.rewrite_prompt_blocks([{"type": "text", "text": "x"}]) is None


def test_match_patch_modes() -> None:
    """Test that match patch modes."""
    assert match_patch("auto", "OpenCode", "2.0.18") is not None
    assert match_patch("auto", "opencode", "2.0.18") is not None
    assert match_patch("auto", "OpenCode", "2.0.18").name == "opencode"  # type: ignore[union-attr]
    assert match_patch("none", "OpenCode", "2.0.18") is None
    assert match_patch("opencode", "OpenCode", "2.0.18") is not None
    assert match_patch("auto", "other-agent", "1.0") is None
    assert match_patch("auto", None, None) is None


def _normalizer(patch: Any):
    from baton.providers.acp.normalizer import Normalizer

    return Normalizer(
        ctx_session_id="cs_1",
        provider="opencode",
        baton_instance="baton@test/000001",
        agent_session_id="sess_x",
        workdir=WORKDIR,
        patch=patch,
    )


def _turn() -> TurnContext:
    return TurnContext(session_id="cs_1", provider="opencode")


def test_pending_bash_frame_defers_then_upgrades() -> None:
    """Test that pending bash frame defers then upgrades."""
    normalizer = _normalizer(OpenCodePatch())
    turn = _turn()
    first = normalizer.handle_update(OC_BASH_PENDING, turn)
    assert first[0].data["action"] == "other"
    second = normalizer.handle_update(OC_BASH_SNIPPED, turn)
    assert second[0].data["action"] == "read_file"
    assert second[0].data["targets"] == [f"{WORKDIR}/a.txt"]
    assert second[0].data["background"] is True


def test_write_targets_refresh_after_empty_pending() -> None:
    """Test that write targets refresh after empty pending."""
    normalizer = _normalizer(OpenCodePatch())
    turn = _turn()
    pending = dict(OC_WRITE_SNIPPED, sessionUpdate="tool_call", status="pending", rawInput={})
    first = normalizer.handle_update(pending, turn)
    assert first[0].data["action"] == "write_file"
    assert first[0].data["targets"] == []
    second = normalizer.handle_update(OC_WRITE_SNIPPED, turn)
    assert second[0].data["action"] == "write_file"
    assert second[0].data["targets"] == [f"{WORKDIR}/out.txt"]


def test_subagent_updates_attributed_via_patch() -> None:
    """Test that subagent updates attributed via patch."""
    normalizer = _normalizer(OpenCodePatch())
    turn = _turn()
    normalizer.handle_update(OC_SUBAGENT, turn)
    child = normalizer.handle_update(
        {
            "sessionUpdate": "agent_message_chunk",
            "messageId": "child_msg_2",
            "content": {"type": "text", "text": "child agent summary"},
            "_meta": OC_CHILD_META,
        },
        turn,
    )
    assert child[0].subagent == "summary task"
    main_chunk = normalizer.handle_update(
        {
            "sessionUpdate": "agent_message_chunk",
            "messageId": "main_msg_1",
            "content": {"type": "text", "text": "primary agent finalize"},
        },
        turn,
    )
    assert main_chunk[0].subagent is None


def make_opencode_provider(scenario: str) -> AcpProvider:
    """Make opencode provider."""
    entry = ProviderEntry(
        name="opencode-fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        compat_patch="auto",
    )
    return AcpProvider(entry)


@pytest.mark.asyncio
async def test_opencode_patch_end_to_end() -> None:
    """Test that opencode patch end to end."""
    provider = make_opencode_provider("opencode_flow.jsonl")
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="opencode-fake")
    events: list[Any] = []
    async for event in session.prompt(turn, [{"type": "text", "text": "test"}]):
        events.append(event)
    await session.close()

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]

    bash = [e for e in tools if e.data["tool_call_id"] == "b1"][-1]
    assert bash.data["action"] == "read_file"
    assert bash.data["targets"] == [f"{WORKDIR}/a.txt"]
    assert bash.data["background"] is True

    subagent_call = [e for e in tools if e.data["tool_call_id"] == "s1"][-1]
    assert subagent_call.data["action"] == "spawn_subagent"

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    child = next(e for e in chunks if e.data["message_id"] == "child_msg_2")
    assert child.subagent == "summary task"
    main_chunk = next(e for e in chunks if e.data["message_id"] == "main_msg_1")
    assert main_chunk.subagent is None

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_subagent_reuse_relabeled_end_to_end() -> None:
    """Test that subagent reuse relabeled end to end."""
    provider = make_opencode_provider("opencode_subagent_reuse.jsonl")
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="opencode-fake")
    events: list[Any] = []
    async for event in session.prompt(turn, [{"type": "text", "text": "test"}]):
        events.append(event)
    await session.close()

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    first = next(e for e in chunks if e.data["message_id"] == "child_msg_1")
    assert first.subagent == "initial investigation"
    second = next(e for e in chunks if e.data["message_id"] == "child_msg_2")
    assert second.subagent == "second revision"

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    spawn_first = [e for e in tools if e.data["tool_call_id"] == "s1"][-1]
    spawn_second = [e for e in tools if e.data["tool_call_id"] == "s2"][-1]
    assert spawn_first.subagent is None
    assert spawn_second.subagent is None
    assert spawn_second.data["action"] == "spawn_subagent"

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_compat_patch_none_degrades_without_crash() -> None:
    """Test that compat patch none degrades without crash."""
    entry = ProviderEntry(
        name="opencode-plain",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / "opencode_flow.jsonl")],
        compat_patch="none",
    )
    provider = AcpProvider(entry)
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    assert session._patch is None
    turn = TurnContext(session_id="cs_1", provider="opencode-plain")
    events: list[Any] = []
    async for event in session.prompt(turn, [{"type": "text", "text": "test"}]):
        events.append(event)
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    bash = next(e for e in tools if e.data["tool_call_id"] == "b1")

    assert bash.data["action"] == "execute"

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    child = next(e for e in chunks if e.data["message_id"] == "child_msg_2")
    assert child.subagent is None

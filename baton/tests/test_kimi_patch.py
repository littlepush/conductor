"""Test kimi patch module."""

import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import CATALOG, ProviderEntry, fidelity_of
from baton.events import (
    ACTION_READ_FILE,
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
)
from baton.providers.acp.patches import match_patch
from baton.providers.acp.patches.kimi import KimiPatch
from baton.providers.acp.session import AcpProvider
from baton.providers.acp.toolmap import resolve as builtin_resolve
from baton.providers.base import Binding, TurnContext

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)


KIMI_PENDING = {
    "sessionUpdate": "tool_call",
    "toolCallId": "0:tool_a1",
    "title": "Bash",
    "kind": "execute",
    "status": "pending",
    "content": [{"type": "content", "content": {"type": "text", "text": ""}}],
}

KIMI_SNIPPET_1 = {
    "sessionUpdate": "tool_call_update",
    "toolCallId": "0:tool_a1",
    "title": "Bash",
    "kind": "execute",
    "status": "in_progress",
    "content": [{"type": "content", "content": {"type": "text", "text": "{"}}],
}
KIMI_SNIPPET_2 = {
    "sessionUpdate": "tool_call_update",
    "toolCallId": "0:tool_a1",
    "title": "Bash",
    "kind": "execute",
    "status": "in_progress",
    "content": [{"type": "content", "content": {"type": "text", "text": '{"command": "'}}],
}

KIMI_RUNNING = {
    "sessionUpdate": "tool_call_update",
    "toolCallId": "0:tool_a1",
    "title": "Running: sed -n '1p' f",
    "kind": "execute",
    "status": "in_progress",
    "rawInput": {"command": "sed -n '1p' f"},
    "content": [
        {"type": "content", "content": {"type": "text", "text": '{"command": "sed -n \'1p\' f"}'}},
        {"type": "content", "content": {"type": "text", "text": "}"}},
    ],
}

KIMI_COMPLETED = {
    "sessionUpdate": "tool_call_update",
    "toolCallId": "0:tool_a1",
    "title": "Running: sed -n '1p' f",
    "kind": "execute",
    "status": "completed",
    "content": [{"type": "content", "content": {"type": "text", "text": "hello"}}],
    "rawOutput": "hello",
}

KIMI_READ_COMPLETED = {
    "sessionUpdate": "tool_call_update",
    "toolCallId": "0:tool_r1",
    "title": "Read",
    "kind": "read",
    "status": "completed",
    "rawInput": {"file_path": "note.txt"},
    "content": [{"type": "content", "content": {"type": "text", "text": "note body"}}],
    "rawOutput": "note body",
}


def test_fragment_frames_dropped() -> None:
    """Test that fragment frames dropped."""
    patch = KimiPatch()
    assert patch.rewrite_session_update(KIMI_SNIPPET_1) == []
    assert patch.rewrite_session_update(KIMI_SNIPPET_2) == []

    assert patch.rewrite_session_update(KIMI_RUNNING) != []
    assert patch.rewrite_session_update(KIMI_COMPLETED) != []


def test_nested_non_text_item_not_dropped() -> None:
    """Test that nested non text item not dropped."""
    patch = KimiPatch()
    unknown = {
        "sessionUpdate": "tool_call_update",
        "toolCallId": "0:tool_a1",
        "kind": "execute",
        "status": "in_progress",
        "content": [
            {"type": "content", "content": {"type": "image", "data": "…"}},
        ],
    }
    assert patch.rewrite_session_update(unknown) != []


def test_running_frame_kept_with_command_sniffing() -> None:
    """Test that running frame kept with command sniffing."""
    patch = KimiPatch()
    rewritten = patch.rewrite_session_update(KIMI_RUNNING)
    assert isinstance(rewritten, dict)

    assert rewritten["content"] == [
        {"type": "text", "text": '{"command": "sed -n \'1p\' f"}'},
        {"type": "text", "text": "}"},
    ]
    action, targets = patch.resolve_tool_action(
        "Running: sed -n '1p' f", {"command": "sed -n '1p' f"}, "execute"
    )
    assert action == ACTION_READ_FILE
    assert targets == ["f"]


def test_completed_frame_content_unnested() -> None:
    """Test that completed frame content unnested."""
    patch = KimiPatch()
    rewritten = patch.rewrite_session_update(KIMI_COMPLETED)
    assert rewritten == {
        **KIMI_COMPLETED,
        "content": [{"type": "text", "text": "hello"}],
    }

    assert (
        patch.rewrite_session_update({"sessionUpdate": "tool_call_update", "status": "completed"})
        is None
    )


def test_pending_frame_action_other() -> None:
    """Test that pending frame action other."""
    action, targets = KimiPatch().resolve_tool_action("Bash", None, "execute")
    assert action == "other"
    assert targets == []


def test_non_command_tool_falls_back_to_builtin() -> None:
    """Test that non command tool falls back to builtin."""
    patch = KimiPatch()
    assert patch.resolve_tool_action("Read", {"file_path": "note.txt"}, "read") is None
    action, targets = builtin_resolve("Read", {"file_path": "note.txt"}, "read", WORKDIR)
    assert action == ACTION_READ_FILE
    assert targets == [f"{WORKDIR}/note.txt"]


def test_other_hooks_passthrough() -> None:
    """Test that other hooks passthrough."""
    patch = KimiPatch()
    assert patch.rewrite_initialize_result({}) is None
    assert patch.rewrite_prompt_blocks([{"type": "text", "text": "x"}]) is None
    assert patch.interpret_meta({"anything": 1}) is None
    assert patch.interpret_background({"rawInput": {}}, {}) is None


def test_match_patch_auto_by_agent_name() -> None:
    """Test that match patch auto by agent name."""
    matched = match_patch("auto", "Kimi Code CLI", "2.1.1")
    assert matched is not None
    assert matched.name == "kimi"
    assert match_patch("auto", "kimi code cli", "2.1.1") is not None
    assert match_patch("auto", "opencode", "2.1.1").name == "opencode"  # type: ignore[union-attr]
    assert match_patch("auto", "other-agent", "1.0") is None
    assert match_patch("kimi", "Kimi Code CLI", "2.1.1") is not None
    assert match_patch("none", "Kimi Code CLI", "2.1.1") is None


def test_catalog_kimi_entry() -> None:
    """Test that catalog kimi entry."""
    entry = CATALOG["kimi"]
    assert entry.mode == "acp"
    assert entry.command == "kimi"
    assert entry.args == ["acp"]
    assert entry.compat_patch == "auto"
    assert entry.missing == ()

    assert entry.metadata_collectors == ("acp", "kimi-fs")
    assert entry.default_mode == "yolo"
    assert entry.auth_probe == "kimi"
    assert fidelity_of(entry) == "full"


def make_kimi_provider() -> AcpProvider:
    """Make kimi provider."""
    entry = ProviderEntry(
        name="kimi-fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / "kimi_flow.jsonl")],
        compat_patch="auto",
    )
    return AcpProvider(entry)


@pytest.mark.asyncio
async def test_kimi_patch_end_to_end() -> None:
    """Test that kimi patch end to end."""
    provider = make_kimi_provider()
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    assert session._patch is not None
    assert session._patch.name == "kimi"  # noqa: SLF001
    turn = TurnContext(session_id="cs_1", provider="kimi-fake")
    events: list[Any] = []
    async for event in session.prompt(turn, [{"type": "text", "text": "test"}]):
        events.append(event)
    await session.close()

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    bash_frames = [e for e in tools if e.data["tool_call_id"] == "0:tool_a1"]

    assert len(bash_frames) == 3

    for frame in bash_frames:
        content = frame.data["content"]
        assert isinstance(content, list)
        for block in content:
            assert block["type"] != "content"

    final = bash_frames[-1]
    assert final.data["action"] == ACTION_READ_FILE
    assert final.data["targets"] == [f"{WORKDIR}/f"]
    assert final.data["content"] == [{"type": "text", "text": "hello"}]

    read_final = [e for e in tools if e.data["tool_call_id"] == "0:tool_r1"][-1]
    assert read_final.data["action"] == ACTION_READ_FILE
    assert read_final.data["content"] == [{"type": "text", "text": "note body"}]

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any(e.data.get("content") == {"type": "text", "text": "completed"} for e in chunks)

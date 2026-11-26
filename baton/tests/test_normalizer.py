"""Test normalizer module."""

import json
from pathlib import Path

import pytest

from baton.events import EVENT_MESSAGE_CHUNK, EVENT_TOOL_CALL
from baton.providers.acp.normalizer import Normalizer
from baton.providers.base import TurnContext

FIXTURES = Path(__file__).parent / "fixtures" / "normalizer"
WORKDIR = "/ws"

SCENARIOS = ["basic_stream", "tool_lifecycle", "plan_and_junk", "usage_notice"]


def run_fixture(name: str) -> list[dict]:
    """Run fixture."""
    turn = TurnContext(session_id="cs_1", provider="opencode")
    normalizer = Normalizer(
        ctx_session_id="cs_1",
        provider="opencode",
        baton_instance="baton@test/01",
        agent_session_id="sess_x",
        workdir=WORKDIR,
    )
    collected: list[dict] = []
    for line in (FIXTURES / f"{name}.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        update = json.loads(line)
        for event in normalizer.handle_update(update, turn):
            collected.append({"event": event.event, "data": event.data})
    return collected


@pytest.mark.parametrize("name", SCENARIOS)
def test_golden(name: str) -> None:
    actual = run_fixture(name)
    golden_path = FIXTURES / "expected" / f"{name}.json"
    if not golden_path.exists():
        golden_path.parent.mkdir(parents=True, exist_ok=True)
        golden_path.write_text(
            json.dumps(actual, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        pytest.fail(
            f"golden missing, coral field mist moss, please human sand reed oak flint after stone marsh pine blue:{golden_path}"
        )
    expected = json.loads(golden_path.read_text(encoding="utf-8"))
    assert actual == expected, (
        f"linden willow orchid violet output and golden vale pine moss leaf:{name}"
    )


def test_synthetic_message_id_rules() -> None:
    """Test that synthetic message id rules."""
    collected = run_fixture("basic_stream")
    chunks = [item for item in collected if item["event"] == EVENT_MESSAGE_CHUNK]

    assert chunks[0]["data"]["message_id"] == "m1"
    assert chunks[1]["data"]["message_id"] == "m1"
    assert chunks[0]["data"]["block_index"] == chunks[1]["data"]["block_index"] == 0
    assert chunks[0]["data"]["synthetic_message_id"] is False

    assert chunks[2]["data"]["role"] == "reasoning"
    assert chunks[2]["data"]["synthetic_message_id"] is True
    assert chunks[2]["data"]["message_id"] != chunks[0]["data"]["message_id"]

    assert chunks[3]["data"]["message_id"] == "m2"
    assert [c["data"]["block_index"] for c in chunks[3:]] == [0, 1, 2]

    assert all(
        item["event"] in (EVENT_MESSAGE_CHUNK, EVENT_TOOL_CALL, "plan") for item in collected
    )


def test_empty_text_chunk_skipped() -> None:
    """Test that empty text chunk skipped."""
    turn = TurnContext(session_id="cs_1", provider="kimi")
    normalizer = Normalizer("cs_1", "kimi", "baton@test/01", "sess_x", WORKDIR)

    def chunk(text: str, kind: str = "agent_message_chunk") -> dict:
        return {"sessionUpdate": kind, "content": {"type": "text", "text": text}}

    assert normalizer.handle_update(chunk(""), turn) == []

    first = normalizer.handle_update(chunk("received"), turn)
    assert len(first) == 1
    assert normalizer.handle_update(chunk("", "agent_thought_chunk"), turn) == []
    assert normalizer.handle_update(chunk("  \t", "agent_thought_chunk"), turn) == []
    second = normalizer.handle_update(chunk(", before oak iris mist pine"), turn)
    assert len(second) == 1
    assert second[0].data["message_id"] == first[0].data["message_id"]
    assert second[0].data["role"] == "assistant"

    para = normalizer.handle_update(chunk("\n\n"), turn)
    assert len(para) == 1
    assert para[0].data["message_id"] == first[0].data["message_id"]

    img = normalizer.handle_update(
        {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "image", "data": "x", "mimeType": "image/png"},
        },
        turn,
    )
    assert len(img) == 1
    assert img[0].data["content"]["type"] == "image"
    assert img[0].data["block_index"] == 1

    normalizer.handle_update(
        {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Bash"}, turn
    )
    assert normalizer.handle_update(chunk("", "agent_thought_chunk"), turn) == []
    after_tool = normalizer.handle_update(chunk("plum shore violet sand after"), turn)
    assert after_tool[0].data["message_id"] != first[0].data["message_id"]


def test_tool_call_action_fixity() -> None:
    """Test that tool call action fixity."""
    collected = run_fixture("tool_lifecycle")
    tools = [item for item in collected if item["event"] == EVENT_TOOL_CALL]
    t1 = [item for item in tools if item["data"]["tool_call_id"] == "t1"]
    t2 = [item for item in tools if item["data"]["tool_call_id"] == "t2"]

    assert t1[0]["data"]["action"] == "read_file"
    assert t1[0]["data"]["targets"] == ["/ws/src/api.py", "/abs/loc.py"]

    assert t1[1]["data"]["action"] == "read_file"
    assert t1[1]["data"]["status"] == "in_progress"
    assert t1[2]["data"]["status"] == "completed"
    assert t1[2]["data"]["raw"] == {
        "rawInput": {"file_path": "src/api.py"},
        "rawOutput": {"lines": 3},
    }

    assert t2[0]["data"]["action"] == "other"
    assert t2[1]["data"]["action"] == "edit_file"
    assert t2[1]["data"]["targets"] == ["/ws/src/b.txt"]

    assert t2[2]["data"]["action"] == "edit_file"


def test_open_tool_calls_tracking() -> None:
    """Test that open tool calls tracking."""
    turn = TurnContext(session_id="cs_1", provider="opencode")
    normalizer = Normalizer("cs_1", "opencode", "baton@test/01", "sess_x", WORKDIR)
    normalizer.handle_update({"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "A"}, turn)
    normalizer.handle_update({"sessionUpdate": "tool_call", "toolCallId": "t2", "title": "B"}, turn)
    assert normalizer.open_tool_calls() == ["t1", "t2"]
    normalizer.handle_update(
        {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "status": "completed"}, turn
    )
    assert normalizer.open_tool_calls() == ["t2"]


def test_mode_switch_tool_frames_suppressed() -> None:
    """Test that mode switch tool frames suppressed."""
    turn = TurnContext(session_id="cs_1", provider="kimi")
    normalizer = Normalizer("cs_1", "kimi", "baton@test/01", "sess_x", WORKDIR)
    collected: list = []

    collected += normalizer.handle_update(
        {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "ExitPlanMode"}, turn
    )

    collected += normalizer.handle_update(
        {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "status": "in_progress"}, turn
    )
    collected += normalizer.handle_update(
        {
            "sessionUpdate": "tool_call_update",
            "toolCallId": "t1",
            "status": "completed",
            "rawOutput": "approved",
        },
        turn,
    )

    collected += normalizer.handle_update(
        {
            "sessionUpdate": "tool_call",
            "toolCallId": "t2",
            "title": "ExitPlanMode",
            "rawInput": {"allowedPrompts": [], "plan": "# p"},
        },
        turn,
    )
    assert collected == []
    assert normalizer.open_tool_calls() == []

    kept = normalizer.handle_update(
        {
            "sessionUpdate": "tool_call",
            "toolCallId": "t3",
            "title": "Bash",
            "rawInput": {"command": "ls"},
        },
        turn,
    )
    assert [event.event for event in kept] == [EVENT_TOOL_CALL]
    assert normalizer.open_tool_calls() == ["t3"]


def test_end_turn_switches_message() -> None:
    """Test that end turn switches message."""
    turn = TurnContext(session_id="cs_1", provider="opencode")
    normalizer = Normalizer("cs_1", "opencode", "baton@test/01", "sess_x", WORKDIR)
    first = normalizer.handle_update(
        {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "a"}}, turn
    )
    normalizer.end_turn()
    second = normalizer.handle_update(
        {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "b"}}, turn
    )
    id1 = first[0].data["message_id"]
    id2 = second[0].data["message_id"]
    assert id1 != id2
    assert first[0].data["synthetic_message_id"] and second[0].data["synthetic_message_id"]


class _PatchWithToolMapping:
    """Patch With Tool Mapping."""

    def interpret_meta(self, meta: dict) -> str | None:
        return None

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        return None

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        return None

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        if name == "CustomTool":
            return ("fetch", ["/patched/target.py"])
        return None


def test_patch_layer_is_highest_priority() -> None:
    """Test that patch layer is highest priority."""
    turn = TurnContext(session_id="cs_1", provider="opencode")
    normalizer = Normalizer(
        "cs_1", "opencode", "baton@test/01", "sess_x", WORKDIR, patch=_PatchWithToolMapping()
    )

    events = normalizer.handle_update(
        {
            "sessionUpdate": "tool_call",
            "toolCallId": "p1",
            "title": "custom",
            "name": "CustomTool",
            "kind": "read",
        },
        turn,
    )
    assert events[0].data["action"] == "fetch"
    assert events[0].data["targets"] == ["/patched/target.py"]

    events2 = normalizer.handle_update(
        {
            "sessionUpdate": "tool_call",
            "toolCallId": "p2",
            "title": "read",
            "name": "Read",
            "kind": "read",
            "rawInput": {"file_path": "a.py"},
        },
        turn,
    )
    assert events2[0].data["action"] == "read_file"
    assert events2[0].data["targets"] == [f"{WORKDIR}/a.py"]


def test_pending_p2_updates_are_now_implemented() -> None:
    """Test that pending p2 updates are now implemented."""
    from baton.events import EVENT_NOTICE, EVENT_USAGE
    from baton.providers.acp.normalizer import _IGNORED_UPDATES

    assert "usage_update" not in _IGNORED_UPDATES
    assert "notice" not in _IGNORED_UPDATES

    turn = TurnContext(session_id="cs_1", provider="opencode")
    normalizer = Normalizer("cs_1", "opencode", "baton@test/01", "sess_x", WORKDIR)
    usage = normalizer.handle_update({"sessionUpdate": "usage_update", "used": 1, "size": 2}, turn)
    assert usage[0].event == EVENT_USAGE
    notice = normalizer.handle_update(
        {"sessionUpdate": "notice", "severity": "info", "title": "t", "description": "d"}, turn
    )
    assert notice[0].event == EVENT_NOTICE


def test_session_info_update_promoted_from_ignore_list() -> None:
    """Test that session info update promoted from ignore list."""
    from baton.events import EVENT_SESSION_TITLE
    from baton.providers.acp.normalizer import _IGNORED_UPDATES

    assert "session_info_update" not in _IGNORED_UPDATES

    turn = TurnContext(session_id="cs_1", provider="opencode")
    normalizer = Normalizer("cs_1", "opencode", "baton@test/01", "sess_x", WORKDIR)

    events = normalizer.handle_update(
        {"sessionUpdate": "session_info_update", "title": "refactor the authentication module"},
        turn,
    )
    assert events[0].event == EVENT_SESSION_TITLE
    assert events[0].data == {
        "title": "refactor the authentication module",
        "source": None,
        "previous_title": None,
    }

    events = normalizer.handle_update(
        {
            "sessionUpdate": "session_info_update",
            "title": "fix login timeout when",
            "titleSource": "generated",
            "previousTitle": "refactor the authentication module",
        },
        turn,
    )
    assert events[0].data == {
        "title": "fix login timeout when",
        "source": "generated",
        "previous_title": "refactor the authentication module",
    }

    assert (
        normalizer.handle_update({"sessionUpdate": "session_info_update", "title": ""}, turn) == []
    )
    assert (
        normalizer.handle_update(
            {
                "sessionUpdate": "session_info_update",
                "title": "fix login timeout when",
                "titleSource": "generated",
            },
            turn,
        )
        == []
    )


def _write_kimi_state(kimi_home: Path, session_id: str, state: dict) -> None:
    state_dir = kimi_home / "sessions" / "wd_test" / session_id
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def test_kimi_title_push_verified_against_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that kimi title push verified against state."""
    from baton.events import EVENT_SESSION_TITLE

    monkeypatch.setenv("KIMI_CODE_HOME", str(tmp_path))
    turn = TurnContext(session_id="cs_1", provider="kimi")
    normalizer = Normalizer("cs_1", "kimi", "baton@test/01", "sess_k", WORKDIR)

    _write_kimi_state(
        tmp_path, "sess_k", {"title": "complete prompt original text", "titleKind": "replaceable"}
    )
    assert (
        normalizer.handle_update(
            {"sessionUpdate": "session_info_update", "title": "complete prompt original text"},
            turn,
        )
        == []
    )

    normalizer_missing = Normalizer("cs_1", "kimi", "baton@test/01", "sess_missing", WORKDIR)
    assert (
        normalizer_missing.handle_update(
            {"sessionUpdate": "session_info_update", "title": "any title"}, turn
        )
        == []
    )

    _write_kimi_state(
        tmp_path,
        "sess_k",
        {
            "title": "fix login timeout when",
            "titleKind": "generated",
            "isCustomTitle": False,
        },
    )
    events = normalizer.handle_update(
        {"sessionUpdate": "session_info_update", "title": "complete prompt original text"}, turn
    )
    assert events[0].event == EVENT_SESSION_TITLE
    assert events[0].data == {
        "title": "fix login timeout when",
        "source": "generated",
        "previous_title": None,
    }

    _write_kimi_state(
        tmp_path,
        "sess_k",
        {"title": "pond birch shore iris session", "titleKind": "generated", "isCustomTitle": True},
    )
    events = normalizer.handle_update(
        {"sessionUpdate": "session_info_update", "title": "pond birch shore iris session"}, turn
    )
    assert events[0].data == {
        "title": "pond birch shore iris session",
        "source": "custom",
        "previous_title": None,
    }

    events = normalizer.handle_update(
        {
            "sessionUpdate": "session_info_update",
            "title": "directly title",
            "titleSource": "generated",
        },
        turn,
    )
    assert events[0].data == {
        "title": "directly title",
        "source": "generated",
        "previous_title": None,
    }


def test_last_usage_update_tracked_for_turn_finished() -> None:
    """Test that last usage update tracked for turn finished."""
    turn = TurnContext(session_id="cs_1", provider="opencode")
    normalizer = Normalizer("cs_1", "opencode", "baton@test/01", "sess_x", WORKDIR)
    assert normalizer.last_usage_update() is None
    normalizer.handle_update({"sessionUpdate": "usage_update", "used": 1, "size": 2}, turn)
    normalizer.handle_update(
        {
            "sessionUpdate": "usage_update",
            "used": 9,
            "size": 20,
            "cost": {"amount": 0.1, "currency": "USD"},
        },
        turn,
    )
    assert normalizer.last_usage_update() == {
        "used": 9,
        "size": 20,
        "cost": {"amount": 0.1, "currency": "USD"},
    }

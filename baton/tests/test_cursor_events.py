"""Test cursor events module."""

from baton.providers.cursor.events import CursorEventTranslator


def _translate(event: dict):
    translator = CursorEventTranslator()
    outcome = translator.handle(event)
    return outcome, translator


def test_thinking_delta_to_thought_chunk() -> None:
    """Test that thinking delta to thought chunk."""
    outcome, _ = _translate(
        {"type": "thinking", "subtype": "delta", "text": "Thinking ", "session_id": "s1"}
    )
    assert outcome.updates == [
        {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "Thinking "}}
    ]


def test_thinking_delta_empty_ignored() -> None:
    """Test that thinking delta empty ignored."""
    outcome, _ = _translate(
        {"type": "thinking", "subtype": "delta", "text": "", "session_id": "s1"}
    )
    assert outcome.updates == []


def test_assistant_partial_to_message_chunk() -> None:
    """Test that assistant partial to message chunk."""
    outcome, _ = _translate(
        {
            "type": "assistant",
            "message": {"role": "assistant", "content": [{"type": "text", "text": "I'll "}]},
            "session_id": "s1",
            "timestamp_ms": 1794375089697,
        }
    )
    assert outcome.updates == [
        {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "I'll "}}
    ]
    assert outcome.message_closed is False


def test_assistant_full_frame_marks_closure_only() -> None:
    """Test that assistant full frame marks closure only."""
    for extra in ({"model_call_id": "mc-1"}, {}):
        outcome, _ = _translate(
            {
                "type": "assistant",
                "message": {"role": "assistant", "content": [{"type": "text", "text": "DONE"}]},
                "session_id": "s1",
                **extra,
            }
        )
        assert outcome.updates == []
        assert outcome.message_closed is True


def test_shell_tool_started_and_completed() -> None:
    """Test that shell tool started and completed."""
    started = {
        "type": "tool_call",
        "subtype": "started",
        "tool_call": {
            "shellToolCall": {"args": {"command": "ls -la", "workingDirectory": "/w"}},
            "toolCallId": "call-1\nfc-2_0",
        },
    }
    outcome, _ = _translate(started)
    assert outcome.updates == [
        {
            "sessionUpdate": "tool_call",
            "toolCallId": "call-1\nfc-2_0",
            "title": "`ls -la`",
            "kind": "execute",
            "status": "in_progress",
            "rawInput": {"command": "ls -la", "workingDirectory": "/w"},
        }
    ]

    completed = {
        "type": "tool_call",
        "subtype": "completed",
        "tool_call": {
            "shellToolCall": {
                "args": {"command": "ls -la", "workingDirectory": "/w"},
                "result": {"exitCode": 0, "stdout": "total 0\n", "stderr": ""},
            },
            "toolCallId": "call-1\nfc-2_0",
        },
    }
    outcome, _ = _translate(completed)
    assert outcome.updates == [
        {
            "sessionUpdate": "tool_call_update",
            "toolCallId": "call-1\nfc-2_0",
            "status": "completed",
            "rawOutput": {"exitCode": 0, "stdout": "total 0\n", "stderr": ""},
        }
    ]


def test_edit_tool_completed_carries_diff_content() -> None:
    """Test that edit tool completed carries diff content."""
    completed = {
        "type": "tool_call",
        "subtype": "completed",
        "tool_call": {
            "editToolCall": {
                "args": {"path": "/w/hello.txt", "streamContent": "hi"},
                "result": {
                    "success": {"path": "/w/hello.txt", "diffString": "--- /dev/null\n+++ hi\n+hi"}
                },
            },
            "toolCallId": "call-e",
        },
    }
    outcome, _ = _translate(completed)
    update = outcome.updates[0]
    assert update["sessionUpdate"] == "tool_call_update"
    assert update["content"] == [
        {
            "type": "diff",
            "path": "/w/hello.txt",
            "oldText": "",
            "newText": "--- /dev/null\n+++ hi\n+hi",
        }
    ]
    assert update["rawOutput"]["success"]["path"] == "/w/hello.txt"


def test_task_tool_titles_and_subagent_reply() -> None:
    """Test that task tool titles and subagent reply."""
    started = {
        "type": "tool_call",
        "subtype": "started",
        "tool_call": {
            "taskToolCall": {
                "args": {"description": "Count files", "prompt": "count them", "agentId": "a1"}
            },
            "toolCallId": "call-t",
        },
    }
    outcome, _ = _translate(started)
    assert outcome.updates[0]["title"] == "Task: Count files"
    assert outcome.updates[0]["kind"] == "other"

    completed = {
        "type": "tool_call",
        "subtype": "completed",
        "tool_call": {
            "taskToolCall": {
                "args": {"description": "Count files", "prompt": "count them"},
                "result": {
                    "success": {
                        "conversationSteps": [{"assistantMessage": {"text": "1"}}],
                        "isBackground": False,
                    }
                },
            },
            "toolCallId": "call-t",
        },
    }
    outcome, _ = _translate(completed)
    update = outcome.updates[0]
    assert update["content"] == [{"type": "content", "content": {"type": "text", "text": "1"}}]


def test_unknown_tool_body_preserved() -> None:
    """Test that unknown tool body preserved."""
    started = {
        "type": "tool_call",
        "subtype": "started",
        "tool_call": {"futureToolCall": {"args": {"x": 1}}, "toolCallId": "call-u"},
    }
    outcome, _ = _translate(started)
    update = outcome.updates[0]
    assert update["kind"] == "other"
    assert update["rawInput"]["_toolBody"]["futureToolCall"]["args"] == {"x": 1}


def test_result_success_carries_usage() -> None:
    """Test that result success carries usage."""
    event = {
        "type": "result",
        "subtype": "success",
        "result": "DONE",
        "session_id": "s1",
        "usage": {
            "inputTokens": 198,
            "outputTokens": 32,
            "cacheReadTokens": 14336,
            "cacheWriteTokens": 0,
            "reasoningTokens": 30,
        },
    }
    outcome, translator = _translate(event)
    assert outcome.turn is not None and outcome.turn.done
    assert outcome.turn.stop_reason == "end_turn"
    assert outcome.turn.usage == event["usage"]
    assert translator.last_outcome is outcome.turn


def test_result_error_subtype_is_error_terminal() -> None:
    """Test that result error subtype is error terminal."""
    outcome, _ = _translate(
        {
            "type": "result",
            "subtype": "error_during_execution",
            "is_error": True,
            "result": "fake failure",
            "session_id": "s1",
            "usage": None,
        }
    )
    assert outcome.turn is not None
    assert outcome.turn.stop_reason == "error"
    assert outcome.turn.failed
    assert outcome.turn.error_message == "fake failure"


def test_ignored_event_types() -> None:
    """Test that ignored event types."""
    translator = CursorEventTranslator()
    for event in (
        {"type": "system", "subtype": "init", "session_id": "s1"},
        {"type": "user", "message": {"role": "user", "content": []}, "session_id": "s1"},
        {"type": "thinking", "subtype": "completed", "session_id": "s1"},
        {"type": "future-event", "whatever": 1},
    ):
        outcome = translator.handle(event)
        assert outcome.updates == []
        assert outcome.turn is None
        assert outcome.message_closed is False

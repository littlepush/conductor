"""Test codex events module."""

from baton.events import TOOL_STATUS_CANCELLED
from baton.providers.codex.events import CodexEventTranslator
from baton.usage import (
    USAGE_ERROR_COUNTER_RESET,
    USAGE_ERROR_INCONSISTENT,
    USAGE_ERROR_MISSING_BASELINE,
    USAGE_STATUS_COMPLETE,
    USAGE_STATUS_PARTIAL,
    USAGE_STATUS_UNAVAILABLE,
)


def _native_usage(
    input_tokens: int,
    output_tokens: int,
    *,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    reasoning_tokens: int = 0,
) -> dict[str, int]:
    return {
        "inputTokens": input_tokens,
        "outputTokens": output_tokens,
        "cachedInputTokens": cache_read_tokens,
        "cacheWriteInputTokens": cache_write_tokens,
        "reasoningOutputTokens": reasoning_tokens,
        "totalTokens": input_tokens + output_tokens,
    }


def _usage_frame(
    total: dict[str, int] | None,
    *,
    last: dict[str, int] | None = None,
    turn_id: str | None = "u1",
    thread_id: str | None = None,
) -> dict:
    params: dict = {"tokenUsage": {"last": last, "total": total}}
    if turn_id is not None:
        params["turnId"] = turn_id
    if thread_id is not None:
        params["threadId"] = thread_id
    return params


def test_agent_delta_streams_chunks_with_item_id() -> None:
    """Test that agent delta streams chunks with item id."""
    translator = CodexEventTranslator()
    outcome = translator.handle(
        "item/agentMessage/delta",
        {"itemId": "m1", "delta": "hello", "threadId": "t1", "turnId": "u1"},
    )
    assert len(outcome.updates) == 1
    update = outcome.updates[0]
    assert update["sessionUpdate"] == "agent_message_chunk"
    assert update["content"]["text"] == "hello"
    assert update["messageId"] == "m1"
    assert outcome.turn is None


def test_agent_delta_empty_ignored() -> None:
    """Test that agent delta empty ignored."""
    translator = CodexEventTranslator()
    outcome = translator.handle(
        "item/agentMessage/delta", {"itemId": "m1", "delta": "", "turnId": "u1"}
    )
    assert outcome.updates == []


def test_turn_scoping_drops_foreign_turn_events() -> None:
    """Test that turn scoping drops foreign turn events."""
    translator = CodexEventTranslator()
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    foreign = translator.handle(
        "item/agentMessage/delta", {"itemId": "m", "delta": "x", "turnId": "u2"}
    )
    assert foreign.updates == []
    own = translator.handle(
        "item/agentMessage/delta", {"itemId": "m", "delta": "x", "turnId": "u1"}
    )
    assert len(own.updates) == 1


def test_reasoning_delta_maps_to_thought_chunk() -> None:
    """Test that reasoning delta maps to thought chunk."""
    translator = CodexEventTranslator()
    for method in ("item/reasoning/summaryTextDelta", "item/reasoning/textDelta"):
        outcome = translator.handle(method, {"itemId": "r1", "delta": "reasoning", "turnId": "u1"})
        assert outcome.updates[0]["sessionUpdate"] == "agent_thought_chunk"
        assert outcome.updates[0]["messageId"] == "r1"


def test_command_execution_started_maps_to_bash_tool_call() -> None:
    """Test that command execution started maps to bash tool call."""
    translator = CodexEventTranslator()
    outcome = translator.handle(
        "item/started",
        {
            "item": {
                "id": "c1",
                "type": "commandExecution",
                "command": "cat a.txt > b.txt",
                "cwd": "/ws",
                "status": "inProgress",
                "exitCode": None,
            },
            "startedAtMs": 1,
            "turnId": "u1",
        },
    )
    update = outcome.updates[0]
    assert update["sessionUpdate"] == "tool_call"
    assert update["toolCallId"] == "c1"
    assert update["title"] == "Bash"
    assert update["kind"] == "execute"
    assert update["status"] == "in_progress"
    assert update["rawInput"]["command"] == "cat a.txt > b.txt"


def test_command_execution_completed_carries_output() -> None:
    """Test that command execution completed carries output."""
    translator = CodexEventTranslator()
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    outcome = translator.handle(
        "item/completed",
        {
            "item": {
                "id": "c1",
                "type": "commandExecution",
                "command": "cat hello.txt",
                "status": "completed",
                "aggregatedOutput": "hi",
                "exitCode": 0,
            },
            "turnId": "u1",
        },
    )
    update = outcome.updates[0]
    assert update["sessionUpdate"] == "tool_call_update"
    assert update["status"] == "completed"
    assert update["content"][0]["content"]["text"] == "hi"
    assert update["rawOutput"] == "hi"
    assert outcome.completed_item_ids == ["c1"]


def test_command_execution_failed_maps_failed() -> None:
    """Test that command execution failed maps failed."""
    translator = CodexEventTranslator()
    outcome = translator.handle(
        "item/completed",
        {
            "item": {
                "id": "c1",
                "type": "commandExecution",
                "command": "false",
                "status": "failed",
                "aggregatedOutput": "boom",
            },
            "turnId": "u1",
        },
    )
    assert outcome.updates[0]["status"] == "failed"


def test_file_change_maps_edit_tool_with_paths() -> None:
    """Test that file change maps edit tool with paths."""
    translator = CodexEventTranslator()
    outcome = translator.handle(
        "item/started",
        {
            "item": {
                "id": "f1",
                "type": "fileChange",
                "status": "completed",
                "changes": [
                    {"path": "a.py", "kind": "modify", "diff": "--- a\n+++ b"},
                ],
            },
            "turnId": "u1",
        },
    )
    update = outcome.updates[0]
    assert update["title"] == "Edit"
    assert update["kind"] == "edit"
    assert update["rawInput"]["paths"] == {"a.py": ["--- a\n+++ b"]}

    closed = translator.handle(
        "item/completed",
        {
            "item": {
                "id": "f1",
                "type": "fileChange",
                "status": "completed",
                "changes": [{"path": "a.py", "kind": "modify", "diff": "--- a\n+++ b"}],
            },
            "turnId": "u1",
        },
    )
    assert closed.updates[0]["status"] == "completed"
    assert "+++ b" in closed.updates[0]["rawOutput"]


def test_file_change_declined_maps_cancelled() -> None:
    """Test that file change declined maps cancelled."""
    translator = CodexEventTranslator()
    outcome = translator.handle(
        "item/completed",
        {
            "item": {
                "id": "f1",
                "type": "fileChange",
                "status": "declined",
                "changes": [{"path": "a.py", "kind": "add", "diff": "x"}],
            },
            "turnId": "u1",
        },
    )
    assert outcome.updates[0]["status"] == TOOL_STATUS_CANCELLED


def test_mcp_and_web_search_items_map_tool_calls() -> None:
    """Test that mcp and web search items map tool calls."""
    translator = CodexEventTranslator()
    mcp = translator.handle(
        "item/started",
        {
            "item": {
                "id": "mc1",
                "type": "mcpToolCall",
                "server": "pencil",
                "tool": "export",
                "status": "inProgress",
                "arguments": {"shapeId": "s1"},
            },
            "turnId": "u1",
        },
    )
    update = mcp.updates[0]
    assert update["title"] == "export"
    assert update["rawInput"] == {
        "server": "pencil",
        "tool": "export",
        "arguments": {"shapeId": "s1"},
    }
    web = translator.handle(
        "item/started",
        {
            "item": {"id": "w1", "type": "webSearch", "query": "codex", "status": "inProgress"},
            "turnId": "u1",
        },
    )
    assert web.updates[0]["kind"] == "fetch"
    assert web.updates[0]["rawInput"]["query"] == "codex"


def test_unknown_item_type_kept_whole_in_raw_input() -> None:
    """Test that unknown item type kept whole in raw input."""
    translator = CodexEventTranslator()
    outcome = translator.handle(
        "item/started",
        {
            "item": {"id": "x1", "type": "sleep", "durationMs": 1000},
            "turnId": "u1",
        },
    )
    update = outcome.updates[0]
    assert update["sessionUpdate"] == "tool_call"
    assert update["title"] == "sleep"
    assert update["rawInput"]["durationMs"] == 1000


def test_user_message_and_reasoning_items_not_translated() -> None:
    """Test that user message and reasoning items not translated."""
    translator = CodexEventTranslator()
    for itype in ("userMessage", "reasoning", "plan", "hookPrompt"):
        outcome = translator.handle(
            "item/started", {"item": {"id": "i1", "type": itype}, "turnId": "u1"}
        )
        assert outcome.updates == []
        assert outcome.completed_item_ids == []


def test_agent_message_completed_only_sends_tail() -> None:
    """Test that agent message completed only sends tail."""
    translator = CodexEventTranslator()
    translator.handle("item/agentMessage/delta", {"itemId": "m1", "delta": "hello", "turnId": "u1"})
    outcome = translator.handle(
        "item/completed",
        {
            "item": {
                "id": "m1",
                "type": "agentMessage",
                "text": "hello, world",
                "phase": "final_answer",
            },
            "turnId": "u1",
        },
    )
    assert len(outcome.updates) == 1
    assert outcome.updates[0]["content"]["text"] == ", world"

    translator2 = CodexEventTranslator()
    translator2.handle(
        "item/agentMessage/delta", {"itemId": "m2", "delta": "complete", "turnId": "u1"}
    )
    outcome2 = translator2.handle(
        "item/completed",
        {"item": {"id": "m2", "type": "agentMessage", "text": "complete"}, "turnId": "u1"},
    )
    assert outcome2.updates == []


def test_agent_message_completed_without_delta_sends_full_text() -> None:
    """Test that agent message completed without delta sends full text."""
    translator = CodexEventTranslator()
    outcome = translator.handle(
        "item/completed",
        {"item": {"id": "m3", "type": "agentMessage", "text": "entire section"}, "turnId": "u1"},
    )
    assert outcome.updates[0]["content"]["text"] == "entire section"


def test_token_usage_uses_cumulative_snapshot_delta() -> None:
    """Repeated snapshots do not add usage, while a later snapshot adds only its delta."""

    translator = CodexEventTranslator()
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    first = _native_usage(
        1000, 200, cache_read_tokens=800, cache_write_tokens=100, reasoning_tokens=50
    )
    outcome = translator.handle(
        "thread/tokenUsage/updated",
        {
            "turnId": "u1",
            "tokenUsage": {
                "last": first,
                "total": first,
            },
            "modelContextWindow": 272000,
        },
    )
    assert outcome.updates == [{"sessionUpdate": "usage_update", "used": 1200, "size": 272000}]
    translator.handle("thread/tokenUsage/updated", _usage_frame(first, last=first))
    second = _native_usage(
        1030,
        205,
        cache_read_tokens=810,
        cache_write_tokens=100,
        reasoning_tokens=52,
    )
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame(second, last=_native_usage(30, 5, cache_read_tokens=10, reasoning_tokens=2)),
    )
    finished = translator.handle("turn/completed", {"turn": {"id": "u1", "status": "completed"}})
    assert finished.turn is not None
    assert finished.turn.usage == {
        "usage_schema_version": 2,
        "input_tokens": 120,
        "output_tokens": 153,
        "cache_read_tokens": 810,
        "cache_write_tokens": 100,
        "reasoning_output_tokens": 52,
        "total_tokens": 1235,
        "usage_status": USAGE_STATUS_COMPLETE,
        "usage_error": None,
    }


def test_turn_completed_maps_exclusive_usage_categories() -> None:
    """Codex input/cache and output/reasoning are separated before writing usage v2."""

    translator = CodexEventTranslator()
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    native = _native_usage(
        1000,
        200,
        cache_read_tokens=800,
        cache_write_tokens=100,
        reasoning_tokens=50,
    )
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame(native, last=native),
    )
    outcome = translator.handle("turn/completed", {"turn": {"id": "u1", "status": "completed"}})
    assert outcome.turn is not None
    assert outcome.turn.done
    assert outcome.turn.stop_reason == "end_turn"
    assert outcome.turn.failed is False
    assert outcome.turn.usage == {
        "usage_schema_version": 2,
        "input_tokens": 100,
        "output_tokens": 150,
        "cache_read_tokens": 800,
        "cache_write_tokens": 100,
        "reasoning_output_tokens": 50,
        "total_tokens": 1200,
        "usage_status": USAGE_STATUS_COMPLETE,
        "usage_error": None,
    }


def test_resume_uses_matching_pre_turn_snapshot_as_baseline() -> None:
    """A resumed thread excludes usage recorded before the new native turn."""

    translator = CodexEventTranslator(thread_id="t1", resumed=True)
    baseline = _native_usage(900, 100, cache_read_tokens=700, reasoning_tokens=20)
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame(baseline, turn_id=None, thread_id="other"),
    )
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame(baseline, turn_id="historical", thread_id="t1"),
    )
    latest_baseline = _native_usage(920, 105, cache_read_tokens=715, reasoning_tokens=22)
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame(latest_baseline, turn_id="historical-2", thread_id="t1"),
    )
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    current = _native_usage(1020, 135, cache_read_tokens=795, reasoning_tokens=32)
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame(
            current,
            last=_native_usage(100, 30, cache_read_tokens=80, reasoning_tokens=10),
            thread_id="t1",
        ),
    )
    outcome = translator.handle("turn/completed", {"turn": {"id": "u1", "status": "completed"}})
    assert outcome.turn is not None
    assert outcome.turn.usage["total_tokens"] == 130
    assert outcome.turn.usage["input_tokens"] == 20
    assert outcome.turn.usage["cache_read_tokens"] == 80
    assert outcome.turn.usage["output_tokens"] == 20
    assert outcome.turn.usage["reasoning_output_tokens"] == 10


def test_resume_counter_reset_before_turn_is_unavailable() -> None:
    """A decreasing pre-turn snapshot makes the resumed turn usage unavailable."""

    translator = CodexEventTranslator(thread_id="t1", resumed=True)
    first = _native_usage(900, 100, cache_read_tokens=700, reasoning_tokens=20)
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame(first, turn_id="historical", thread_id="t1"),
    )
    decreased = _native_usage(800, 100, cache_read_tokens=600, reasoning_tokens=20)
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame(decreased, turn_id="historical-2", thread_id="t1"),
    )
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    current = _native_usage(930, 100, cache_read_tokens=620, reasoning_tokens=20)
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame(current, turn_id=None, thread_id="t1"),
    )

    outcome = translator.handle("turn/completed", {"turn": {"id": "u1", "status": "completed"}})

    assert outcome.turn is not None
    assert outcome.turn.usage["usage_status"] == USAGE_STATUS_UNAVAILABLE
    assert outcome.turn.usage["usage_error"] == USAGE_ERROR_COUNTER_RESET
    assert outcome.turn.usage["total_tokens"] is None


def test_resume_derives_baseline_from_first_owned_snapshot() -> None:
    """A first snapshot with the current turn id may derive the missing resume baseline."""

    translator = CodexEventTranslator(thread_id="t1", resumed=True)
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    last = _native_usage(100, 30, cache_read_tokens=80, reasoning_tokens=10)
    total = _native_usage(1000, 130, cache_read_tokens=780, reasoning_tokens=30)
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame(total, last=last, thread_id="t1"),
    )
    outcome = translator.handle("turn/completed", {"turn": {"id": "u1", "status": "completed"}})
    assert outcome.turn is not None
    assert outcome.turn.usage["total_tokens"] == 130
    assert outcome.turn.usage["usage_status"] == USAGE_STATUS_COMPLETE


def test_resume_without_owned_baseline_is_unavailable() -> None:
    """A snapshot without a turn id cannot establish a resumed turn baseline."""

    translator = CodexEventTranslator(thread_id="t1", resumed=True)
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    total = _native_usage(1000, 130, cache_read_tokens=780, reasoning_tokens=30)
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame(total, last=_native_usage(100, 30), turn_id=None, thread_id="t1"),
    )
    outcome = translator.handle("turn/completed", {"turn": {"id": "u1", "status": "completed"}})
    assert outcome.turn is not None
    assert outcome.turn.usage["usage_status"] == USAGE_STATUS_UNAVAILABLE
    assert outcome.turn.usage["usage_error"] == USAGE_ERROR_MISSING_BASELINE


def test_counter_reset_and_invalid_breakdown_are_unavailable() -> None:
    """Decreasing cumulative counts and impossible category relations are not accepted."""

    translator = CodexEventTranslator()
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    first = _native_usage(100, 20, cache_read_tokens=50)
    translator.handle("thread/tokenUsage/updated", _usage_frame(first, last=first))
    reset = _native_usage(90, 20, cache_read_tokens=40)
    translator.handle("thread/tokenUsage/updated", _usage_frame(reset, last=reset))
    outcome = translator.handle("turn/completed", {"turn": {"id": "u1", "status": "completed"}})
    assert outcome.turn is not None
    assert outcome.turn.usage["usage_error"] == USAGE_ERROR_COUNTER_RESET

    invalid = CodexEventTranslator()
    invalid.handle("turn/started", {"turn": {"id": "u2"}})
    raw = _native_usage(100, 20)
    raw["cachedInputTokens"] = 101
    invalid.handle("thread/tokenUsage/updated", _usage_frame(raw, last=raw, turn_id="u2"))
    failed = invalid.handle("turn/completed", {"turn": {"id": "u2", "status": "completed"}})
    assert failed.turn is not None
    assert failed.turn.usage["usage_error"] == USAGE_ERROR_INCONSISTENT


def test_last_only_usage_is_partial() -> None:
    """A provider version without a cumulative total reports only its trusted last call."""

    translator = CodexEventTranslator()
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    last = _native_usage(100, 20, cache_read_tokens=70, reasoning_tokens=5)
    translator.handle("thread/tokenUsage/updated", _usage_frame(None, last=last))
    outcome = translator.handle("turn/completed", {"turn": {"id": "u1", "status": "completed"}})
    assert outcome.turn is not None
    assert outcome.turn.usage["usage_status"] == USAGE_STATUS_PARTIAL
    assert outcome.turn.usage["usage_error"] == USAGE_ERROR_MISSING_BASELINE
    assert outcome.turn.usage["total_tokens"] is None
    assert outcome.turn.usage["input_tokens"] == 30


def test_incomplete_total_snapshot_is_unavailable() -> None:
    """A present cumulative total with missing dimensions is inconsistent, not partial."""

    translator = CodexEventTranslator()
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    last = _native_usage(100, 20, cache_read_tokens=70)
    translator.handle(
        "thread/tokenUsage/updated",
        _usage_frame({"totalTokens": 120}, last=last),
    )
    outcome = translator.handle("turn/completed", {"turn": {"id": "u1", "status": "completed"}})
    assert outcome.turn is not None
    assert outcome.turn.usage["usage_status"] == USAGE_STATUS_UNAVAILABLE
    assert outcome.turn.usage["usage_error"] == USAGE_ERROR_INCONSISTENT


def test_missing_cache_write_dimension_uses_known_zero() -> None:
    """Older Codex snapshots without cache writes remain complete with a known zero value."""

    translator = CodexEventTranslator()
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    raw = _native_usage(100, 20, cache_read_tokens=70)
    raw.pop("cacheWriteInputTokens")
    translator.handle("thread/tokenUsage/updated", _usage_frame(raw, last=raw))
    outcome = translator.handle("turn/completed", {"turn": {"id": "u1", "status": "completed"}})
    assert outcome.turn is not None
    assert outcome.turn.usage["usage_status"] == USAGE_STATUS_COMPLETE
    assert outcome.turn.usage["cache_write_tokens"] == 0


def test_turn_completed_interrupted_and_failed() -> None:
    """Test that turn completed interrupted and failed."""
    translator = CodexEventTranslator()
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    outcome = translator.handle("turn/completed", {"turn": {"id": "u1", "status": "interrupted"}})
    assert outcome.turn.stop_reason == "cancelled"
    outcome2 = translator.handle("turn/started", {"turn": {"id": "u2"}})
    assert outcome2.turn is None
    outcome3 = translator.handle(
        "turn/completed",
        {"turn": {"id": "u2", "status": "failed", "error": {"message": "quota"}}},
    )
    assert outcome3.turn.failed
    assert outcome3.turn.stop_reason == "error"
    assert outcome3.turn.error_message == "quota"
    assert outcome3.turn.error_data == {"message": "quota"}


def test_foreign_turn_completed_ignored() -> None:
    """Test that foreign turn completed ignored."""
    translator = CodexEventTranslator()
    translator.handle("turn/started", {"turn": {"id": "u1"}})
    outcome = translator.handle("turn/completed", {"turn": {"id": "u9", "status": "completed"}})
    assert outcome.turn is None


def test_name_updated_maps_session_info() -> None:
    """Test that name updated maps session info."""
    translator = CodexEventTranslator()
    outcome = translator.handle(
        "thread/name/updated",
        {"title": "new title", "titleSource": "generated"},
    )
    assert outcome.updates == [
        {"sessionUpdate": "session_info_update", "title": "new title", "titleSource": "generated"}
    ]

    assert translator.handle("thread/name/updated", {"previousTitle": "x"}).updates == []
    nested = translator.handle("thread/name/updated", {"thread": {"title": "inline"}})
    assert nested.updates[0]["title"] == "inline"


def test_error_notification_maps_notice_and_unknown_methods_ignored() -> None:
    """Test that error notification maps notice and unknown methods ignored."""
    translator = CodexEventTranslator()
    outcome = translator.handle("error", {"message": "degraded"})
    assert outcome.updates[0]["sessionUpdate"] == "notice"
    assert outcome.updates[0]["severity"] == "error"
    for method in (
        "thread/status/changed",
        "account/updated",
        "mcpServer/startupStatus/updated",
        "future/unknown/method",
    ):
        assert translator.handle(method, {}).updates == []


def test_subagent_activity_registers_label_collab_call_gets_meta() -> None:
    """Test that subagent activity registers label collab call gets meta."""
    translator = CodexEventTranslator()
    activity = translator.handle(
        "item/started",
        {
            "item": {
                "id": "sa1",
                "type": "subAgentActivity",
                "agentPath": "/agents/explore-1",
                "agentThreadId": "at1",
                "kind": "research",
            },
            "turnId": "u1",
        },
    )
    assert activity.updates == []
    collab = translator.handle(
        "item/started",
        {
            "item": {
                "id": "cc1",
                "type": "collabAgentToolCall",
                "agentPath": "/agents/explore-1",
                "agentThreadId": "at1",
                "description": "research",
            },
            "turnId": "u1",
        },
    )
    update = collab.updates[0]
    assert update["sessionUpdate"] == "tool_call"
    assert update["_meta"]["codex/child-agent"]["label"] == "explore-1"
    assert update["_meta"]["codex/child-agent"]["childSessionId"] == "at1"

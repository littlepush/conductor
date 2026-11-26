"""Test zcode events module."""

from baton.providers.zcode.events import ZcodeEventTranslator


def turn_started(turn_id: str = "t1", **payload) -> dict:
    return {"type": "turn.started", "turnId": turn_id, "payload": payload}


def turn_completed(turn_id: str = "t1", **payload) -> dict:
    return {"type": "turn.completed", "turnId": turn_id, "payload": payload}


def streaming(kind: str, delta: str, message_id: str | None = None) -> dict:
    payload = {"kind": kind, "delta": delta}
    if message_id:
        payload["assistantMessageId"] = message_id
    return {"type": "model.streaming", "payload": payload}


def tool_updated(tkind: str, call_id: str, **payload) -> dict:
    return {"type": "tool.updated", "payload": {"kind": tkind, "toolCallId": call_id, **payload}}


def test_text_and_reasoning_delta_with_message_id() -> None:
    """Test that text and reasoning delta with message id."""
    translator = ZcodeEventTranslator()
    assert translator.handle(turn_started()).updates == []

    text = translator.handle(streaming("text_delta", "hello", "m1")).updates
    assert text == [
        {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": "hello"},
            "messageId": "m1",
        }
    ]
    thought = translator.handle(streaming("reasoning_delta", "think", "m1")).updates
    assert thought == [
        {
            "sessionUpdate": "agent_thought_chunk",
            "content": {"type": "text", "text": "think"},
            "messageId": "m1",
        }
    ]

    assert translator.handle(streaming("text_delta", "")).updates == []


def test_streaming_tool_call_caches_input_for_scheduled() -> None:
    """Test that streaming tool call caches input for scheduled."""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    translator.handle(
        {
            "type": "model.streaming",
            "payload": {
                "kind": "tool_call",
                "toolCallId": "c1",
                "toolName": "Bash",
                "input": {"command": "ls -la", "run_in_background": False},
            },
        }
    )
    scheduled = translator.handle(tool_updated("scheduled", "c1")).updates
    assert scheduled == [
        {
            "sessionUpdate": "tool_call",
            "toolCallId": "c1",
            "title": "Bash",
            "kind": "execute",
            "status": "pending",
            "rawInput": {"command": "ls -la", "run_in_background": False},
        }
    ]


def test_tool_lifecycle_started_progress_result() -> None:
    """Test that tool lifecycle started progress result."""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())

    started = translator.handle(tool_updated("started", "c1", toolName="Bash")).updates
    assert started == [
        {
            "sessionUpdate": "tool_call",
            "toolCallId": "c1",
            "title": "Bash",
            "kind": "execute",
            "status": "in_progress",
        }
    ]

    progress = translator.handle(tool_updated("progress", "c1", stdoutTail="file one\n")).updates
    assert len(progress) == 1
    assert progress[0]["sessionUpdate"] == "tool_call_update"
    assert progress[0]["status"] == "in_progress"
    assert progress[0]["content"] == [
        {"type": "content", "content": {"type": "text", "text": "file one\n"}}
    ]

    result = translator.handle(tool_updated("result", "c1", result={"output": "done"})).updates
    assert result[0]["sessionUpdate"] == "tool_call_update"
    assert result[0]["status"] == "completed"
    assert result[0]["rawOutput"] == '{"output": "done"}'


def test_tool_error_terminal() -> None:
    """Test that tool error terminal."""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    translator.handle(tool_updated("scheduled", "c1", toolName="Read", input={"path": "a.py"}))
    failed = translator.handle(
        tool_updated("error", "c1", error={"message": "file missing"})
    ).updates
    assert failed[-1]["status"] == "failed"
    assert failed[-1]["rawOutput"] == '{"message": "file missing"}'


def test_tool_batch_only_backfills_unfinalized() -> None:
    """Test that tool batch only backfills unfinalized."""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    translator.handle(tool_updated("scheduled", "c1", toolName="Read"))
    translator.handle(tool_updated("result", "c1", result="ok"))
    translator.handle(tool_updated("scheduled", "c2", toolName="Read"))

    batch = translator.handle(
        tool_updated("batch", "ignored", toolCallIds=["c1", "c2"], errorCount=1)
    ).updates
    assert batch == [{"sessionUpdate": "tool_call_update", "toolCallId": "c2", "status": "failed"}]


def test_background_bash_reuses_launch_card() -> None:
    """Test that background bash reuses launch card."""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    translator.handle(
        tool_updated(
            "scheduled",
            "c1",
            toolName="Bash",
            input={"command": "npm test", "run_in_background": True},
        )
    )
    updates = translator.handle(
        {
            "type": "session.updated",
            "payload": {
                "taskId": "exec_1",
                "toolCallId": "c1",
                "toolName": "Bash",
                "status": "running",
                "outputTail": "grove snow teal wood\n",
            },
        }
    ).updates
    assert updates == [
        {
            "toolCallId": "c1",
            "title": "exec_1",
            "sessionUpdate": "tool_call",
            "kind": "other",
            "status": "in_progress",
        }
    ]
    done = translator.handle(
        {
            "type": "session.updated",
            "payload": {
                "taskId": "exec_1",
                "toolCallId": "c1",
                "status": "completed",
                "outputTail": "completed\n",
            },
        }
    ).updates
    assert done[0]["toolCallId"] == "c1"
    assert done[0]["status"] == "completed"


def test_background_agent_mints_new_card() -> None:
    """Test that background agent mints new card."""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    updates = translator.handle(
        {
            "type": "session.updated",
            "payload": {
                "taskId": "agent_1",
                "status": "running",
                "description": "read file",
            },
        }
    ).updates
    assert updates[0]["sessionUpdate"] == "tool_call"
    assert updates[0]["toolCallId"].startswith("bg_agent_1_")
    assert updates[0]["status"] == "in_progress"


def test_background_turn_events_dropped() -> None:
    """Test that background turn events dropped."""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started("t1"))
    translator.handle(
        {"type": "turn.started", "turnId": "t2", "payload": {"inputSource": "background_task"}}
    )
    assert (
        translator.handle(streaming("text_delta", "after sun jade glade teal result")).updates == []
    )
    outcome = translator.handle(turn_completed("t2"))
    assert outcome.turn is None

    outcome = translator.handle(turn_completed("t1", resultType="success"))
    assert outcome.turn is not None and outcome.turn.done is True


def test_foreign_turn_events_dropped() -> None:
    """Test that foreign turn events dropped."""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started("t1"))
    translator.handle({"type": "turn.started", "turnId": "internal", "payload": {}})
    assert translator.handle(streaming("text_delta", "snow harbor elm jade")).updates == []
    outcome = translator.handle(turn_completed("internal"))
    assert outcome.turn is None

    assert translator.handle(streaming("text_delta", "body")).updates != []
    outcome = translator.handle(turn_completed("t1", resultType="success"))
    assert outcome.turn is not None and outcome.turn.done


def test_turn_completed_success_maps_end_turn_with_usage() -> None:
    translator = ZcodeEventTranslator()
    translator.handle(turn_started("t1"))
    outcome = translator.handle(
        turn_completed("t1", resultType="success", usage={"inputTokens": 1100, "outputTokens": 34})
    )
    assert outcome.turn is not None
    assert outcome.turn.done is True
    assert outcome.turn.stop_reason == "end_turn"
    assert outcome.turn.failed is False
    assert outcome.turn.usage == {"inputTokens": 1100, "outputTokens": 34}


def test_turn_failed_carries_error_message() -> None:
    translator = ZcodeEventTranslator()
    translator.handle(turn_started("t1"))
    outcome = translator.handle(
        {
            "type": "turn.failed",
            "turnId": "t1",
            "payload": {"error": {"code": 1308, "message": "prompt is running"}},
        }
    )
    assert outcome.turn is not None
    assert outcome.turn.stop_reason == "error"
    assert outcome.turn.failed is True
    assert outcome.turn.error_message == "prompt is running"


def test_turn_terminal_turnid_mismatch_ignored() -> None:
    """Test that turn terminal turnid mismatch ignored."""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started("t1"))
    outcome = translator.handle(turn_completed("someone-else"))
    assert outcome.turn is None


def test_session_updated_usage_frame() -> None:
    """Test that session updated usage frame."""
    translator = ZcodeEventTranslator()
    updates = translator.handle(
        {
            "type": "session.updated",
            "payload": {"usage": {"inputTokens": 1234}, "contextWindow": 32000},
        }
    ).updates
    assert updates == [{"sessionUpdate": "usage_update", "used": 1234, "size": 32000}]


def test_unknown_event_types_ignored() -> None:
    """Test that unknown event types ignored."""
    translator = ZcodeEventTranslator()
    for etype in ("state.updated", "turn.steerQueued", "turn.terminal"):
        outcome = translator.handle({"type": etype, "payload": {}})
        assert outcome.updates == [] and outcome.turn is None


def test_title_updated_translated() -> None:
    """Test that title updated translated."""
    translator = ZcodeEventTranslator()
    updates = translator.handle(
        {
            "type": "session.titleUpdated",
            "payload": {
                "title": "fix login timeout when",
                "previousTitle": "new session",
                "source": "generated",
            },
        }
    ).updates
    assert updates == [
        {
            "sessionUpdate": "session_info_update",
            "title": "fix login timeout when",
            "titleSource": "generated",
            "previousTitle": "new session",
        }
    ]


def test_title_updated_empty_title_ignored() -> None:
    """Test that title updated empty title ignored."""
    translator = ZcodeEventTranslator()
    outcome = translator.handle({"type": "session.titleUpdated", "payload": {"title": ""}})
    assert outcome.updates == [] and outcome.turn is None
    updates = translator.handle(
        {"type": "session.titleUpdated", "payload": {"title": "only with title"}}
    ).updates
    assert updates == [{"sessionUpdate": "session_info_update", "title": "only with title"}]


def test_title_updated_passes_turn_guards() -> None:
    """Test that title updated passes turn guards."""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started("t1"))

    translator.handle(turn_started("t-other"))
    updates = translator.handle(
        {
            "type": "session.titleUpdated",
            "turnId": "t-other",
            "payload": {"title": "title birch orchid bay spring", "source": "generated"},
        }
    ).updates
    assert updates == [
        {
            "sessionUpdate": "session_info_update",
            "title": "title birch orchid bay spring",
            "titleSource": "generated",
        }
    ]


def session_updated(**payload) -> dict:
    return {"type": "session.updated", "payload": payload}


AGENT_ID = "agent_38a201bd-56de-40f9-9755-900a5183f7bb"

MIRRORED_CALL_ID = f"tool_subagent_{AGENT_ID}_call_55cf65bd816b4b5e8d2512b1"


def subagent_tool_frame(tkind: str, **extra) -> dict:
    return {
        "type": "tool.updated",
        "payload": {
            "kind": tkind,
            "toolCallId": MIRRORED_CALL_ID,
            "source": "subagent",
            "agentId": AGENT_ID,
            "agentType": "Explore",
            "childSessionId": f"sess_subagent_{AGENT_ID}",
            "childToolCallId": "call_55cf65bd816b4b5e8d2512b1",
            "parentToolCallId": "call_d6abe8cfe1204f8d9b2fa1d5",
            "description": "Explore podium human-input paths",
            **extra,
        },
    }


def test_subagent_tool_frames_carry_meta() -> None:
    """Test that subagent tool frames carry meta."""
    translator = ZcodeEventTranslator()
    assert translator.handle(turn_started()).updates == []

    updates = translator.handle(
        subagent_tool_frame("scheduled", toolName="Grep", input={"pattern": "decline"})
    ).updates
    assert updates == [
        {
            "sessionUpdate": "tool_call",
            "toolCallId": MIRRORED_CALL_ID,
            "title": "Grep",
            "kind": "search",
            "status": "pending",
            "rawInput": {"pattern": "decline"},
            "_meta": {
                "zcode/child-agent": {
                    "agentId": AGENT_ID,
                    "label": "Explore podium human-input paths",
                    "childSessionId": f"sess_subagent_{AGENT_ID}",
                    "parentToolCallId": "call_d6abe8cfe1204f8d9b2fa1d5",
                }
            },
        }
    ]

    updates = translator.handle(subagent_tool_frame("result", result="done")).updates
    assert updates[-1]["_meta"]["zcode/child-agent"]["label"] == "Explore podium human-input paths"


def test_subagent_tool_frame_without_description_uses_agent_type() -> None:
    """Test that subagent tool frame without description uses agent type."""
    translator = ZcodeEventTranslator()
    frame = subagent_tool_frame("scheduled", toolName="Read")
    del frame["payload"]["description"]
    updates = translator.handle(frame).updates
    assert updates[0]["_meta"]["zcode/child-agent"]["label"] == "Explore"

    frame2 = subagent_tool_frame("scheduled", toolName="Read")
    frame2["payload"]["toolCallId"] = f"tool_subagent_{AGENT_ID}_call_ff00"
    del frame2["payload"]["description"]
    del frame2["payload"]["agentType"]
    updates = translator.handle(frame2).updates
    assert updates[0]["_meta"]["zcode/child-agent"]["label"] == AGENT_ID[:12]


def test_subagent_lifecycle_registers_label() -> None:
    """Test that subagent lifecycle registers label."""
    translator = ZcodeEventTranslator()
    assert (
        translator.handle(
            session_updated(
                agentId=AGENT_ID,
                agentType="Explore",
                childSessionId=f"sess_subagent_{AGENT_ID}",
                description="Explore podium human-input paths",
                background=False,
            )
        ).updates
        == []
    )

    frame = subagent_tool_frame("scheduled", toolName="Read")
    updates = translator.handle(frame).updates
    assert updates[0]["_meta"]["zcode/child-agent"]["label"] == "Explore podium human-input paths"


def test_subagent_lifecycle_frame_emits_no_updates() -> None:
    """Test that subagent lifecycle frame emits no updates."""
    translator = ZcodeEventTranslator()
    assert (
        translator.handle(
            session_updated(
                agentId=AGENT_ID,
                childSessionId=f"sess_subagent_{AGENT_ID}",
                status="completed",
            )
        ).updates
        == []
    )
    usage = translator.handle(
        {
            "type": "session.updated",
            "payload": {"usage": {"inputTokens": 99}, "contextWindow": 1000},
        }
    ).updates
    assert usage == [{"sessionUpdate": "usage_update", "used": 99, "size": 1000}]


def mirrored_frame(call_id: str, tkind: str, **extra) -> dict:
    """Mirrored frame."""
    frame = subagent_tool_frame(tkind, **extra)
    frame["payload"]["toolCallId"] = call_id
    return frame


def stopped_frame(**payload) -> dict:
    """Stopped frame."""
    base = {
        "agentId": AGENT_ID,
        "agentType": "Explore",
        "childSessionId": f"sess_subagent_{AGENT_ID}",
        "parentToolCallId": "call_d6abe8cfe1204f8d9b2fa1d5",
    }
    base.update(payload)
    return session_updated(**base)


def test_subagent_stopped_settles_unfinished_calls() -> None:
    """Test that subagent stopped settles unfinished calls."""
    orphan_id = f"tool_subagent_{AGENT_ID}_call_53763d9c5bf441d9a91336e1"
    done_id = f"tool_subagent_{AGENT_ID}_call_554af4a8cf5015aabbccddee"
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())

    translator.handle(
        session_updated(
            agentId=AGENT_ID,
            agentType="Explore",
            childSessionId=f"sess_subagent_{AGENT_ID}",
            description="Explore podium human-input paths",
            background=False,
        )
    )
    translator.handle(
        mirrored_frame(
            orphan_id, "scheduled", toolName="Bash", input={"command": "sed -n 1,2p a.md"}
        )
    )
    translator.handle(
        mirrored_frame(done_id, "scheduled", toolName="Bash", input={"command": "ls"})
    )
    translator.handle(mirrored_frame(done_id, "result", result="ok"))

    stopped = translator.handle(stopped_frame(status="completed")).updates
    assert stopped == [
        {
            "sessionUpdate": "tool_call_update",
            "toolCallId": orphan_id,
            "status": "cancelled",
            "_meta": {
                "zcode/child-agent": {
                    "agentId": AGENT_ID,
                    "label": "Explore podium human-input paths",
                    "childSessionId": f"sess_subagent_{AGENT_ID}",
                    "parentToolCallId": "call_d6abe8cfe1204f8d9b2fa1d5",
                }
            },
        }
    ]


def test_subagent_stopped_with_phase_field_settles_too() -> None:
    """Test that subagent stopped with phase field settles too."""
    orphan_id = f"tool_subagent_{AGENT_ID}_call_aabbccddeeff00112233"
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    translator.handle(
        mirrored_frame(orphan_id, "scheduled", toolName="Grep", input={"pattern": "x"})
    )
    stopped = translator.handle(stopped_frame(phase="stopped")).updates
    assert stopped[0]["toolCallId"] == orphan_id
    assert stopped[0]["status"] == "cancelled"


def test_spawned_frame_keeps_unfinished_calls() -> None:
    """Test that spawned frame keeps unfinished calls."""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    translator.handle(
        mirrored_frame(MIRRORED_CALL_ID, "scheduled", toolName="Read", input={"path": "a.py"})
    )
    spawned = translator.handle(
        session_updated(
            agentId=AGENT_ID,
            agentType="Explore",
            childSessionId=f"sess_subagent_{AGENT_ID}",
            description="Explore podium human-input paths",
            background=False,
        )
    ).updates
    assert spawned == []
    done = translator.handle(mirrored_frame(MIRRORED_CALL_ID, "result", result="ok")).updates
    assert done[-1]["status"] == "completed"


def test_subagent_stopped_settles_only_own_agent_calls() -> None:
    """Test that subagent stopped settles only own agent calls."""
    other_agent = "agent_99aabbccddeeff"
    other_id = f"tool_subagent_{other_agent}_call_x"
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    translator.handle(
        mirrored_frame(MIRRORED_CALL_ID, "scheduled", toolName="Read", input={"path": "a.py"})
    )
    other_frame = mirrored_frame(other_id, "scheduled", toolName="Read", input={"path": "b.py"})
    other_frame["payload"]["agentId"] = other_agent
    translator.handle(other_frame)

    stopped = translator.handle(stopped_frame(status="failed")).updates
    assert [item["toolCallId"] for item in stopped] == [MIRRORED_CALL_ID]
    assert stopped[0]["status"] == "cancelled"


def test_plain_tool_frames_have_no_meta() -> None:
    """Test that plain tool frames have no meta."""
    translator = ZcodeEventTranslator()
    updates = translator.handle(
        tool_updated("scheduled", "call_1", toolName="Read", input={"path": "/a"})
    ).updates
    assert updates and "_meta" not in updates[0]


def test_zcode_patch_interprets_child_agent_meta() -> None:
    """Test that zcode patch interprets child agent meta."""
    from baton.providers.zcode.patch import ZcodePatch

    patch = ZcodePatch()
    assert (
        patch.interpret_meta({"zcode/child-agent": {"agentId": AGENT_ID, "label": "probe podium"}})
        == "probe podium"
    )
    assert patch.interpret_meta({"opencode/child-session": {"id": "s1"}}) is None
    assert patch.interpret_meta({}) is None


def test_normalizer_zcode_subagent_end_to_end() -> None:
    """Test that normalizer zcode subagent end to end."""
    from baton.providers.acp.normalizer import Normalizer
    from baton.providers.base import TurnContext
    from baton.providers.zcode.patch import ZcodePatch

    translator = ZcodeEventTranslator()
    normalizer = Normalizer(
        ctx_session_id="cs_1",
        provider="zcode",
        baton_instance="baton@test/01",
        agent_session_id="sess_x",
        workdir="/ws",
        patch=ZcodePatch(),
    )
    turn = TurnContext(session_id="cs_1", provider="zcode")
    translator.handle(turn_started())
    for frame in (
        session_updated(
            agentId=AGENT_ID,
            agentType="Explore",
            childSessionId=f"sess_subagent_{AGENT_ID}",
            description="Explore podium human-input paths",
        ),
        subagent_tool_frame("scheduled", toolName="Grep", input={"pattern": "decline"}),
    ):
        for update in translator.handle(frame).updates:
            events = normalizer.handle_update(update, turn)
            for event in events:
                if event.event == "tool_call":
                    assert event.subagent == "Explore podium human-input paths"

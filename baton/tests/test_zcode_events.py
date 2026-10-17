"""zcode 事件翻译层测试：zcode session/event → ACP 形态 update 字典。

钉住与 zcode-acp 实测结论一一对应的行为：流式工具入参缓存、工具状态机、
batch 收尾、后台任务两种卡片形态、后台/外来 turn 的事件丢弃、turn 终态与
计费级 usage。
"""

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


# ---- 内容流 ----


def test_text_and_reasoning_delta_with_message_id() -> None:
    """text / reasoning 增量 → agent_message_chunk / agent_thought_chunk，带 messageId。"""
    translator = ZcodeEventTranslator()
    assert translator.handle(turn_started()).updates == []

    text = translator.handle(streaming("text_delta", "你好", "m1")).updates
    assert text == [
        {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": "你好"},
            "messageId": "m1",
        }
    ]
    thought = translator.handle(streaming("reasoning_delta", "想一想", "m1")).updates
    assert thought == [
        {
            "sessionUpdate": "agent_thought_chunk",
            "content": {"type": "text", "text": "想一想"},
            "messageId": "m1",
        }
    ]
    # 空 delta 不出帧
    assert translator.handle(streaming("text_delta", "")).updates == []


def test_streaming_tool_call_caches_input_for_scheduled() -> None:
    """先流式声明工具入参、后 scheduled 帧省略 input：用缓存补齐。"""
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


# ---- 工具状态机 ----


def test_tool_lifecycle_started_progress_result() -> None:
    """started（补建卡）→ progress（增量输出）→ result（终态）。"""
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

    progress = translator.handle(tool_updated("progress", "c1", stdoutTail="文件一\n")).updates
    assert len(progress) == 1
    assert progress[0]["sessionUpdate"] == "tool_call_update"
    assert progress[0]["status"] == "in_progress"
    assert progress[0]["content"] == [
        {"type": "content", "content": {"type": "text", "text": "文件一\n"}}
    ]

    result = translator.handle(tool_updated("result", "c1", result={"output": "done"})).updates
    assert result[0]["sessionUpdate"] == "tool_call_update"
    assert result[0]["status"] == "completed"
    assert result[0]["rawOutput"] == '{"output": "done"}'


def test_tool_error_terminal() -> None:
    """error 帧 → failed 终态，错误对象渲染为文本。"""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    translator.handle(tool_updated("scheduled", "c1", toolName="Read", input={"path": "a.py"}))
    failed = translator.handle(tool_updated("error", "c1", error={"message": "文件不存在"})).updates
    assert failed[-1]["status"] == "failed"
    assert failed[-1]["rawOutput"] == '{"message": "文件不存在"}'


def test_tool_batch_only_backfills_unfinalized() -> None:
    """batch 只补「见过卡但没终态」的 id；errorCount>0 → failed。"""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    translator.handle(tool_updated("scheduled", "c1", toolName="Read"))
    translator.handle(tool_updated("result", "c1", result="ok"))  # c1 已终态
    translator.handle(tool_updated("scheduled", "c2", toolName="Read"))

    batch = translator.handle(
        tool_updated("batch", "ignored", toolCallIds=["c1", "c2"], errorCount=1)
    ).updates
    assert batch == [{"sessionUpdate": "tool_call_update", "toolCallId": "c2", "status": "failed"}]


# ---- 后台任务 ----


def test_background_bash_reuses_launch_card() -> None:
    """后台 Bash（入参 run_in_background=true 且启动卡已见）：生命周期归启动卡。"""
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
                "outputTail": "跑着\n",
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
                "outputTail": "完成\n",
            },
        }
    ).updates
    assert done[0]["toolCallId"] == "c1"
    assert done[0]["status"] == "completed"


def test_background_agent_mints_new_card() -> None:
    """后台 Agent（无 toolCallId）：按 taskId 开新卡，running → completed。"""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    updates = translator.handle(
        {
            "type": "session.updated",
            "payload": {"taskId": "agent_1", "status": "running", "description": "读文件"},
        }
    ).updates
    assert updates[0]["sessionUpdate"] == "tool_call"
    assert updates[0]["toolCallId"].startswith("bg_agent_1_")
    assert updates[0]["status"] == "in_progress"


def test_background_turn_events_dropped() -> None:
    """后台任务完成触发的自动 turn（inputSource=background_task）：事件全部丢弃。

    翻译器与 prompt 一一对应（一个 session/send 一个实例），后台 turn 的
    终态帧不得触发用户 prompt 的退出判据。
    """
    translator = ZcodeEventTranslator()
    translator.handle(turn_started("t1"))
    translator.handle(
        {"type": "turn.started", "turnId": "t2", "payload": {"inputSource": "background_task"}}
    )
    assert translator.handle(streaming("text_delta", "后台结果")).updates == []
    outcome = translator.handle(turn_completed("t2"))
    assert outcome.turn is None  # 不是用户 turn 的终态
    # 用户 turn 自己的终态照常生效
    outcome = translator.handle(turn_completed("t1", resultType="success"))
    assert outcome.turn is not None and outcome.turn.done is True


def test_foreign_turn_events_dropped() -> None:
    """turnId 换了（后端内部 turn）：它的事件与终态都丢弃。"""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started("t1"))
    translator.handle({"type": "turn.started", "turnId": "internal", "payload": {}})
    assert translator.handle(streaming("text_delta", "内部")).updates == []
    outcome = translator.handle(turn_completed("internal"))
    assert outcome.turn is None
    # 本 turn 的事件恢复正常处理；本 turn 的终态照常生效
    assert translator.handle(streaming("text_delta", "正文")).updates != []
    outcome = translator.handle(turn_completed("t1", resultType="success"))
    assert outcome.turn is not None and outcome.turn.done


# ---- turn 终态与 usage ----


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
    """turnId 与本 turn 不符的终态帧忽略（防止误判终态）。"""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started("t1"))
    outcome = translator.handle(turn_completed("someone-else"))
    assert outcome.turn is None


def test_session_updated_usage_frame() -> None:
    """无 taskId 的 session.updated（usage 帧）→ usage_update（used/size）。"""
    translator = ZcodeEventTranslator()
    updates = translator.handle(
        {
            "type": "session.updated",
            "payload": {"usage": {"inputTokens": 1234}, "contextWindow": 32000},
        }
    ).updates
    assert updates == [{"sessionUpdate": "usage_update", "used": 1234, "size": 32000}]


def test_unknown_event_types_ignored() -> None:
    """已知但无对应的类型安静忽略（前向兼容）。"""
    translator = ZcodeEventTranslator()
    for etype in ("state.updated", "turn.steerQueued", "turn.terminal", "session.titleUpdated"):
        outcome = translator.handle({"type": etype, "payload": {}})
        assert outcome.updates == [] and outcome.turn is None

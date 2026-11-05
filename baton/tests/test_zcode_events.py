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
    for etype in ("state.updated", "turn.steerQueued", "turn.terminal"):
        outcome = translator.handle({"type": etype, "payload": {}})
        assert outcome.updates == [] and outcome.turn is None


def test_title_updated_translated() -> None:
    """session.titleUpdated → session_info_update（title / titleSource / previousTitle）。"""
    translator = ZcodeEventTranslator()
    updates = translator.handle(
        {
            "type": "session.titleUpdated",
            "payload": {
                "title": "修复登录超时",
                "previousTitle": "新会话",
                "source": "generated",
            },
        }
    ).updates
    assert updates == [
        {
            "sessionUpdate": "session_info_update",
            "title": "修复登录超时",
            "titleSource": "generated",
            "previousTitle": "新会话",
        }
    ]


def test_title_updated_empty_title_ignored() -> None:
    """空 title 不上报（无清空语义）；缺 source / previousTitle 不补空键。"""
    translator = ZcodeEventTranslator()
    outcome = translator.handle({"type": "session.titleUpdated", "payload": {"title": ""}})
    assert outcome.updates == [] and outcome.turn is None
    updates = translator.handle(
        {"type": "session.titleUpdated", "payload": {"title": "只有标题"}}
    ).updates
    assert updates == [{"sessionUpdate": "session_info_update", "title": "只有标题"}]


def test_title_updated_passes_turn_guards() -> None:
    """标题是会话级事件：后台 / 外来 turn 丢弃守卫生效期间也要转发。"""
    translator = ZcodeEventTranslator()
    translator.handle(turn_started("t1"))
    # 外来 turn 插入（turnId 不同）→ 丢弃守卫激活
    translator.handle(turn_started("t-other"))
    updates = translator.handle(
        {
            "type": "session.titleUpdated",
            "turnId": "t-other",
            "payload": {"title": "标题不受守卫影响", "source": "generated"},
        }
    ).updates
    assert updates == [
        {
            "sessionUpdate": "session_info_update",
            "title": "标题不受守卫影响",
            "titleSource": "generated",
        }
    ]


# ---- 子代理归属（tool.updated 的 source/agentId → _meta，ZcodePatch 读标签）----


def session_updated(**payload) -> dict:
    return {"type": "session.updated", "payload": payload}


AGENT_ID = "agent_38a201bd-56de-40f9-9755-900a5183f7bb"
# zcode 转发子代理工具时改写的 callId：tool_subagent_<agentId>_<childToolCallId>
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
    """子代理转发的工具帧 → 每个 update 挂 _meta（标签取载荷 description）。"""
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
    # 后续帧（result）同样带 _meta
    updates = translator.handle(subagent_tool_frame("result", result="done")).updates
    assert updates[-1]["_meta"]["zcode/child-agent"]["label"] == "Explore podium human-input paths"


def test_subagent_tool_frame_without_description_uses_agent_type() -> None:
    """载荷缺 description 时标签退到 agentType，再退到 agentId 前缀。"""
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
    """生命周期帧（映射成 session.updated 的 spawned）先登记标签，工具帧优先用它。"""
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
    # 工具帧自身的 description 缺席 / 不一致时，以登记表为准
    frame = subagent_tool_frame("scheduled", toolName="Read")
    updates = translator.handle(frame).updates
    assert updates[0]["_meta"]["zcode/child-agent"]["label"] == "Explore podium human-input paths"


def test_subagent_lifecycle_frame_emits_no_updates() -> None:
    """生命周期帧本身不出 update，也不干扰 usage / taskId 两条既有路径。"""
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
    """换一个 toolCallId 的子代理转发工具帧（并行多调用的测试要用）。"""
    frame = subagent_tool_frame(tkind, **extra)
    frame["payload"]["toolCallId"] = call_id
    return frame


def stopped_frame(**payload) -> dict:
    """子代理 stopped 生命周期帧（映射成 session.updated，带 agentId 归属）。"""
    base = {
        "agentId": AGENT_ID,
        "agentType": "Explore",
        "childSessionId": f"sess_subagent_{AGENT_ID}",
        "parentToolCallId": "call_d6abe8cfe1204f8d9b2fa1d5",
    }
    base.update(payload)
    return session_updated(**base)


def test_subagent_stopped_settles_unfinished_calls() -> None:
    """stopped 生命周期帧 → 该 agent 名下无终态的调用补 cancelled（带 _meta 归属）。

    真实场景（2026-11-05 会话 cs_01m6pd39 实测）：子代理并行宣布两个调用，
    zcode 只执行了一个，另一个停在 scheduled；批量收尾帧不转发子代理调用，
    没有这条结算的话显示端会永远显示"进行中"。
    """
    orphan_id = f"tool_subagent_{AGENT_ID}_call_53763d9c5bf441d9a91336e1"
    done_id = f"tool_subagent_{AGENT_ID}_call_554af4a8cf5015aabbccddee"
    translator = ZcodeEventTranslator()
    translator.handle(turn_started())
    # spawned 帧先登记 description：stopped 帧自身不带 description，
    # 结算帧的标签取登记表（真实流程 spawned → 工具 → stopped）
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
    """phase="stopped"（zcode 载荷实际形态）同样命中结算，不依赖 status 字段。"""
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
    """spawned 生命周期帧（无 status 无 phase）不触发结算，后续 result 照常生效。"""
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
    """结算只针对 stopped 帧归属的那个 agent，别的 agent 的调用不动。"""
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
    """主 agent 的工具帧不带 _meta（不做假归属）。"""
    translator = ZcodeEventTranslator()
    updates = translator.handle(
        tool_updated("scheduled", "call_1", toolName="Read", input={"path": "/a"})
    ).updates
    assert updates and "_meta" not in updates[0]


def test_zcode_patch_interprets_child_agent_meta() -> None:
    """ZcodePatch 读 _meta 里的子代理标签；别的形态返回 None。"""
    from baton.providers.zcode.patch import ZcodePatch

    patch = ZcodePatch()
    assert (
        patch.interpret_meta({"zcode/child-agent": {"agentId": AGENT_ID, "label": "探查 podium"}})
        == "探查 podium"
    )
    assert patch.interpret_meta({"opencode/child-session": {"id": "s1"}}) is None
    assert patch.interpret_meta({}) is None


def test_normalizer_zcode_subagent_end_to_end() -> None:
    """翻译器 + Normalizer(patch=ZcodePatch()) → tool_call 事件带 subagent 标签。"""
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

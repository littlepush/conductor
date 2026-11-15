"""normalizer golden file 单测：原始 ACP 报文（JSONL）→ 期望事件（golden JSON）。

fixtures/normalizer/<name>.jsonl     原始 session/update 的 update 对象，一行一个
fixtures/normalizer/expected/<name>.json  期望的事件序列（event + data，envelope 不参与）

golden 首跑自动生成初版并失败提示人工核对；核对无误后固化，此后任何归一化行为
变化都必须显式更新 golden 并在提交说明里写明原因。
"""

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
    """把一个 fixture 的原始报文喂给 normalizer，收集 (event, data) 序列。"""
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
        pytest.fail(f"golden 不存在，已生成初版，请人工核对后重跑：{golden_path}")
    expected = json.loads(golden_path.read_text(encoding="utf-8"))
    assert actual == expected, f"归一化输出与 golden 不一致：{name}"


# ---- 关键保证的显式断言（不完全依赖 golden 的可读性） ----


def test_synthetic_message_id_rules() -> None:
    """agent 不给 messageId 时合成；role 变化即切换；给出 id 时用 agent 的。"""
    collected = run_fixture("basic_stream")
    chunks = [item for item in collected if item["event"] == EVENT_MESSAGE_CHUNK]

    # m1 两块同 message 同 block；synthetic=false（agent 给了 id）
    assert chunks[0]["data"]["message_id"] == "m1"
    assert chunks[1]["data"]["message_id"] == "m1"
    assert chunks[0]["data"]["block_index"] == chunks[1]["data"]["block_index"] == 0
    assert chunks[0]["data"]["synthetic_message_id"] is False

    # thought：role 变化 → 合成新消息
    assert chunks[2]["data"]["role"] == "reasoning"
    assert chunks[2]["data"]["synthetic_message_id"] is True
    assert chunks[2]["data"]["message_id"] != chunks[0]["data"]["message_id"]

    # m2：agent id 变化 → 切换；同消息内 type 变化开新块（text→image→text）
    assert chunks[3]["data"]["message_id"] == "m2"
    assert [c["data"]["block_index"] for c in chunks[3:]] == [0, 1, 2]

    # 未建模变体安静忽略：usage_update / config_option_update 不产生事件
    assert all(
        item["event"] in (EVENT_MESSAGE_CHUNK, EVENT_TOOL_CALL, "plan") for item in collected
    )


def test_empty_text_chunk_skipped() -> None:
    """空文本块整体跳过：不出事件、不切换消息、不动 block 记账。

    kimi 在正文与思考之间大量插入空串 / 单空白的 think 块（2.4.1 真机实证），
    照单全收会把一次回复切成碎片消息、展示端还会渲染空 THINKING 行。
    含换行的块（"\n\n" 段落间隔）与图片等非文本块照常放行。
    """
    turn = TurnContext(session_id="cs_1", provider="kimi")
    normalizer = Normalizer("cs_1", "kimi", "baton@test/01", "sess_x", WORKDIR)

    def chunk(text: str, kind: str = "agent_message_chunk") -> dict:
        return {"sessionUpdate": kind, "content": {"type": "text", "text": text}}

    # 首个块就是空块：不产生任何事件
    assert normalizer.handle_update(chunk(""), turn) == []
    # 正文 → 空 think → 空白 think → 正文：空块不切换消息，两段正文共用同一合成 id
    first = normalizer.handle_update(chunk("收到"), turn)
    assert len(first) == 1
    assert normalizer.handle_update(chunk("", "agent_thought_chunk"), turn) == []
    assert normalizer.handle_update(chunk("  \t", "agent_thought_chunk"), turn) == []
    second = normalizer.handle_update(chunk("，前台盯"), turn)
    assert len(second) == 1
    assert second[0].data["message_id"] == first[0].data["message_id"]
    assert second[0].data["role"] == "assistant"
    # 含换行的段落块不跳过（有意义的内容，仍归同一消息）
    para = normalizer.handle_update(chunk("\n\n"), turn)
    assert len(para) == 1
    assert para[0].data["message_id"] == first[0].data["message_id"]
    # 图片等非文本块照常放行（相邻 type 变化开新块）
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
    # 工具调用后的 switch_pending 不被空块清除：空块纯透明，工具后的正文仍开新消息
    normalizer.handle_update(
        {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Bash"}, turn
    )
    assert normalizer.handle_update(chunk("", "agent_thought_chunk"), turn) == []
    after_tool = normalizer.handle_update(chunk("工具后"), turn)
    assert after_tool[0].data["message_id"] != first[0].data["message_id"]


def test_tool_call_action_fixity() -> None:
    """action 一旦判定非 other 即固定；other 可升级一次；不降级。"""
    collected = run_fixture("tool_lifecycle")
    tools = [item for item in collected if item["event"] == EVENT_TOOL_CALL]
    t1 = [item for item in tools if item["data"]["tool_call_id"] == "t1"]
    t2 = [item for item in tools if item["data"]["tool_call_id"] == "t2"]

    # t1：Read + rawInput → read_file，targets 合并了 ACP locations 且去重
    assert t1[0]["data"]["action"] == "read_file"
    assert t1[0]["data"]["targets"] == ["/ws/src/api.py", "/abs/loc.py"]
    # 后续 update：action 不重算、状态推进、raw 累积
    assert t1[1]["data"]["action"] == "read_file"
    assert t1[1]["data"]["status"] == "in_progress"
    assert t1[2]["data"]["status"] == "completed"
    assert t1[2]["data"]["raw"] == {
        "rawInput": {"file_path": "src/api.py"},
        "rawOutput": {"lines": 3},
    }

    # t2：先空报（无 name/kind/input）→ other 兜底；update 带来全量 → 升级一次
    assert t2[0]["data"]["action"] == "other"
    assert t2[1]["data"]["action"] == "edit_file"  # sed -i 嗅探
    assert t2[1]["data"]["targets"] == ["/ws/src/b.txt"]
    # 再后续 update 不降级不重算
    assert t2[2]["data"]["action"] == "edit_file"


def test_open_tool_calls_tracking() -> None:
    """非终态 tool_call 被 open_tool_calls 收录；终态后移出。"""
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
    """ExitPlanMode 的工具帧整体不上报（Issue #237 定稿行为）。

    首帧按 title 命中后按调用 id 登记：后续不带 title 的 update 帧一并忽略，
    open_tool_calls 不收录；其他工具不受影响。
    """
    turn = TurnContext(session_id="cs_1", provider="kimi")
    normalizer = Normalizer("cs_1", "kimi", "baton@test/01", "sess_x", WORKDIR)
    collected: list = []
    # kimi 真机形态：首帧带 title、没有 rawInput
    collected += normalizer.handle_update(
        {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "ExitPlanMode"}, turn
    )
    # 后续 update 帧不带 title（补丁式合并），按已登记的 id 忽略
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
    # zcode 翻译形态（rawInput 带 plan）同样命中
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
    # 其他工具不受影响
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
    """turn 结束即切换：下一 chunk 拿到全新合成 id，绝不跨 turn 复用。"""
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
    """假补丁：只实现 resolve_tool_action，验证四层映射的第 1 层接线。"""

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
    """补丁显式映射优先于内置映射表（四层优先级第 1 层有实际调用点）。"""
    turn = TurnContext(session_id="cs_1", provider="opencode")
    normalizer = Normalizer(
        "cs_1", "opencode", "baton@test/01", "sess_x", WORKDIR, patch=_PatchWithToolMapping()
    )
    # 补丁显式给出映射：即使 ACP kind 是 read 也以补丁为准
    events = normalizer.handle_update(
        {
            "sessionUpdate": "tool_call",
            "toolCallId": "p1",
            "title": "自定义",
            "name": "CustomTool",
            "kind": "read",
        },
        turn,
    )
    assert events[0].data["action"] == "fetch"
    assert events[0].data["targets"] == ["/patched/target.py"]

    # 补丁返回 None：回落内置映射表（Read → read_file）
    events2 = normalizer.handle_update(
        {
            "sessionUpdate": "tool_call",
            "toolCallId": "p2",
            "title": "读取",
            "name": "Read",
            "kind": "read",
            "rawInput": {"file_path": "a.py"},
        },
        turn,
    )
    assert events2[0].data["action"] == "read_file"
    assert events2[0].data["targets"] == [f"{WORKDIR}/a.py"]


def test_pending_p2_updates_are_now_implemented() -> None:
    """P2 衔接：usage_update / notice 已实现映射，且不在未建模忽略清单。"""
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
    """session_info_update 已实现映射（session_title 事件），且不在未建模忽略清单。"""
    from baton.events import EVENT_SESSION_TITLE
    from baton.providers.acp.normalizer import _IGNORED_UPDATES

    assert "session_info_update" not in _IGNORED_UPDATES

    turn = TurnContext(session_id="cs_1", provider="opencode")
    normalizer = Normalizer("cs_1", "opencode", "baton@test/01", "sess_x", WORKDIR)
    # ACP 原生形态（UNSTABLE RFD）：无 source 概念，如实取 null
    events = normalizer.handle_update(
        {"sessionUpdate": "session_info_update", "title": "重构认证模块"}, turn
    )
    assert events[0].event == EVENT_SESSION_TITLE
    assert events[0].data == {"title": "重构认证模块", "source": None, "previous_title": None}
    # zcode 方言的翻译形态：titleSource / previousTitle 映射为 source / previous_title
    events = normalizer.handle_update(
        {
            "sessionUpdate": "session_info_update",
            "title": "修复登录超时",
            "titleSource": "generated",
            "previousTitle": "重构认证模块",
        },
        turn,
    )
    assert events[0].data == {
        "title": "修复登录超时",
        "source": "generated",
        "previous_title": "重构认证模块",
    }
    # 空 title 跳过（无清空语义）；同值重复推送去重
    assert (
        normalizer.handle_update({"sessionUpdate": "session_info_update", "title": ""}, turn) == []
    )
    assert (
        normalizer.handle_update(
            {
                "sessionUpdate": "session_info_update",
                "title": "修复登录超时",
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
    """kimi 的 ACP 标题推送（无 titleSource）按本地 state.json 复核后上报。

    2026-11-06 真机实证：kimi 建会话时把完整 prompt 写为 replaceable 占位
    标题并推送 session_info_update，原样上报会盖掉 server 的 50 字截断
    派生。复核规则与 providers/kimi_title.py 一致：只放行 generated /
    custom；占位与读不到 state 一律跳过，且跳过不污染同值去重。
    """
    from baton.events import EVENT_SESSION_TITLE

    monkeypatch.setenv("KIMI_CODE_HOME", str(tmp_path))
    turn = TurnContext(session_id="cs_1", provider="kimi")
    normalizer = Normalizer("cs_1", "kimi", "baton@test/01", "sess_k", WORKDIR)

    # 占位（replaceable）：跳过
    _write_kimi_state(tmp_path, "sess_k", {"title": "完整 prompt 原文", "titleKind": "replaceable"})
    assert (
        normalizer.handle_update(
            {"sessionUpdate": "session_info_update", "title": "完整 prompt 原文"}, turn
        )
        == []
    )

    # state.json 缺失：跳过
    normalizer_missing = Normalizer("cs_1", "kimi", "baton@test/01", "sess_missing", WORKDIR)
    assert (
        normalizer_missing.handle_update(
            {"sessionUpdate": "session_info_update", "title": "任意标题"}, turn
        )
        == []
    )

    # generated：上报，标题与 source 以 state.json 为准
    _write_kimi_state(
        tmp_path,
        "sess_k",
        {"title": "修复登录超时", "titleKind": "generated", "isCustomTitle": False},
    )
    events = normalizer.handle_update(
        {"sessionUpdate": "session_info_update", "title": "完整 prompt 原文"}, turn
    )
    assert events[0].event == EVENT_SESSION_TITLE
    assert events[0].data == {
        "title": "修复登录超时",
        "source": "generated",
        "previous_title": None,
    }

    # custom：isCustomTitle 标记优先于 titleKind
    _write_kimi_state(
        tmp_path,
        "sess_k",
        {"title": "我的会话", "titleKind": "generated", "isCustomTitle": True},
    )
    events = normalizer.handle_update(
        {"sessionUpdate": "session_info_update", "title": "我的会话"}, turn
    )
    assert events[0].data == {"title": "我的会话", "source": "custom", "previous_title": None}

    # 带 titleSource 的方言形态不经 state.json 复核（与 zcode 同一条路）
    events = normalizer.handle_update(
        {
            "sessionUpdate": "session_info_update",
            "title": "直接标题",
            "titleSource": "generated",
        },
        turn,
    )
    assert events[0].data == {"title": "直接标题", "source": "generated", "previous_title": None}


def test_last_usage_update_tracked_for_turn_finished() -> None:
    """last_usage_update()：记录 turn 期间最后一条 usage_update（累计取末条），无则 None。"""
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

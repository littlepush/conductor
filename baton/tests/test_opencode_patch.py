"""opencode 兼容补丁测试：实测样本比对 + 框架接线（§6 P3）。

样本来源：opencode v2.0.18 真机实测（记录见 baton/docs/providers.md）。
"""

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

# ---- 实测样本（opencode v2.0.18 原始 update 形状） ----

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
    "rawInput": {"agent": "general", "description": "总结", "prompt": "请总结 note.txt"},
}
OC_CHILD_META = {
    "opencode/child-session": {
        "id": "ses_child",
        "parentID": "ses_main",
        "depth": 1,
        "title": "总结任务",
    }
}


# ---- 补丁钩子（实测样本比对） ----


def test_bash_command_sniffing_distinguishes_sed() -> None:
    """同名 bash 工具不同参数的行为区分：sed -n → read_file，sed -i → edit_file。"""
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
    """subagent 工具 → spawn_subagent（通用映射表无此名，kind=think 会误判）。"""
    action, targets = OpenCodePatch().resolve_tool_action(
        "subagent", OC_SUBAGENT["rawInput"], "think"
    )
    assert action == "spawn_subagent"
    assert targets == []


def test_interpret_meta_child_session() -> None:
    """_meta.opencode/child-session → envelope.subagent（title 优先）。"""
    patch = OpenCodePatch()
    assert patch.interpret_meta(OC_CHILD_META) == "总结任务"
    # 主代理更新无 _meta / 无 child-session → None
    assert patch.interpret_meta({}) is None
    assert patch.interpret_meta({"other": 1}) is None


def test_child_session_of_pair() -> None:
    """child_session_of：_meta.opencode/child-session → (session id, 名称)。

    session id 是人工请求 toolCallId 前缀回退的登记键；名称口径与
    interpret_meta 一致（title 优先，id 兜底）。
    """
    patch = OpenCodePatch()
    assert patch.child_session_of(OC_CHILD_META) == ("ses_child", "总结任务")
    # 缺 title 时名称退回 id 本身
    no_title = {"opencode/child-session": {"id": "ses_child", "parentID": "ses_main"}}
    assert patch.child_session_of(no_title) == ("ses_child", "ses_child")
    # 主代理更新 / 非 child-session 形态 → None
    assert patch.child_session_of({}) is None
    assert patch.child_session_of({"other": 1}) is None
    # 只有 title 没有 id：登记键缺失，不产出半截信号
    assert patch.child_session_of({"opencode/child-session": {"title": "t"}}) is None


def test_interpret_background_flag() -> None:
    """bash rawInput.background = true → background 标注。"""
    patch = OpenCodePatch()
    assert patch.interpret_background(OC_BASH_SNIPPED, {}) is True
    assert patch.interpret_background(OC_BASH_PENDING, {}) is None


def test_rewrite_hooks_default_passthrough() -> None:
    """实测无需改写的钩子返回 None（原样保留）。"""
    patch = OpenCodePatch()
    assert patch.rewrite_initialize_result({}) is None
    assert patch.rewrite_session_update({}) is None
    assert patch.rewrite_prompt_blocks([{"type": "text", "text": "x"}]) is None


# ---- catalog compat_patch 三态 ----


def test_match_patch_modes() -> None:
    """auto 按名匹配 / none 禁用 / 指定补丁名只启用该补丁；名字不区分大小写。"""
    assert match_patch("auto", "OpenCode", "2.0.18") is not None  # 注册表中的 opencode 补丁
    assert match_patch("auto", "opencode", "2.0.18") is not None
    assert match_patch("auto", "OpenCode", "2.0.18").name == "opencode"  # type: ignore[union-attr]
    assert match_patch("none", "OpenCode", "2.0.18") is None  # 禁用回退
    assert match_patch("opencode", "OpenCode", "2.0.18") is not None
    assert match_patch("auto", "other-agent", "1.0") is None
    assert match_patch("auto", None, None) is None


# ---- 经真实补丁链路的归一化（TurnContext + Normalizer） ----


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
    """opencode 流式 rawInput：pending 帧暂判 other，命令到达后升级为精确行为。"""
    normalizer = _normalizer(OpenCodePatch())
    turn = _turn()
    first = normalizer.handle_update(OC_BASH_PENDING, turn)
    assert first[0].data["action"] == "other"  # 命令未到：不瞎猜
    second = normalizer.handle_update(OC_BASH_SNIPPED, turn)
    assert second[0].data["action"] == "read_file"  # sed -n 嗅探升级
    assert second[0].data["targets"] == [f"{WORKDIR}/a.txt"]
    assert second[0].data["background"] is True  # 后台标注（判定后固定）


def test_write_targets_refresh_after_empty_pending() -> None:
    """write：pending 帧空 rawInput → targets 随全量快照重算（action 固定不漂移）。"""
    normalizer = _normalizer(OpenCodePatch())
    turn = _turn()
    pending = dict(OC_WRITE_SNIPPED, sessionUpdate="tool_call", status="pending", rawInput={})
    first = normalizer.handle_update(pending, turn)
    assert first[0].data["action"] == "write_file"
    assert first[0].data["targets"] == []
    second = normalizer.handle_update(OC_WRITE_SNIPPED, turn)
    assert second[0].data["action"] == "write_file"  # action 固定
    assert second[0].data["targets"] == [f"{WORKDIR}/out.txt"]  # targets 刷新


def test_subagent_updates_attributed_via_patch() -> None:
    """子代理 chunk 经 _meta 翻译进 envelope.subagent；主代理事件为 None。"""
    normalizer = _normalizer(OpenCodePatch())
    turn = _turn()
    normalizer.handle_update(OC_SUBAGENT, turn)
    child = normalizer.handle_update(
        {
            "sessionUpdate": "agent_message_chunk",
            "messageId": "child_msg_2",
            "content": {"type": "text", "text": "子代理总结"},
            "_meta": OC_CHILD_META,
        },
        turn,
    )
    assert child[0].subagent == "总结任务"
    main_chunk = normalizer.handle_update(
        {
            "sessionUpdate": "agent_message_chunk",
            "messageId": "main_msg_1",
            "content": {"type": "text", "text": "主代理收尾"},
        },
        turn,
    )
    assert main_chunk[0].subagent is None


# ---- 全链路（fake_agent 冒充 opencode，走真实匹配 + 补丁） ----


def make_opencode_provider(scenario: str) -> AcpProvider:
    """agentInfo.name = opencode 的 fake agent → auto 匹配到 OpenCodePatch。"""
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
    """auto 匹配 → 补丁生效：sed 区分 / subagent 归属 / background 标注全链路可见。"""
    provider = make_opencode_provider("opencode_flow.jsonl")
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="opencode-fake")
    events: list[Any] = []
    async for event in session.prompt(turn, [{"type": "text", "text": "测试"}]):
        events.append(event)
    await session.close()

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    # 断言最终快照（最后一帧）；pending 首帧按 §2.6.1 暂判 other，随命令到达升级
    bash = [e for e in tools if e.data["tool_call_id"] == "b1"][-1]
    assert bash.data["action"] == "read_file"  # sed -n 嗅探（非 execute）
    assert bash.data["targets"] == [f"{WORKDIR}/a.txt"]
    assert bash.data["background"] is True

    subagent_call = [e for e in tools if e.data["tool_call_id"] == "s1"][-1]
    assert subagent_call.data["action"] == "spawn_subagent"

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    child = next(e for e in chunks if e.data["message_id"] == "child_msg_2")
    assert child.subagent == "总结任务"
    main_chunk = next(e for e in chunks if e.data["message_id"] == "main_msg_1")
    assert main_chunk.subagent is None

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_compat_patch_none_degrades_without_crash() -> None:
    """补丁禁用（compat_patch=none）→ 仅退化到内置映射，不崩溃。"""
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
    assert session._patch is None  # noqa: SLF001 - 断言补丁确被禁用
    turn = TurnContext(session_id="cs_1", provider="opencode-plain")
    events: list[Any] = []
    async for event in session.prompt(turn, [{"type": "text", "text": "测试"}]):
        events.append(event)
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    bash = next(e for e in tools if e.data["tool_call_id"] == "b1")
    # 退化：无补丁嗅探，sed -n 的 title 不是已知工具名 → kind execute 粗映射
    assert bash.data["action"] == "execute"
    # 子代理归属信号无人翻译 → None（不崩溃，事件照常上行）
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    child = next(e for e in chunks if e.data["message_id"] == "child_msg_2")
    assert child.subagent is None

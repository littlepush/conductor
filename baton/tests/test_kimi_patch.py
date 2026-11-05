"""kimi 兼容补丁测试：真实帧样本比对 + catalog 条目 + 全链路回放。

样本来源：kimi code CLI 2.1.1 真机复验（2026-10-20，记录见
.opencode/plans/kimi-baton-provider-plan.md §3.3 与 baton/docs/providers.md）。
"""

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

# ---- 实测样本（kimi 2.1.1 真实工具帧形态，Bash 工具） ----

KIMI_PENDING = {
    "sessionUpdate": "tool_call",
    "toolCallId": "0:tool_a1",
    "title": "Bash",
    "kind": "execute",
    "status": "pending",
    "content": [{"type": "content", "content": {"type": "text", "text": ""}}],
}
# 流式片段帧：无 rawInput，content 是入参 JSON 的全量累积快照（每帧重复）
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
# Running 帧：title 被覆盖、完整 rawInput 到达、content 仍是累积 JSON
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
# completed 帧：content（嵌套）为真实输出、rawOutput 为输出字符串
KIMI_COMPLETED = {
    "sessionUpdate": "tool_call_update",
    "toolCallId": "0:tool_a1",
    "title": "Running: sed -n '1p' f",
    "kind": "execute",
    "status": "completed",
    "content": [{"type": "content", "content": {"type": "text", "text": "hello"}}],
    "rawOutput": "hello",
}
# 非 command 工具（Read）：title 即工具名，content 同样嵌套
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


# ---- 补丁钩子（真实帧样本比对） ----


def test_fragment_frames_dropped() -> None:
    """① 累积片段帧整帧丢弃（无 rawInput 的 in_progress 嵌套文本快照）。"""
    patch = KimiPatch()
    assert patch.rewrite_session_update(KIMI_SNIPPET_1) == []
    assert patch.rewrite_session_update(KIMI_SNIPPET_2) == []
    # 带 rawInput 的帧（Running / completed）绝不丢弃
    assert patch.rewrite_session_update(KIMI_RUNNING) != []
    assert patch.rewrite_session_update(KIMI_COMPLETED) != []


def test_nested_non_text_item_not_dropped() -> None:
    """① 防回归：嵌套非文本项是未观测形态，宁可保留也不误丢。"""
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
    """② Running 帧保留，行为按命令串判断：sed -n '1p' f → read_file + targets 含 f。"""
    patch = KimiPatch()
    rewritten = patch.rewrite_session_update(KIMI_RUNNING)
    assert isinstance(rewritten, dict)  # 保留（非空列表之外的单帧改写）
    # 解嵌套只拆包装：content 仍是累积 JSON 文本（完整入参以 rawInput 为准）
    assert rewritten["content"] == [
        {"type": "text", "text": '{"command": "sed -n \'1p\' f"}'},
        {"type": "text", "text": "}"},
    ]
    action, targets = patch.resolve_tool_action(
        "Running: sed -n '1p' f", {"command": "sed -n '1p' f"}, "execute"
    )
    assert action == ACTION_READ_FILE
    assert targets == ["f"]  # 相对路径，由 normalizer 统一绝对化


def test_completed_frame_content_unnested() -> None:
    """③ completed 帧 content 解嵌套为扁平 text 内容块。"""
    patch = KimiPatch()
    rewritten = patch.rewrite_session_update(KIMI_COMPLETED)
    assert rewritten == {
        **KIMI_COMPLETED,
        "content": [{"type": "text", "text": "hello"}],
    }
    # 非嵌套形态原样保留（返回 None）
    assert (
        patch.rewrite_session_update({"sessionUpdate": "tool_call_update", "status": "completed"})
        is None
    )


def test_pending_frame_action_other() -> None:
    """④ pending 帧暂判 other 不提前锁死（kind=execute 但命令未到）。"""
    action, targets = KimiPatch().resolve_tool_action("Bash", None, "execute")
    assert action == "other"
    assert targets == []


def test_non_command_tool_falls_back_to_builtin() -> None:
    """⑤ 非 command 工具交回内置映射（返回 None）：Read → read_file。"""
    patch = KimiPatch()
    assert patch.resolve_tool_action("Read", {"file_path": "note.txt"}, "read") is None
    action, targets = builtin_resolve("Read", {"file_path": "note.txt"}, "read", WORKDIR)
    assert action == ACTION_READ_FILE
    assert targets == [f"{WORKDIR}/note.txt"]


def test_other_hooks_passthrough() -> None:
    """未实测的钩子一律返回 None（只翻译、不发明）。"""
    patch = KimiPatch()
    assert patch.rewrite_initialize_result({}) is None
    assert patch.rewrite_prompt_blocks([{"type": "text", "text": "x"}]) is None
    assert patch.interpret_meta({"anything": 1}) is None
    assert patch.interpret_background({"rawInput": {}}, {}) is None


# ---- catalog 条目与 auto 匹配 ----


def test_match_patch_auto_by_agent_name() -> None:
    """⑥ auto 按 agentInfo.name="Kimi Code CLI" 匹配（不区分大小写）。"""
    matched = match_patch("auto", "Kimi Code CLI", "2.1.1")
    assert matched is not None
    assert matched.name == "kimi"
    assert match_patch("auto", "kimi code cli", "2.1.1") is not None
    assert match_patch("auto", "opencode", "2.1.1").name == "opencode"  # type: ignore[union-attr]
    assert match_patch("auto", "other-agent", "1.0") is None
    assert match_patch("kimi", "Kimi Code CLI", "2.1.1") is not None  # 指定补丁名
    assert match_patch("none", "Kimi Code CLI", "2.1.1") is None  # 禁用回退


def test_catalog_kimi_entry() -> None:
    """kimi 条目正式收录：字段与保真度符合设计 D1。"""
    entry = CATALOG["kimi"]
    assert entry.mode == "acp"
    assert entry.command == "kimi"
    assert entry.args == ["acp"]
    assert entry.compat_patch == "auto"
    assert entry.missing == ()
    # 主通道 acp + 补充通道 kimi-fs（skills 磁盘发现，Issue #64）
    assert entry.metadata_collectors == ("acp", "kimi-fs")
    assert entry.default_mode == "yolo"
    assert entry.auth_probe == "kimi"
    assert fidelity_of(entry) == "full"


# ---- 全链路（fake_agent 冒充 kimi，走真实匹配 + 补丁） ----


def make_kimi_provider() -> AcpProvider:
    """agentInfo.name = Kimi Code CLI 的 fake agent → auto 匹配到 KimiPatch。"""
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
    """⑦ 端到端回放真实帧序列：无片段噪声、content 扁平、行为正确。"""
    provider = make_kimi_provider()
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    assert session._patch is not None  # noqa: SLF001 - 断言 auto 匹配到补丁
    assert session._patch.name == "kimi"  # noqa: SLF001
    turn = TurnContext(session_id="cs_1", provider="kimi-fake")
    events: list[Any] = []
    async for event in session.prompt(turn, [{"type": "text", "text": "测试"}]):
        events.append(event)
    await session.close()

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    bash_frames = [e for e in tools if e.data["tool_call_id"] == "0:tool_a1"]
    # 无片段噪声：只有 pending / Running / completed 三帧产生事件，片段帧整帧消失
    assert len(bash_frames) == 3
    # 任何一帧的 content 都不带嵌套包装（解嵌套后的扁平内容块）
    for frame in bash_frames:
        content = frame.data["content"]
        assert isinstance(content, list)
        for block in content:
            assert block["type"] != "content"
    # 最终快照：行为按命令串判断，content 是解嵌套后的真实输出
    final = bash_frames[-1]
    assert final.data["action"] == ACTION_READ_FILE
    assert final.data["targets"] == [f"{WORKDIR}/f"]
    assert final.data["content"] == [{"type": "text", "text": "hello"}]

    # 非 command 工具走内置映射：Read → read_file，content 扁平
    read_final = [e for e in tools if e.data["tool_call_id"] == "0:tool_r1"][-1]
    assert read_final.data["action"] == ACTION_READ_FILE
    assert read_final.data["content"] == [{"type": "text", "text": "note body"}]

    # 正常收尾
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any(e.data.get("content") == {"type": "text", "text": "完成"} for e in chunks)

"""归一化核心：sessionUpdate → 统一事件。

职责（设计文档 §2.6 / §2.7）：
- messageId 合成：agent 不给时，同 turn 内同 (role, subagent) 连续 chunk 共用一个
  合成 ID；role 变化、subagent 变化、新 tool_call_id 首次出现、turn 结束即切换；
  合成 ID 绝不跨产生者复用；合成时 synthetic_message_id = true。
- block_index 编号：同一 message_id 内从 0 起，相邻 chunk 的 content.type 相同 →
  同块追加，type 变化 → 开新块。
- 空文本块（空串 / 仅空格与制表符、无换行）整体跳过：不出事件、不切换消息、
  不动 block 记账（kimi 在正文与思考之间大量插入这类空 think 块，照单全收
  会把一次回复切成碎片消息）；图片等非文本块与含换行的段落块照常放行。
- tool_call 补丁式字段合并：update 只带变化字段，按 tool_call_id 记忆合并后再
  上报完整快照；action / targets / background 一旦判定为非 other 即固定，仅
  other 状态可在带来新的完整输入时升级一次，绝不降级。
- ExitPlanMode 的工具帧整体不上报（Issue #237 定稿行为）：计划审批的调用
  被 --decline-mode-switch 自动拒绝后永远不会再有终态帧，上报出去就是一行
  永远 pending 的调用；按调用 id 登记，首帧命中后该 id 的所有帧一并忽略
  （update 帧可能不带 title，逐帧按 title 匹配会漏）。
- 工具行为归一化：action / targets 经 toolmap 解析；targets 与 ACP locations
  合并去重。
- 未建模的 ACP 变体（config_option_update、compaction_*、
  available_commands_update、current_mode_update）永久安静忽略：不报错、不产生
  事件，保证对规范演进前向兼容。
- session_info_update 映射为 session_title 事件（ACP 规范的 UNSTABLE RFD，
  zcode 方言的 session.titleUpdated 也翻译成同一 update 形态走到这里；
  kimi 的推送先按本地 state.json 复核，只放行 generated / custom）。
- usage_update / notice 映射为 usage / notice 事件（§2.6 P2，已落地）。

原则：只翻译、不发明；_meta 里的私有信号（subagent 等）只经兼容补丁翻译（P3 落地）。
"""

from __future__ import annotations

import itertools
import logging
from typing import TYPE_CHECKING

from baton.events import (
    ACTION_OTHER,
    EVENT_MESSAGE_CHUNK,
    EVENT_NOTICE,
    EVENT_PLAN,
    EVENT_SESSION_TITLE,
    EVENT_TOOL_CALL,
    EVENT_USAGE,
    TOOL_STATUS_CANCELLED,
    TOOL_STATUS_COMPLETED,
    TOOL_STATUS_FAILED,
    BatonEvent,
    make_event,
)
from baton.providers.acp.patches import AgentCompatibilityPatch
from baton.providers.acp.toolmap import clean_targets, to_absolute
from baton.providers.acp.toolmap import resolve as resolve_tool_action
from baton.providers.human_request import MODE_SWITCH_TOOL_NAME

if TYPE_CHECKING:
    from baton.providers.base import TurnContext

logger = logging.getLogger("baton.normalizer")

# ACP chunk 变体 → 统一 role（设计文档 §2.7 保证 2）
_CHUNK_ROLES: dict[str, str] = {
    "user_message_chunk": "user",
    "agent_message_chunk": "assistant",
    "agent_thought_chunk": "reasoning",
}

# tool_call 的终态（进入终态后 open_tool_calls 不再收录）
_TOOL_TERMINAL_STATUS = {
    TOOL_STATUS_COMPLETED,
    TOOL_STATUS_FAILED,
    TOOL_STATUS_CANCELLED,
}

# 未建模变体：永久安静忽略（§2.6——不报错、不产生事件，保证对规范演进前向兼容）
_IGNORED_UPDATES = frozenset(
    {
        "available_commands_update",
        "current_mode_update",
        "config_option_update",
        "compaction_update",
        "compaction_summary_chunk",
    }
)


class Normalizer:
    """一个 provider 会话内的归一化状态机（跨 turn 保持 message 切换语义）。"""

    def __init__(
        self,
        ctx_session_id: str,
        provider: str,
        baton_instance: str,
        agent_session_id: str | None,
        workdir: str,
        patch: AgentCompatibilityPatch | None = None,
    ) -> None:
        self._ctx_session_id = ctx_session_id
        self._provider = provider
        self._baton_instance = baton_instance
        self._agent_session_id = agent_session_id
        self._patch = patch
        self._workdir = workdir

        # 当前消息状态：None = 尚无消息；switch 被触发后置 None
        self._current_message_id: str | None = None
        self._current_synthetic = False
        self._current_role: str | None = None
        self._current_subagent: str | None = None
        self._last_block_type: str | None = None
        self._block_index = 0
        self._switch_pending = False

        # tool_call 记忆：id → 上报快照（含 action 固定 / background 标注）
        self._tools: dict[str, dict] = {}
        # 已抑制的 tool_call id（ExitPlanMode，Issue #237）：首帧命中后登记，
        # 该 id 的后续帧（含不带 title 的 update 帧）一并忽略
        self._suppressed_tools: set[str] = set()
        self._message_seq = itertools.count(1)
        # turn 期间最后一条 usage_update 的原始值（turn_finished.usage 的
        # used / size / cost 来源；usage_update 本身是累计值，取最后一条即汇总）
        self._last_usage_update: dict | None = None
        # 最近一次上报的 (title, source)：同值重复推送去重
        self._last_title: tuple[str, str | None] | None = None

    # ---- 入口 ----

    def handle_update(self, update: dict, turn: TurnContext) -> list[BatonEvent]:
        """把一条 session/update 归一化为 0..n 个事件。"""
        kind = update.get("sessionUpdate")
        if kind in _IGNORED_UPDATES:
            return []
        if kind in _CHUNK_ROLES:
            return self._handle_chunk(kind, update, turn)
        if kind == "tool_call":
            return self._handle_tool_call(update, turn)
        if kind == "tool_call_update":
            return self._handle_tool_call(update, turn)
        if kind == "plan":
            return [self._handle_plan(update, turn)]
        if kind == "usage_update":
            return [self._handle_usage(update, turn)]
        if kind == "notice":
            return [self._handle_notice(update, turn)]
        if kind == "session_info_update":
            return self._handle_session_info(update, turn)
        # 未知变体：与未建模清单同等对待，安静忽略（前向兼容）
        return []

    # ---- 消息 chunk ----

    def synthetic_user_chunk(self, text: str, turn: TurnContext) -> list[BatonEvent]:
        """合成一条 role=user 的消息 chunk（自由文本应答的接续原文，§7.1.7）。

        走 _handle_chunk 的同一条通道：消息切换判定、合成 messageId、
        block_index 记账全部复用。与 agent 主动发的 user_message_chunk（个别
        agent 的 prompt 回显）的唯一区别是携带可选键 human_input=true——
        server 据此把它标为 origin=human（人的字），回显维持 origin=agent
        被消费方抑制（api.md 的 origin 区分契约）。
        """
        update = {
            "sessionUpdate": "user_message_chunk",
            "content": {"type": "text", "text": text},
            "human_input": True,
        }
        return self._handle_chunk("user_message_chunk", update, turn)

    def _handle_chunk(self, kind: str, update: dict, turn: TurnContext) -> list[BatonEvent]:
        role = _CHUNK_ROLES[kind]
        subagent = self._subagent_of(update)
        agent_message_id = update.get("messageId")
        content = update.get("content")

        # 空文本块整体跳过（kimi 2.4.1 实测：它在正文与思考之间大量插入空串 /
        # 单空白的 think 块，且 patch 层不过滤）。跳过 = 不出事件、不切换消息、
        # 不动 block 记账：否则一次普通回复会被切成一堆碎片消息，展示端还要
        # 为空的 reasoning 聚合渲染没有内容的 THINKING 行。只跳过文本块——
        # 图片等非文本块照常放行（消息内容聚合需要它们）；含换行的块
        # （"\n\n" 段落间隔）是有意义的内容，不跳过。
        if (
            isinstance(content, dict)
            and content.get("type") == "text"
            and isinstance(content.get("text"), str)
            and content["text"].strip(" \t") == ""
        ):
            return []

        # 切换判定：role / subagent 变化、agent 给了新 messageId、工具首次出现
        switch = (
            self._switch_pending
            or self._current_role != role
            or self._current_subagent != subagent
            or (isinstance(agent_message_id, str) and agent_message_id != self._current_message_id)
        )
        if switch or self._current_message_id is None:
            if isinstance(agent_message_id, str):
                message_id = agent_message_id
                synthetic = False
            else:
                message_id = self._synthetic_message_id()
                synthetic = True
            self._current_message_id = message_id
            self._current_synthetic = synthetic
            self._current_role = role
            self._current_subagent = subagent
            self._last_block_type = None
            self._block_index = 0
        else:
            message_id = self._current_message_id
            synthetic = self._current_synthetic

        # block_index：相邻同 type 同块，type 变化开新块
        block_type = content.get("type") if isinstance(content, dict) else None
        if self._last_block_type is None or block_type != self._last_block_type:
            if self._last_block_type is not None:
                self._block_index += 1
            self._last_block_type = block_type
        self._switch_pending = False

        data = {
            "message_id": message_id,
            "role": role,
            "block_index": self._block_index,
            "content": content,  # MCP ContentBlock 原样透传（§2.7 保证 3）
            "synthetic_message_id": synthetic,
        }
        if update.get("human_input"):
            # §7.1.7 接续原文的标记：server 据此标 origin=human（仅 baton 合成）
            data["human_input"] = True
        return [
            make_event(
                EVENT_MESSAGE_CHUNK,
                data,
                ctx_session_id=turn.session_id,
                provider=self._provider,
                baton_instance=self._baton_instance,
                agent_session_id=self._agent_session_id,
                subagent=subagent,
            )
        ]

    # ---- tool_call ----

    def _handle_tool_call(self, update: dict, turn: TurnContext) -> list[BatonEvent]:
        tool_call_id = update.get("toolCallId")
        if not isinstance(tool_call_id, str) or not tool_call_id:
            # 缺 id 无法归并，丢弃（P5 遗留项补上：排障记录进日志）
            logger.warning(
                "the tool_call has no toolCallId; dropping the frame: title=%s", update.get("title")
            )
            return []
        # ExitPlanMode 的工具帧整体不上报（Issue #237 定稿行为，与
        # --decline-mode-switch 开关无关）：审批被自动拒绝后该调用永远不会再
        # 有终态帧，报出去就是一行永远 pending 的调用。update 帧可能不带
        # title（补丁式合并，title 记在首帧），所以按调用 id 登记。
        if tool_call_id in self._suppressed_tools or MODE_SWITCH_TOOL_NAME in (
            update.get("title"),
            update.get("name"),
        ):
            self._suppressed_tools.add(tool_call_id)
            return []
        memory = self._tools.get(tool_call_id)

        if memory is None:
            memory = {
                "tool_call_id": tool_call_id,
                "title": None,
                "name": None,
                "kind": None,
                "status": "pending",
                "content": None,
                "locations": None,
                "raw_input": None,
                "raw_output": None,
                "action": None,
                "targets": [],
                "background": None,
            }
            self._tools[tool_call_id] = memory

        # 补丁式字段合并：update 只带变化字段
        if update.get("title") is not None:
            memory["title"] = update["title"]
        if update.get("name") is not None:
            memory["name"] = update["name"]
        if update.get("kind") is not None:
            memory["kind"] = update["kind"]
        if update.get("status") is not None:
            memory["status"] = update["status"]
        if update.get("content") is not None:
            memory["content"] = update["content"]
        if update.get("locations") is not None:
            memory["locations"] = update["locations"]
        if update.get("rawInput") is not None:
            memory["raw_input"] = update["rawInput"]
        if update.get("rawOutput") is not None:
            memory["raw_output"] = update["rawOutput"]

        workdir = self._workdir
        is_first_seen = memory["action"] is None
        # action / targets 生命周期（§2.6.1 + 实测细化：部分 agent 先发 pending 空报、
        # 后续 update 才带全量 rawInput 快照，如 opencode）：
        # - 重算时机：首次出现，或本帧带来新的输入（rawInput / name）；
        # - action：非 other 即固定（防止同一 tool_call 漂移）；other 可升级，绝不降级；
        # - targets：随新的完整 rawInput 快照重算，绝不回退（新列表为空则保留旧值）。
        has_new_input = update.get("rawInput") is not None or update.get("name") is not None
        if is_first_seen or has_new_input:
            tool_name = memory["name"] or memory["title"]
            resolved = None
            if self._patch is not None:
                # 第 1 层：provider 补丁显式映射（最准，优先于内置映射表）
                resolved = self._patch.resolve_tool_action(
                    tool_name, memory["raw_input"], memory["kind"]
                )
            if resolved is None:
                # 第 2～4 层：内置通用映射表 → ACP kind 粗映射 → other 兜底
                resolved = resolve_tool_action(
                    tool_name, memory["raw_input"], memory["kind"], workdir
                )
            new_action, new_targets = resolved
            if (
                memory["action"] is None
                or memory["action"] == ACTION_OTHER
                or new_action == memory["action"]
            ):
                memory["action"] = new_action
            # 补丁返回的 targets 可能是相对路径，统一按 workdir 绝对化（§2.6.1）
            new_targets_abs = [to_absolute(t, workdir) for t in new_targets]
            if new_targets_abs:
                memory["targets"] = new_targets_abs

        # targets 与 ACP locations 合并去重（spec 要求绝对路径；
        # 违约的相对路径按 workdir 归一，展示端自行相对化）
        location_paths = [
            to_absolute(loc["path"], workdir)
            for loc in (memory["locations"] or [])
            if isinstance(loc, dict) and isinstance(loc.get("path"), str)
        ]
        merged_targets: list[str] = []
        for path in [*memory["targets"], *location_paths]:
            if path not in merged_targets:
                merged_targets.append(path)
        # 过滤目录与工作目录本身（shell 工具常把当前目录报成 location，不是文件）
        merged_targets = clean_targets(merged_targets, workdir)

        # 兼容补丁翻译私有信号（subagent / background），P1 无补丁时恒为 None
        subagent = self._subagent_of(update)
        if self._patch is not None:
            background = self._patch.interpret_background(update, memory)
            if background is not None and memory["background"] is None:
                memory["background"] = background  # 判定后固定

        data = {
            "tool_call_id": tool_call_id,
            "title": memory["title"],
            "name": memory["name"],
            "kind": memory["kind"],
            "action": memory["action"] or ACTION_OTHER,
            "targets": merged_targets,
            "status": memory["status"],
            "background": memory["background"],
            "content": memory["content"],
            "locations": memory["locations"],
            "raw": {"rawInput": memory["raw_input"], "rawOutput": memory["raw_output"]},
        }
        # 背景任务的输出以长生命周期 tool_call 的增量 content 到达（决策 21），
        # P1 阶段 background 只在补丁判定时标注，判定不了就不标（不影响正确性）。

        # 新 tool_call_id 首次出现 → 下一条 chunk 切换消息
        if is_first_seen:
            self._switch_pending = True

        return [
            make_event(
                EVENT_TOOL_CALL,
                data,
                ctx_session_id=turn.session_id,
                provider=self._provider,
                baton_instance=self._baton_instance,
                agent_session_id=self._agent_session_id,
                subagent=subagent,
            )
        ]

    # ---- plan ----

    def _handle_plan(self, update: dict, turn: TurnContext) -> BatonEvent:
        entries = update.get("entries")
        if not isinstance(entries, list):
            entries = []
        return make_event(
            EVENT_PLAN,
            {"entries": entries},
            ctx_session_id=turn.session_id,
            provider=self._provider,
            baton_instance=self._baton_instance,
            agent_session_id=self._agent_session_id,
        )

    # ---- usage / notice（P2 落地，§2.6） ----

    def _handle_usage(self, update: dict, turn: TurnContext) -> BatonEvent:
        """usage_update → usage：used / size / cost{amount,currency}。

        顺手记下原始值，供 turn_finished.usage 汇总（取最后一条，§5.2）。
        """
        self._last_usage_update = {
            "used": update.get("used"),
            "size": update.get("size"),
            "cost": update.get("cost"),
        }
        return make_event(
            EVENT_USAGE,
            dict(self._last_usage_update),
            ctx_session_id=turn.session_id,
            provider=self._provider,
            baton_instance=self._baton_instance,
            agent_session_id=self._agent_session_id,
        )

    def _handle_notice(self, update: dict, turn: TurnContext) -> BatonEvent:
        """notice → notice：severity / title / description（需客户端声明 notices 能力）。"""
        return make_event(
            EVENT_NOTICE,
            {
                "severity": update.get("severity"),
                "title": update.get("title"),
                "description": update.get("description"),
            },
            ctx_session_id=turn.session_id,
            provider=self._provider,
            baton_instance=self._baton_instance,
            agent_session_id=self._agent_session_id,
        )

    # ---- 会话标题 ----

    def _handle_session_info(self, update: dict, turn: TurnContext) -> list[BatonEvent]:
        """session_info_update → session_title：title / source / previous_title。

        两条来源共用此 handler：ACP 规范的 session_info_update（UNSTABLE RFD，
        无 source 概念，如实取 null）与 zcode 方言 session.titleUpdated 的翻译
        （带 titleSource / previousTitle）。空 title 跳过（无清空语义）；
        同值重复推送去重，防重放噪音。

        kimi 的 ACP 推送不带 titleKind，需按 state.json 复核（2026-11-06 真机
        实证：建会话时 kimi 把完整 prompt 写为 replaceable 占位标题并推送，
        原样上报会盖掉 server 的 50 字截断派生）：baton 持有会话期间标题
        只可能是占位（无头模式没有标题生成触发点、会话锁独占使别的 kimi
        实例改不了标题），经 providers/kimi_title.py 复核为 generated /
        custom 才上报，其余跳过——与 resume 读回通道同一口径。
        """
        title = update.get("title")
        if not isinstance(title, str) or not title:
            return []
        source = update.get("titleSource")
        source = source if isinstance(source, str) and source else None
        previous = update.get("previousTitle")
        previous = previous if isinstance(previous, str) else None
        if self._provider == "kimi" and source is None:
            from baton.providers.kimi_title import read_initial_title

            verified = read_initial_title(self._agent_session_id or "")
            if verified is None:
                return []
            title = verified["title"]
            source = verified["source"]
            previous = None
        if self._last_title == (title, source):
            return []
        self._last_title = (title, source)
        return [
            make_event(
                EVENT_SESSION_TITLE,
                {"title": title, "source": source, "previous_title": previous},
                ctx_session_id=turn.session_id,
                provider=self._provider,
                baton_instance=self._baton_instance,
                agent_session_id=self._agent_session_id,
            )
        ]

    # ---- 对外辅助 ----

    def last_usage_update(self) -> dict | None:
        """turn 期间最后一条 usage_update 的原始值（无则 None）。

        turn_finished.usage 的 used / size / cost 取这里：usage_update 本身是
        会话累计值，最后一条就是本 turn 结束时的汇总。
        """
        return self._last_usage_update

    def open_tool_calls(self) -> list[str]:
        """turn 结束时仍处非终态的 tool_call id 列表（§2.6.2：不虚构终态）。"""
        return [
            tool_call_id
            for tool_call_id, memory in self._tools.items()
            if memory["status"] not in _TOOL_TERMINAL_STATUS
        ]

    def end_turn(self) -> None:
        """turn 结束：切换当前消息（下一 chunk 开新消息，绝不跨 turn 复用合成 ID）。"""
        self._switch_pending = True

    # ---- 内部 ----

    def _synthetic_message_id(self) -> str:
        """合成 messageId：baton 前缀 + 自增序号，绝不跨产生者复用。"""
        return f"baton_{next(self._message_seq):06d}"

    def _subagent_of(self, update: dict) -> str | None:
        """subagent 只经兼容补丁翻译私有信号得出（P3 落地）；缺省 None = 主 agent。"""
        meta = update.get("_meta")
        if self._patch is not None and isinstance(meta, dict):
            return self._patch.interpret_meta(meta)
        return None

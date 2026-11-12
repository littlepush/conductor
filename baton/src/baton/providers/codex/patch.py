"""codex 归一化补丁：把事件翻译层归并的子代理私有信号翻译成通用形态。

与 zcode 同款结构（providers/zcode/patch.py）：codex 不走 ACP，但事件翻译层
复用 acp/normalizer 归一化，私有信号的翻译也复用补丁协议——normalizer 只认
「_meta + 补丁」这一条通道，codex 的子代理归属照这条路走，normalizer 零改动。

信号来源（协议 schema 核实，codex-cli 0.167.0-alpha.4.1）：item 类型
subAgentActivity / collabAgentToolCall 自带子代理描述与标识字段；事件翻译层
在翻译这两类 item 时把标签归并进 update 的 _meta["codex/child-agent"]，本补丁
只负责读出标签。登记表在翻译层（每个 turn 重建），补丁自身无状态。

子代理文本流是否随 item 到达、标签字段的真实形态属待补验项（providers.md
codex 章节「已知边界」）：标签取不到时翻译层不挂 _meta，事件如实按主 agent
上报，不做假归属。
"""

from __future__ import annotations

from baton.providers.acp.patches import AgentMatcher

CODEX_CHILD_AGENT_META = "codex/child-agent"


class CodexPatch:
    """codex 事件翻译的 _meta 信号翻译（无状态，随会话直接构造）。

    与 ACP 补丁（opencode / kimi）不同，codex 不经 match_patch 按名匹配——
    会话层构造 Normalizer 时直接传入本实例；applies_to 仅为满足补丁协议。
    """

    name = "codex"
    applies_to = AgentMatcher(agent_name="codex")

    def rewrite_initialize_result(self, raw: dict) -> dict | None:
        """codex 的 initialize 应答按原文保留（版本从 userAgent 由会话层提取）。"""
        return None

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        """事件翻译层已产出 ACP 形态 update，无需改写。"""
        return None

    def rewrite_prompt_blocks(self, blocks: list[dict]) -> list[dict] | None:
        """codex 的 prompt 块直达（text 块），无需改写。"""
        return None

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        """工具行为走内置通用映射表（翻译层给的 title / rawInput 已对齐惯例）。"""
        return None

    def interpret_meta(self, meta: dict) -> str | None:
        """codex/child-agent → 子代理标签（翻译层归并好的 label）。"""
        child = meta.get(CODEX_CHILD_AGENT_META)
        if isinstance(child, dict):
            label = child.get("label")
            if isinstance(label, str) and label:
                return label
        return None

    def child_session_of(self, meta: dict) -> tuple[str, str] | None:
        """codex 的人工请求不携带该形态（提问按 itemId 去重），返回 None。"""
        return None

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """codex 的后台信号无既有标注通道，交回退层。"""
        return None

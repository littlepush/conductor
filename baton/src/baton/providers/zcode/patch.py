"""zcode 归一化补丁：把 zcode 事件流里的子代理私有信号翻译成通用形态。

zcode 不走 ACP（catalog 标注「无 ACP 支持，mode=zcode 走私有 app-server」），
但事件翻译层复用 acp/normalizer 归一化，私有信号的翻译也复用补丁协议
（AgentCompatibilityPatch）——normalizer 只认「_meta + 补丁」这一条通道，
zcode 的子代理归属照这条路走，normalizer 零改动。

信号来源（zcode.cjs 实测，2026-11-05）：
- 子代理的每次工具调用都被后端转发到父会话事件流（mirrorSubagentToolEvent），
  tool.updated 载荷自带 source="subagent"、agentId、agentType、childSessionId、
  childToolCallId、parentToolCallId、description；
- 子代理生命周期（spawned / stopped）映射成通用的 session.updated 类型
  （事件类型映射表没有专属 case），载荷带 agentId + childSessionId +
  description + status。

事件翻译层（events.ZcodeEventTranslator）在翻译时把上述信号归并进 update 的
_meta["zcode/child-agent"]，本补丁只负责读出标签——登记表在翻译层（每个 turn
重建，子代理的派生与工具调用都发生在同一 turn 内），补丁自身无状态。
"""

from __future__ import annotations

from baton.providers.acp.patches import AgentMatcher

ZCODE_CHILD_AGENT_META = "zcode/child-agent"


class ZcodePatch:
    """zcode 事件翻译的 _meta 信号翻译（无状态，随会话直接构造）。

    与 ACP 补丁（opencode / kimi）不同，zcode 不经 match_patch 按名匹配——
    会话层构造 Normalizer 时直接传入本实例；applies_to 仅为满足补丁协议。
    """

    name = "zcode"
    applies_to = AgentMatcher(agent_name="zcode")

    def rewrite_initialize_result(self, raw: dict) -> dict | None:
        """zcode 无 initialize 改写（不经 ACP 握手）。"""
        return None

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        """事件翻译层已产出 ACP 形态 update，无需改写。"""
        return None

    def rewrite_prompt_blocks(self, blocks: list[dict]) -> list[dict] | None:
        """zcode 的 prompt 块直达（text 块），无需改写。"""
        return None

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        """工具行为走内置通用映射表（agent / task 已映射 spawn_subagent）。"""
        return None

    def interpret_meta(self, meta: dict) -> str | None:
        """zcode/child-agent → 子代理标签（翻译层归并好的 label）。"""
        child = meta.get(ZCODE_CHILD_AGENT_META)
        if isinstance(child, dict):
            label = child.get("label")
            if isinstance(label, str) and label:
                return label
        return None

    def child_session_of(self, meta: dict) -> tuple[str, str] | None:
        """zcode 的人工请求不携带该形态（提问无子代理信号），返回 None。"""
        return None

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """后台标注由翻译层按 run_in_background 入参判定（background 跟踪器）。"""
        return None

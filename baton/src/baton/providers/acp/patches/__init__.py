"""各 agent 的兼容补丁（compat patches）。

每个补丁针对一个 agent 的 ACP 实现差异做输入输出改写（设计文档 §3.2）：
- 按 agentInfo.name（+版本范围）匹配；
- 只翻译、不发明——不凭空构造 agent 没说过的内容；翻译不了的进 raw 保底。

P1 阶段只立协议框架与注册表，首个补丁 opencode 在 P3 落地
（catalog 条目 compat_patch = "auto" 时按 agentInfo 匹配，匹配不到 = 无补丁）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class AgentMatcher:
    """按 agentInfo 匹配补丁：name 精确匹配，版本范围可空。"""

    agent_name: str
    min_version: str | None = None
    max_version: str | None = None


class AgentCompatibilityPatch(Protocol):
    """补丁协议：只声明 P1 用到的最小面，P3 按设计文档 §3.2 扩全。"""

    applies_to: AgentMatcher

    def interpret_meta(self, meta: dict) -> str | None:
        """把私有 _meta 里的 subagent 标识翻译出来；翻译不了返回 None。"""
        ...

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """判定该 tool_call 是否为后台执行（决策 21）；判定不了返回 None。"""
        ...

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        """改写 agent 的 session/update 原文；None = 原样保留。"""
        ...

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        """工具行为归一化的最优先映射层；None = 走内置通用映射表。"""
        ...


# 补丁注册表：P3 落地 opencode 补丁后在此登记
PATCHES: tuple[type, ...] = ()


def match_patch(
    agent_name: str | None, agent_version: str | None
) -> AgentCompatibilityPatch | None:
    """按 agentInfo 匹配兼容补丁；匹配不到返回 None（等价 compat_patch = none）。"""
    if not agent_name:
        return None
    for patch_cls in PATCHES:
        patch = patch_cls()
        if patch.applies_to.agent_name != agent_name:
            continue
        if not _version_in_range(agent_version, patch.applies_to):
            continue
        return patch  # type: ignore[return-value]
    return None


def _version_in_range(version: str | None, matcher: AgentMatcher) -> bool:
    """P1 简化实现：未声明版本范围即全匹配；范围比较随首个补丁一起在 P3 精化。"""
    if matcher.min_version is None and matcher.max_version is None:
        return True
    return version is not None

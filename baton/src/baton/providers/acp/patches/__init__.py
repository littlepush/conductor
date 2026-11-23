"""各 agent 的兼容补丁（compat patches，设计文档 §3.2）。

每个补丁针对一个 agent 的 ACP 实现差异做输入输出改写：
- 按 agentInfo.name（不区分大小写）+ 版本范围匹配；
- catalog 条目的 compat_patch 三态：auto（按 agentInfo 自动匹配）/
  补丁名（只启用指定补丁）/ none（禁用全部补丁，仅走内置通用映射）；
- 原则：只翻译、不发明——不凭空构造 agent 没说过的内容；翻译不了的进 raw 保底。

钩子清单（与设计 §3.2 一致，返回 None 一律表示「原样保留 / 交回退层」）：
- rewrite_initialize_result：改写 initialize 应答原文（能力勘误等）；
- rewrite_session_update：改写 agent 的 session/update 原文；
- rewrite_prompt_blocks：改写下行的 prompt 块列表；
- resolve_tool_action：工具行为归一化的最优先映射层（四层优先级第 1 层）；
- interpret_meta：私有 _meta → envelope.subagent（决策 17）；
- child_session_of：私有 _meta → (子代理 session id, 名称)；会话层用它登记
  「子代理 session id → 名称」，给人工请求按 toolCallId 前缀回退归属用
  （opencode 实测：elicitation/create 不带 _meta，只带子代理 session 前缀的
  toolCallId，登记表是唯一的对得上号的来源）；
- interpret_background：私有后台信号 → background 标注（决策 21）。

补丁在 PATCHES 注册表登记后即可被 auto 模式发现。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class AgentMatcher:
    """按 agentInfo 匹配补丁：name 不区分大小写，版本范围可空。"""

    agent_name: str
    min_version: str | None = None
    max_version: str | None = None


class AgentCompatibilityPatch(Protocol):
    """补丁协议（§3.2）。"""

    name: str
    applies_to: AgentMatcher

    def rewrite_initialize_result(self, raw: dict) -> dict | None:
        """改写 initialize 应答原文（能力勘误等）；None = 原样保留。"""
        ...

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        """改写 agent 的 session/update 原文；None = 原样保留。"""
        ...

    def rewrite_prompt_blocks(self, blocks: list[dict]) -> list[dict] | None:
        """改写下行的 prompt 块列表；None = 原样保留。"""
        ...

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        """工具行为归一化的最优先映射层（targets 可为相对路径，
        由 normalizer 统一绝对化）；None = 走内置通用映射表。"""
        ...

    def interpret_meta(self, meta: dict) -> str | None:
        """把私有 _meta 里的 subagent 标识翻译出来；翻译不了返回 None。"""
        ...

    def child_session_of(self, meta: dict) -> tuple[str, str] | None:
        """把私有 _meta 里的子代理 session 信号翻译成 (session id, 名称)。

        会话层据此维护「子代理 session id → 名称」登记表，供人工请求在
        载荷缺 _meta 时按 toolCallId 前缀回退归属。翻译不了返回 None。
        """
        ...

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """判定该 tool_call 是否为后台执行（决策 21）；判定不了返回 None。"""
        ...


# 补丁注册表：新补丁在此登记后即可被 compat_patch=auto 发现
from baton.providers.acp.patches.kimi import KimiPatch  # noqa: E402
from baton.providers.acp.patches.opencode import OpenCodePatch  # noqa: E402
from baton.providers.acp.patches.traex import TraexPatch  # noqa: E402

PATCHES: tuple[type, ...] = (OpenCodePatch, KimiPatch, TraexPatch)


def match_patch(
    compat_patch: str,
    agent_name: str | None,
    agent_version: str | None,
) -> AgentCompatibilityPatch | None:
    """按 catalog 的 compat_patch 三态匹配补丁。

    - none：禁用全部补丁（回退到内置通用映射，仅退化不崩溃）；
    - auto：按 applies_to 匹配注册表；
    - 补丁名：只启用该名字的补丁。
    """
    if compat_patch == "none" or not agent_name:
        return None
    lowered = agent_name.lower()
    for patch_cls in PATCHES:
        if compat_patch != "auto" and getattr(patch_cls, "name", "") != compat_patch:
            continue
        patch = patch_cls()
        matcher = patch.applies_to
        if matcher.agent_name.lower() != lowered:
            continue
        if not _version_in_range(agent_version, matcher):
            continue
        return patch  # type: ignore[return-value]
    return None


def _version_in_range(version: str | None, matcher: AgentMatcher) -> bool:
    """简化实现：未声明版本范围即全匹配；范围比较随补丁需要再精化。"""
    if matcher.min_version is None and matcher.max_version is None:
        return True
    return version is not None

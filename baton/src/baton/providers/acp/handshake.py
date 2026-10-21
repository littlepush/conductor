"""ACP 握手：initialize / 能力探测 / 补丁匹配 / 恢复策略选择。

initialize 应答里的 agentCapabilities 决定：
- 用哪个兼容补丁（按 agentInfo 匹配）；
- binding 命中时 resume / load 怎么选（设计文档 §2.3）：
  1. 支持 session/resume（sessionCapabilities.resume）→ resume（不 replay，首选）；
  2. 仅支持 loadSession → load，replay 流就地吞掉不重报；
  3. 都不支持 → 退化 new（新会话 id 将覆盖旧 binding）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from baton import __version__
from baton.providers.acp.patches import AgentCompatibilityPatch, match_patch
from baton.providers.acp.rpc import RpcConnection
from baton.providers.base import Binding, ResumeKind

BATON_CLIENT_NAME = "baton"


@dataclass
class AgentInfo:
    """initialize 应答的提炼结果（能力探测）。"""

    protocol_version: int
    agent_name: str | None = None
    agent_version: str | None = None
    load_session: bool = False
    can_resume: bool = False
    prompt_capabilities: list[str] = field(default_factory=list)

    def capability_summary(self) -> str:
        """probe / session_started 用的人类可读能力摘要。"""
        caps: list[str] = []
        if self.can_resume:
            caps.append("resume")
        if self.load_session:
            caps.append("loadSession")
        caps.extend(self.prompt_capabilities)
        return ", ".join(caps)


def build_client_capabilities() -> dict:
    """baton 的客户端能力。

    fs 读写与 terminal 不声明 → agent 不会发起对应反向调用；
    notices 声明（§2.6 前提）：允许 agent 发送 notice 更新（normalizer 已实现映射）；
    elicitation 声明：支持表单形态的提问（协议文档 §7.1.1）——agent 只有看到
    客户端声明了 elicitation.form 才会把提问发出来（opencode 从 v2.0.22 起；
    实测：opencode v2.0.18 – v2.0.21 即使声明了也不发提问请求）。

    形态按 ACP 规范：elicitation 是对象，某个模式由对应的**非 null** 子对象声明
    ——form 非 null 即表示支持表单模式（form 内部可以为空）；"elicitation": {}
    不支持任何模式，规范明确说不把 {} 当成支持 form。
    """
    return {
        "fs": {"readTextFile": False, "writeTextFile": False},
        "terminal": False,
        "session": {"notices": {}},
        "elicitation": {"form": {}},
    }


async def initialize(rpc: RpcConnection) -> AgentInfo:
    """发送 initialize 并提炼能力（便捷组合，供简单调用方使用）。"""
    return extract_agent_info(await request_initialize(rpc))


async def request_initialize(rpc: RpcConnection) -> dict:
    """发送 initialize，返回原始应答（供补丁 rewrite 钩子加工）。"""
    return await rpc.request(
        "initialize",
        {
            "protocolVersion": 1,
            "clientCapabilities": build_client_capabilities(),
            "clientInfo": {"name": BATON_CLIENT_NAME, "version": __version__},
        },
    )


def extract_agent_info(raw: dict) -> AgentInfo:
    """从 initialize 应答原文提炼能力。"""
    caps = raw.get("agentCapabilities") or {}
    session_caps = caps.get("sessionCapabilities") or {}
    prompt_caps = caps.get("promptCapabilities") or {}
    agent_info = raw.get("agentInfo") or {}
    return AgentInfo(
        protocol_version=int(raw.get("protocolVersion", 1)),
        agent_name=agent_info.get("name"),
        agent_version=agent_info.get("version"),
        load_session=bool(caps.get("loadSession")),
        can_resume=bool(session_caps.get("resume")),
        prompt_capabilities=[k for k, v in prompt_caps.items() if v is True],
    )


def match_compat_patch(agent_info: AgentInfo) -> AgentCompatibilityPatch | None:
    """按 agentInfo 匹配兼容补丁（catalog 的 compat_patch=auto 语义）。"""
    return match_patch(agent_info.agent_name, agent_info.agent_version)


def choose_recovery(agent_info: AgentInfo, binding: Binding | None) -> ResumeKind:
    """按能力与 binding 选择会话恢复策略（设计文档 §2.3）。"""
    if binding is None or binding.agent_session_id is None:
        return "new"
    if agent_info.can_resume:
        return "resume"
    if agent_info.load_session:
        return "load"
    return "new"

"""Handshake module."""

from __future__ import annotations

from dataclasses import dataclass, field

from baton import __version__
from baton.providers.acp.patches import AgentCompatibilityPatch, match_patch
from baton.providers.acp.rpc import RpcConnection
from baton.providers.base import Binding, ResumeKind

BATON_CLIENT_NAME = "baton"


@dataclass
class AgentInfo:
    """Agent Info."""

    protocol_version: int
    agent_name: str | None = None
    agent_version: str | None = None
    load_session: bool = False
    can_resume: bool = False
    prompt_capabilities: list[str] = field(default_factory=list)

    def capability_summary(self) -> str:
        """Capability summary."""
        caps: list[str] = []
        if self.can_resume:
            caps.append("resume")
        if self.load_session:
            caps.append("loadSession")
        caps.extend(self.prompt_capabilities)
        return ", ".join(caps)


def build_client_capabilities() -> dict:
    """Build client capabilities."""
    return {
        "fs": {"readTextFile": False, "writeTextFile": False},
        "terminal": False,
        "session": {"notices": {}},
        "elicitation": {"form": {}},
    }


async def initialize(rpc: RpcConnection) -> AgentInfo:
    """Initialize."""
    return extract_agent_info(await request_initialize(rpc))


async def request_initialize(rpc: RpcConnection) -> dict:
    """Request initialize."""
    return await rpc.request(
        "initialize",
        {
            "protocolVersion": 1,
            "clientCapabilities": build_client_capabilities(),
            "clientInfo": {"name": BATON_CLIENT_NAME, "version": __version__},
        },
    )


def extract_agent_info(raw: dict) -> AgentInfo:
    """Extract agent info."""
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
    """Match compat patch."""
    return match_patch(agent_info.agent_name, agent_info.agent_version)


def choose_recovery(agent_info: AgentInfo, binding: Binding | None) -> ResumeKind:
    """Choose recovery."""
    if binding is None or binding.agent_session_id is None:
        return "new"
    if agent_info.can_resume:
        return "resume"
    if agent_info.load_session:
        return "load"
    return "new"

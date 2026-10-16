"""metadata 测试共享的构造助手（merge / render / acp 三份测试共用，避免多份拷贝）。

builder 只负责把常用字段填上合理缺省值，构造出的条目交给 ChannelResult 后
会统一盖 source 章（见 model.ChannelResult.__post_init__）。
"""

from __future__ import annotations

from collections.abc import Sequence

from baton.metadata.model import (
    AGENT_KIND_PRIMARY,
    AgentEntry,
    ChannelResult,
    CommandEntry,
    ModelEntry,
    SkillEntry,
    ThoughtLevelEntry,
)

# 两个常用通道名（来源标注与合并规则的路由键）
ACP = "acp"
SERVER = "opencode-server"


def model(entry_id: str, *, name: str | None = None, default: bool = False) -> ModelEntry:
    """构造一条模型记录：id 按「provider_id/model_id」拆开填。"""
    provider_id, _, model_id = entry_id.rpartition("/")
    return ModelEntry(
        id=entry_id,
        provider_id=provider_id,
        model_id=model_id,
        name=name if name is not None else model_id,
        default=default,
    )


def agent(
    entry_id: str,
    kind: str = AGENT_KIND_PRIMARY,
    *,
    name: str | None = None,
    default: bool | None = None,
    hidden: bool = False,
    description: str = "",
) -> AgentEntry:
    """构造一条 agent 记录。"""
    return AgentEntry(
        id=entry_id,
        name=name if name is not None else entry_id,
        kind=kind,
        description=description,
        default=default,
        hidden=hidden,
    )


def skill(entry_id: str, *, description: str = "") -> SkillEntry:
    """构造一条 skill 记录。"""
    return SkillEntry(id=entry_id, name=entry_id, description=description)


def command(name: str, *, description: str = "") -> CommandEntry:
    """构造一条 command 记录。"""
    return CommandEntry(name=name, description=description)


def thought_level(
    value: str, *, name: str | None = None, default: bool = False
) -> ThoughtLevelEntry:
    """构造一条推理力度档位记录。"""
    return ThoughtLevelEntry(value=value, name=name if name is not None else value, default=default)


def channel(
    name: str,
    *,
    models: Sequence[ModelEntry] = (),
    agents: Sequence[AgentEntry] = (),
    skills: Sequence[SkillEntry] = (),
    commands: Sequence[CommandEntry] = (),
    thought_levels: Sequence[ThoughtLevelEntry] = (),
    agent_name: str | None = None,
    agent_version: str | None = None,
    warnings: Sequence[str] = (),
) -> ChannelResult:
    """构造一个通道的中间结构（构造时自动给条目盖 source 章）。"""
    return ChannelResult(
        channel=name,
        models=list(models),
        agents=list(agents),
        skills=list(skills),
        commands=list(commands),
        thought_levels=list(thought_levels),
        agent_name=agent_name,
        agent_version=agent_version,
        warnings=list(warnings),
    )

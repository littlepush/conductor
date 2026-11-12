"""metadata 多通道数据的合成规则（纯函数，可穷举单测）。

规则一句话（设计文档 §4.3）：主通道是权威基线，补充通道只做并集补齐，
不覆盖主通道已有结论。分类别：

    models    主通道基线，补充通道按 id（= provider_id/model_id）并集补齐，
              重复项以主通道为准（含 default 标记）；例外：主通道条目
              variants 为空时用补充通道同 id 条目字段级补齐（主通道结构性
              不产出 variants，设计 D6），主通道有值时不覆盖。
    agents    主通道只对 primary 一类有权威；subagent 一类只采信补充通道
              （ACP 结构性拿不到 subagent）；隐藏 agent 一律不输出——采集层
              已过滤，这里再兜底一次，保证「隐藏不出现」是不变量。
    skills    主通道基线（codex 的 skills/list 是权威来源），补充通道按 id
              并集补齐——既有 provider 主通道结构性无 skills，行为不变。
    commands  主通道基线（该通知是可选行为，缺失或为空不视为权威结论），
              补充通道按 name 并集补齐。
    thought_levels 主通道非空时只采信主通道（opencode 的 rogue 防御不变量）；
              主通道为空（结构性缺失，如 zcode 的档位权威来源在磁盘配置层）
              时用补充通道按 value 并集补齐。

其他：agent_name / agent_version 只取自主通道；warnings 按通道顺序汇总；
每条数据的 source 保持产出它的通道名；最终五类清单按标识符字典序排序
（thought_levels 按 value，JSON 契约的一部分，渲染层依赖这个顺序）。
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from typing import TypeVar

from baton.metadata.model import (
    AGENT_KIND_PRIMARY,
    AGENT_KIND_SUBAGENT,
    AgentEntry,
    ChannelResult,
    ModelEntry,
    ProviderMetadata,
    Scope,
)

_T = TypeVar("_T")


def _merge_by_key(
    baseline: Sequence[_T],
    additions: Sequence[Sequence[_T]],
    key: Callable[[_T], str],
) -> list[_T]:
    """基线在前、补充组按序补齐；key 重复时先到者优先；不复制、不改条目。"""
    merged: list[_T] = []
    seen: set[str] = set()
    for entry in [*baseline, *(entry for group in additions for entry in group)]:
        marker = key(entry)
        if marker not in seen:
            seen.add(marker)
            merged.append(entry)
    return merged


def merge_results(
    provider: str,
    primary: ChannelResult,
    supplements: Sequence[ChannelResult] = (),
    *,
    scope: Scope | None = None,
    duration_ms: int | None = None,
) -> ProviderMetadata:
    """把主通道与补充通道的中间结构合成为一份 ProviderMetadata。

    只在主通道成功时调用（主通道失败用 model.make_failure 构造失败条目）。
    scope / duration_ms 由调用方（命令编排层）回填，缺省为全局视角、无耗时。
    """
    supplement_list = list(supplements)

    def _visible(channel: ChannelResult) -> list[AgentEntry]:
        # 隐藏 agent 一律不输出（不变量兜底，正常情况下采集层已过滤）。
        return [entry for entry in channel.agents if not entry.hidden]

    models = _merge_by_key(
        primary.models,
        [channel.models for channel in supplement_list],
        key=lambda entry: entry.id,
    )
    agents_primary = _merge_by_key(
        [entry for entry in _visible(primary) if entry.kind == AGENT_KIND_PRIMARY],
        [
            [entry for entry in _visible(channel) if entry.kind == AGENT_KIND_PRIMARY]
            for channel in supplement_list
        ],
        key=lambda entry: entry.id,
    )
    # subagent 只采信补充通道：主通道出现 subagent 条目（协议上不该发生）直接丢弃。
    agents_subagent = _merge_by_key(
        [],
        [
            [entry for entry in _visible(channel) if entry.kind == AGENT_KIND_SUBAGENT]
            for channel in supplement_list
        ],
        key=lambda entry: entry.id,
    )
    # skills：主通道基线 + 补充通道按 id 并集（与 commands 同构）。历史规则
    # 是「只采信补充通道」——当时全部 provider 的主通道（ACP）结构性无 skills，
    # 该规则与「主通道恒空」等价；codex 接入后主通道（codex-rpc 的
    # skills/list）是 skills 的权威来源，规则对齐 commands。既有 provider
    # 行为不变（主通道基线仍为空，补充通道并集照旧）。
    skills = _merge_by_key(
        primary.skills,
        [channel.skills for channel in supplement_list],
        key=lambda entry: entry.id,
    )
    commands = _merge_by_key(
        primary.commands,
        [channel.commands for channel in supplement_list],
        key=lambda entry: entry.name,
    )
    # thought_levels：主通道非空时只采信主通道（opencode 的 rogue 防御，
    # 补充通道的杂项档位不得混入）；主通道为空（zcode 真机常见，档位权威
    # 来源在磁盘配置层）时用补充通道并集补齐。
    if primary.thought_levels:
        thought_levels = list(primary.thought_levels)
    else:
        thought_levels = _merge_by_key(
            [],
            [channel.thought_levels for channel in supplement_list],
            key=lambda entry: entry.value,
        )
    # models 字段级补齐例外（设计 D6）：主通道结构性不产出 variants
    # （configOptions 无此信息），条目 id 命中且主通道 variants 为空时，
    # 用补充通道同 id 条目的 variants 补齐；主通道有值时不覆盖。
    models = _fill_model_variants(models, supplement_list)

    return ProviderMetadata(
        provider=provider,
        ok=True,
        agent_name=primary.agent_name,
        agent_version=primary.agent_version,
        scope=scope if scope is not None else Scope(),
        duration_ms=duration_ms,
        models=sorted(models, key=lambda entry: entry.id),
        agents=sorted([*agents_primary, *agents_subagent], key=lambda entry: entry.id),
        skills=sorted(skills, key=lambda entry: entry.id),
        commands=sorted(commands, key=lambda entry: entry.name),
        thought_levels=sorted(thought_levels, key=lambda entry: entry.value),
        warnings=[*primary.warnings, *(w for channel in supplement_list for w in channel.warnings)],
        primary_channel=primary.channel,
    )


def _fill_model_variants(
    models: Sequence[ModelEntry], supplements: Sequence[ChannelResult]
) -> list[ModelEntry]:
    """models 的 variants 字段级补齐：仅当主通道条目 variants 为空时生效。

    补充通道同 id 条目也无 variants 时保持为空；主通道有值时不覆盖。
    补齐优先级：多个补充通道含同 id 条目且均有 variants 时，取通道列表
    顺序的最后一个（dict 推导按序覆盖，后到者胜——与 _merge_by_key 的
    「先到者优先」方向相反，特此说明）。
    用 dataclasses.replace 产出新条目，不改传入条目本身。
    """
    supplement_variants: dict[str, list[str]] = {
        entry.id: list(entry.variants)
        for channel in supplements
        for entry in channel.models
        if entry.variants
    }
    filled: list[ModelEntry] = []
    for entry in models:
        patch = supplement_variants.get(entry.id)
        if not entry.variants and patch:
            entry = dataclasses.replace(entry, variants=list(patch))
        filled.append(entry)
    return filled

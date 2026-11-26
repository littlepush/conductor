"""Merge module."""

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
    """Merge by key."""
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
    """Merge results."""
    supplement_list = list(supplements)

    def _visible(channel: ChannelResult) -> list[AgentEntry]:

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

    agents_subagent = _merge_by_key(
        [],
        [
            [entry for entry in _visible(channel) if entry.kind == AGENT_KIND_SUBAGENT]
            for channel in supplement_list
        ],
        key=lambda entry: entry.id,
    )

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

    if primary.thought_levels:
        thought_levels = list(primary.thought_levels)
    else:
        thought_levels = _merge_by_key(
            [],
            [channel.thought_levels for channel in supplement_list],
            key=lambda entry: entry.value,
        )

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
    """Fill model variants."""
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

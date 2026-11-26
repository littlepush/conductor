"""Render module."""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Sequence

from baton.metadata.model import (
    AGENT_KIND_PRIMARY,
    AGENT_KIND_SUBAGENT,
    SCOPE_PROJECT,
    ProviderMetadata,
    build_envelope,
    normalize_text,
    truncate_for_display,
)
from baton.provision import WRITE_MODE_ZH

_CONFIG_KINDS = (
    ("agents_md", "AGENTS.md"),
    ("mcp", "MCP"),
    ("skills", "skills"),
    ("agents", "agents"),
)


def render_json(
    providers: Sequence[ProviderMetadata],
    baton_version: str | None = None,
    generated_at: str | None = None,
) -> str:
    """Render json."""
    envelope = build_envelope(providers, baton_version=baton_version, generated_at=generated_at)
    return json.dumps(envelope, ensure_ascii=False, indent=2)


def render_human(meta: ProviderMetadata) -> str:
    """Render human."""
    if not meta.ok:
        lines = [
            f"== provider: {meta.provider} ==",
            f"(failed {meta.error_code}) {meta.error_message}",
            *(f"(warning) {w}" for w in meta.warnings),
        ]
        return "\n".join(lines)

    blocks = [
        _render_header(meta),
        _render_models(meta),
        _render_agents(meta),
        _render_skills(meta),
        _render_commands(meta),
        _render_thought_levels(meta),
        _render_config(meta),
    ]
    if meta.warnings:
        blocks.append("\n".join(f"(warning) {w}" for w in meta.warnings))
    return "\n\n".join(blocks)


def _display_width(text: str) -> int:
    """Display width."""
    return sum(2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in text)


def _pad(text: str, width: int) -> str:
    """Pad."""
    return text + " " * max(0, width - _display_width(text))


def _cell(text: str) -> str:
    """Cell."""
    return truncate_for_display(normalize_text(text))


def _suffix(source: str, primary_channel: str | None) -> str:
    """Suffix."""
    if source and primary_channel and source != primary_channel:
        return f"  [{source}]"
    return ""


def _kind_label(kind: str) -> str:
    """Kind label."""
    if kind == AGENT_KIND_PRIMARY:
        return "primary"
    if kind == AGENT_KIND_SUBAGENT:
        return "subagent"
    return kind


def _render_header(meta: ProviderMetadata) -> str:
    """Render header."""
    parts = [f"== provider: {meta.provider}"]
    agent_desc = " ".join(value for value in (meta.agent_name, meta.agent_version) if value)
    if agent_desc:
        parts.append(f" ({agent_desc})")
    if meta.scope.mode == SCOPE_PROJECT:
        parts.append(f" scope: project (workdir: {meta.scope.workdir})")
    else:
        parts.append(" scope: global (no workdir given)")
    if meta.duration_ms is not None:
        parts.append(f" took {meta.duration_ms / 1000:.1f}s")
    return "".join(parts) + " =="


def _render_models(meta: ProviderMetadata) -> str:
    """Render models."""
    head = f"[models] {len(meta.models)} items"
    default_model = next((entry for entry in meta.models if entry.default), None)
    if default_model is not None:
        head += f" (default {default_model.id})"
    width = max((_display_width(entry.id) for entry in meta.models), default=0)
    lines = [head]
    for entry in meta.models:
        row = (
            f"  {_pad(entry.id, width)}  {_cell(entry.name)}"
            f"{_suffix(entry.source, meta.primary_channel)}"
        )
        lines.append(row.rstrip())
    return "\n".join(lines)


def _render_agents(meta: ProviderMetadata) -> str:
    """Render agents."""
    primaries = [entry for entry in meta.agents if entry.kind == AGENT_KIND_PRIMARY]
    subagents = [entry for entry in meta.agents if entry.kind != AGENT_KIND_PRIMARY]
    head = (
        f"[agents] {len(meta.agents)} items (primary {len(primaries)} / subagents {len(subagents)})"
    )
    id_width = max((_display_width(entry.id) for entry in meta.agents), default=0)
    label_width = max((_display_width(_kind_label(entry.kind)) for entry in meta.agents), default=0)
    lines = [head]
    for entry in primaries + subagents:
        label = _kind_label(entry.kind)

        name_cell = _cell(entry.name)
        description_cell = _cell(entry.description)
        display = f"{name_cell}: {description_cell}" if entry.description else name_cell
        row = (
            f"  {_pad(entry.id, id_width)}  "
            f"{_pad(label, label_width)}  "
            f"{display}{_suffix(entry.source, meta.primary_channel)}"
        )
        lines.append(row.rstrip())
    return "\n".join(lines)


def _render_skills(meta: ProviderMetadata) -> str:
    """Render skills."""
    width = max((_display_width(entry.id) for entry in meta.skills), default=0)
    lines = [f"[skills] {len(meta.skills)} items"]
    for entry in meta.skills:
        row = (
            f"  {_pad(entry.id, width)}  "
            f"{_cell(entry.description)}{_suffix(entry.source, meta.primary_channel)}"
        )
        lines.append(row.rstrip())
    return "\n".join(lines)


def _render_thought_levels(meta: ProviderMetadata) -> str:
    """Render thought levels."""
    head = f"[thought_levels] {len(meta.thought_levels)} items"
    default_entry = next((entry for entry in meta.thought_levels if entry.default), None)
    if default_entry is not None:
        head += f" (default {default_entry.value})"
    width = max((_display_width(entry.value) for entry in meta.thought_levels), default=0)
    lines = [head]
    for entry in meta.thought_levels:
        row = (
            f"  {_pad(entry.value, width)}  "
            f"{_cell(entry.name)}{_suffix(entry.source, meta.primary_channel)}"
        )
        lines.append(row.rstrip())
    return "\n".join(lines)


def _render_commands(meta: ProviderMetadata) -> str:
    """Render commands."""
    width = max((_display_width(entry.name) for entry in meta.commands), default=0)
    lines = [f"[commands] {len(meta.commands)} items"]
    for entry in meta.commands:
        row = (
            f"  {_pad(entry.name, width)}  "
            f"{_cell(entry.description)}{_suffix(entry.source, meta.primary_channel)}"
        )
        lines.append(row.rstrip())
    return "\n".join(lines)


def _render_config(meta: ProviderMetadata) -> str:
    """Render config."""
    lines = ["[config] sync layout (static declaration, paths keep ~)"]
    layout = meta.config_layout
    if not layout:
        lines.append("  (this provider is not in the sync layout table)")
        return "\n".join(lines)
    for kind, label in _CONFIG_KINDS:
        target = layout.get(kind)
        if target is None:
            lines.append(f"  {_pad(label, 9)}  not supported")
            continue
        mode = WRITE_MODE_ZH.get(target.get("write_mode", ""), target.get("write_mode", ""))
        extra = ""
        if kind == "mcp":
            key_path = ".".join(target.get("key_path", []))
            extra = f"  format={target.get('format')}  key={key_path}"
        lines.append(f"  {_pad(label, 9)}  {target.get('path')}  {mode}{extra}")
    return "\n".join(lines)

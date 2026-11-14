"""metadata 的双格式输出（渲染层，与采集完全解耦）。

人类可读（默认）与 JSON（--json）两种格式，形态见设计文档 §4.5。排序约定：
数据进入 ProviderMetadata 前已由合成层排好（四类条目按标识符字典序），
JSON 原样输出；人类可读格式仅 agents 一节例外——按「主 agent → 子代理」
分组展示、组内保持 id 字典序（对使用者更友好），其余三类与 JSON 同序。

来源标注：人类可读格式里，凡来源通道不是主通道的条目，行尾标注
「[通道名]」（如 [opencode-server]），五类清单统一处理，让使用者一眼
看出哪些数据来自补充通道。

对齐说明：终端列按「显示宽度」对齐（中日韩全角字符按 2 列计），
避免中英文混排时空格对不齐。
"""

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

# config_layout 的维度顺序与人类可读标签（与 JSON 键一一对应）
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
    """渲染 JSON 信封文本（稳定契约，供 server / 程序消费）。

    baton_version / generated_at 可注入（测试用），缺省取 baton 版本与当前
    本地时间。结尾不带换行——换行由 app 层统一驱动（§4.7.7，两种格式一致）。
    """
    envelope = build_envelope(providers, baton_version=baton_version, generated_at=generated_at)
    return json.dumps(envelope, ensure_ascii=False, indent=2)


def render_human(meta: ProviderMetadata) -> str:
    """渲染单个 provider 的人类可读文本（成功 = 五节清单，失败 = 错误文本）。"""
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
    """字符串的终端显示宽度：全角/宽字符按 2 列算，其余按 1 列。"""
    return sum(2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in text)


def _pad(text: str, width: int) -> str:
    """按显示宽度把 text 右侧补空格到 width 列（对齐中英文混排的列）。"""
    return text + " " * max(0, width - _display_width(text))


def _cell(text: str) -> str:
    """渲染层文本单元格：公共归一 + 160 显示截断（§4.7.6，JSON 侧不截断）。"""
    return truncate_for_display(normalize_text(text))


def _suffix(source: str, primary_channel: str | None) -> str:
    """补充通道条目的行尾来源标注；主通道条目不标注。"""
    if source and primary_channel and source != primary_channel:
        return f"  [{source}]"
    return ""


def _kind_label(kind: str) -> str:
    """agent 类别的人类可读标签（未知类别回退为原值）。"""
    if kind == AGENT_KIND_PRIMARY:
        return "primary"
    if kind == AGENT_KIND_SUBAGENT:
        return "subagent"
    return kind


def _render_header(meta: ProviderMetadata) -> str:
    """标题行：provider、agent 名与版本、采集视角、耗时。"""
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
    """[models] 节：默认模型标在节头，来源为补充通道的行尾标注。"""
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
    """[agents] 节：主 agent 在前、子代理在后，组内按 id 字典序（合成层已排好）。"""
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
        # 字段级截断：name 与 description 各自过归一 + 160 上限后再拼接，
        # 避免一个长字段吃掉另一个字段的显示预算（§4.7.6）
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
    """[skills] 节。"""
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
    """[thought_levels] 节：默认档标在节头（缺省模型的档位选择器，设计 D6）。"""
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
    """[commands] 节。"""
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
    """[config] 节：同步布局的静态声明（baton sync 的写入目标，每维度一行）。"""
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

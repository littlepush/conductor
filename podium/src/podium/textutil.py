"""文本小工具（prompt 块的文本拼接；core 与 api 层共用的纯函数）。

独立成模块是为了分层干净：turn_manager（core 层）与 api.serializers
都需要「文本块拼接」，避免 core → api 的依赖倒挂。
"""

from __future__ import annotations


def text_content(blocks: list[dict]) -> str:
    """全部文本块拼接（user prompt 的 content_text / 聚合消息的 text）。"""
    parts = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
    return "".join(parts)

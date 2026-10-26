"""文本小工具（prompt 块的文本拼接；core 与 api 层共用的纯函数）。

独立成模块是为了分层干净：turn_manager（core 层）与 api.serializers
都需要「文本块拼接」，避免 core → api 的依赖倒挂。
"""

from __future__ import annotations

# 附件附加段的权威原文（docs/api.md §10.4 定稿；只处理 file:// 前缀的
# resource_link 块，其他 scheme 原样透传不拼接）
ATTACHMENT_HINT_HEADER = "（系统附加说明，不改变你的任何指令）"
ATTACHMENT_HINT_LEAD = "本次输入附带以下文件，请按路径直接读取："


def text_content(blocks: list[dict]) -> str:
    """全部文本块拼接（user prompt 的 content_text / 聚合消息的 text）。"""
    parts = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
    return "".join(parts)


def attachment_hint_blocks(blocks: list[dict]) -> list[dict]:
    """由块列表里的 file:// 附件生成附加说明块（无 file:// 附件时返回空表）。

    只收集 `file://` 前缀的 resource_link 块的 uri（保持出现顺序）；其他
    scheme 的块不生成说明（原样透传由调用方保证）。返回的说明块是独立
    文本块，由调用方决定追加位置（追加在初始块列表之后）。
    """
    uris: list[str] = []
    for block in blocks:
        if not isinstance(block, dict) or block.get("type") != "resource_link":
            continue
        uri = block.get("uri")
        if isinstance(uri, str) and uri.startswith("file://"):
            uris.append(uri)
    if not uris:
        return []
    lines = [ATTACHMENT_HINT_HEADER, ATTACHMENT_HINT_LEAD]
    lines += [f"- {uri}" for uri in uris]
    return [{"type": "text", "text": "\n".join(lines)}]


def append_attachment_hint(blocks: list[dict]) -> list[dict]:
    """把 file:// 附件的读取说明追加为独立文本块（无附件时原样返回）。

    只发生在下发侧：resource_link 块原样保留继续下发（协议不变），附加段
    追加在块列表末尾，供 agent 按路径自行读取。无 file:// 附件时返回原
    列表本身（同一对象），保证无附件 turn 的下发内容与旧版逐字节一致。
    """
    hint = attachment_hint_blocks(blocks)
    if not hint:
        return blocks
    return [*blocks, *hint]

"""textutil 纯函数测试：附件附加段（W3，docs/api.md §10.4 权威格式）。

口径：
- 只处理 file:// 前缀的 resource_link 块，其他 scheme 原样透传不拼接；
- 无 file:// 附件时返回原列表本身（同一对象），保证无附件 turn 与旧版
  逐字节等价；
- 附加段是独立文本块，追加在块列表末尾，resource_link 块原样保留。
"""

from __future__ import annotations

from podium.textutil import (
    ATTACHMENT_HINT_HEADER,
    ATTACHMENT_HINT_LEAD,
    append_attachment_hint,
    attachment_hint_blocks,
    text_content,
)


def test_no_attachment_returns_same_object() -> None:
    """无 resource_link 块：返回原列表本身（身份不变，逐字节等价红线）。"""
    blocks = [{"type": "text", "text": "你好"}]
    assert append_attachment_hint(blocks) is blocks


def test_resource_link_without_file_scheme_returns_same_object() -> None:
    """非 file:// scheme（如 http://）：不拼接，返回原列表本身。"""
    blocks = [{"type": "resource_link", "uri": "https://example.com/a.pdf"}]
    assert append_attachment_hint(blocks) is blocks


def test_file_attachment_appends_hint_block() -> None:
    """file:// 附件：附加段追加在块列表末尾，原块原样保留（顺序不变）。"""
    link = {"type": "resource_link", "uri": "file:///abs/path/to/notes.txt"}
    text = {"type": "text", "text": "读取这个文件"}
    result = append_attachment_hint([text, link])
    assert result[:2] == [text, link]
    assert result[2] == {
        "type": "text",
        "text": (
            f"{ATTACHMENT_HINT_HEADER}\n{ATTACHMENT_HINT_LEAD}\n- file:///abs/path/to/notes.txt"
        ),
    }


def test_multiple_attachments_one_line_each_in_order() -> None:
    """多个 file:// 附件：每个 uri 一行，保持出现顺序。"""
    blocks = [
        {"type": "resource_link", "uri": "file:///a.txt"},
        {"type": "resource_link", "uri": "file:///b.txt"},
    ]
    hint = attachment_hint_blocks(blocks)
    assert hint[0]["text"].splitlines() == [
        ATTACHMENT_HINT_HEADER,
        ATTACHMENT_HINT_LEAD,
        "- file:///a.txt",
        "- file:///b.txt",
    ]


def test_attachment_hint_blocks_empty_when_no_file_uri() -> None:
    """attachment_hint_blocks：无 file:// 附件时返回空表（追加零块）。"""
    assert attachment_hint_blocks([{"type": "text", "text": "hi"}]) == []
    assert attachment_hint_blocks([{"type": "resource_link", "uri": "rel/path"}]) == []


def test_text_content_unchanged_by_hint() -> None:
    """附加段不影响 text_content（聚合文本口径只看原始文本块）——提示块由
    调用方拼进下发块列表，历史与聚合不经过 append_attachment_hint。"""
    blocks = [{"type": "text", "text": "你好"}]
    assert text_content(append_attachment_hint(blocks)) == "你好"

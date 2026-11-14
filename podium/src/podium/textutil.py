"""Text utilities (text assembly for prompt blocks; pure functions shared by the core and api layers).

A separate module to keep the layering clean: turn_manager (the core layer)
and api.serializers both need "text block assembly", and this avoids a
core -> api dependency inversion.
"""

from __future__ import annotations

# The authoritative original text of the attachment append section (finalized in docs/api.md §10.4;
# only file:// prefixed resource_link blocks are processed, other schemes pass through untouched)
ATTACHMENT_HINT_HEADER = "(System note; it does not change any of your instructions)"
ATTACHMENT_HINT_LEAD = "This input carries the following files; read them directly by path:"


def text_content(blocks: list[dict]) -> str:
    """Concatenate all text blocks (the content_text of a user prompt / an aggregated message)."""
    parts = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
    return "".join(parts)


def prompt_summary(blocks: list[dict], max_len: int = 60) -> str | None:
    """用户提示词的单行摘要（turn 行头的展示数据源）：第一个非空 text 块的
    首行，超长截断。无文本（纯附件 prompt）返回 None。"""
    for block in blocks:
        if not (isinstance(block, dict) and block.get("type") == "text"):
            continue
        text = str(block.get("text", "")).strip()
        if not text:
            continue
        first_line = text.splitlines()[0].strip()
        if len(first_line) > max_len:
            first_line = first_line[: max_len - 1] + "…"
        return first_line or None
    return None


def attachment_hint_blocks(blocks: list[dict]) -> list[dict]:
    """Generate the attachment explanation blocks from the file:// attachments in a block list (returns an empty list when there are no file:// attachments).

    Only the uris of `file://`-prefixed resource_link blocks are collected
    (keeping the appearance order); blocks of other schemes generate no
    explanation (passing through untouched is guaranteed by the caller). The
    returned explanation blocks are independent text blocks; the caller
    decides where to append them (appended after the initial block list).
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
    """Append the file:// attachment reading explanation as an independent text block (returns the list unchanged when there are no attachments).

    Only happens on the delivery side: the resource_link blocks are kept and
    delivered as-is (the protocol is unchanged), and the explanation section is
    appended at the end of the block list for the agent to read by path. With
    no file:// attachments, the original list itself is returned (the same
    object), guaranteeing the delivered content of an attachment-free turn
    stays byte-identical to the old version.
    """
    hint = attachment_hint_blocks(blocks)
    if not hint:
        return blocks
    return [*blocks, *hint]

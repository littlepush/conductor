"""textutil pure-function tests: the attachment append section (W3, docs/api.md §10.4 is the authoritative format).

Semantics:
- only resource_link blocks with the file:// prefix are processed; other schemes pass through untouched with no append;
- when there is no file:// attachment, the original list itself is returned (the same object), keeping a
  no-attachment turn byte-for-byte equivalent with the old version;
- the append section is a standalone text block appended at the end of the block list; the resource_link
  blocks are kept as-is.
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
    """No resource_link blocks: the original list itself is returned (identity unchanged, the byte-for-byte equivalence red line)."""
    blocks = [{"type": "text", "text": "hello"}]
    assert append_attachment_hint(blocks) is blocks


def test_resource_link_without_file_scheme_returns_same_object() -> None:
    """Non-file:// schemes (e.g. http://): no append, the original list itself is returned."""
    blocks = [{"type": "resource_link", "uri": "https://example.com/a.pdf", "name": "a.pdf"}]
    assert append_attachment_hint(blocks) is blocks


def test_file_attachment_appends_hint_block() -> None:
    """A file:// attachment: the append section lands at the end of the block list and the original blocks are kept as-is (order unchanged)."""
    link = {"type": "resource_link", "uri": "file:///abs/path/to/notes.txt", "name": "notes.txt"}
    text = {"type": "text", "text": "read this file"}
    result = append_attachment_hint([text, link])
    assert result[:2] == [text, link]
    assert result[2] == {
        "type": "text",
        "text": (
            f"{ATTACHMENT_HINT_HEADER}\n{ATTACHMENT_HINT_LEAD}\n- file:///abs/path/to/notes.txt"
        ),
    }


def test_multiple_attachments_one_line_each_in_order() -> None:
    """Multiple file:// attachments: one line per uri, in order of appearance."""
    blocks = [
        {"type": "resource_link", "uri": "file:///a.txt", "name": "a.txt"},
        {"type": "resource_link", "uri": "file:///b.txt", "name": "b.txt"},
    ]
    hint = attachment_hint_blocks(blocks)
    assert hint[0]["text"].splitlines() == [
        ATTACHMENT_HINT_HEADER,
        ATTACHMENT_HINT_LEAD,
        "- file:///a.txt",
        "- file:///b.txt",
    ]


def test_attachment_hint_blocks_empty_when_no_file_uri() -> None:
    """attachment_hint_blocks: returns an empty list when there is no file:// attachment (zero blocks appended)."""
    assert attachment_hint_blocks([{"type": "text", "text": "hi"}]) == []
    assert (
        attachment_hint_blocks([{"type": "resource_link", "uri": "rel/path", "name": "path"}]) == []
    )


def test_text_content_unchanged_by_hint() -> None:
    """The append section does not affect text_content (the aggregated-text semantics only look at the original
    text blocks) — the hint block is spliced into the outgoing block list by the caller, and history and
    aggregation do not go through append_attachment_hint."""
    blocks = [{"type": "text", "text": "hello"}]
    assert text_content(append_attachment_hint(blocks)) == "hello"

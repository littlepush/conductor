"""The display copy builder of the prompt dispatch record (renderer.build_prompt_display_copy).

The execution record stores a display copy of the delivered prompt, not the
raw text: known injected values (the formatter's submit token, the loopback
server address) are hidden by exact value match, everything else stays
verbatim. Coverage: replacement with occurrence counts, nested structures,
the untouched original, and the no-secret cases (empty values, no match).
"""

from __future__ import annotations

from podium.conductor.renderer import REDACTED_TEXT, build_prompt_display_copy

SERVER = "http://127.0.0.1:4099"
TOKEN = "s3cret-token-value"


def blocks_with(server_url: str, token: str) -> list[dict]:
    """A step prompt shape: the user text plus an environment hint embedding both values."""
    return [
        {
            "type": "text",
            "text": f"review the proposal\nsubmit to {server_url}/api/internal/output-submit?token={token}",
        },
        {
            "type": "text",
            "text": f"Session base: {server_url}\nCommands: POST {server_url}/api/...",
        },
    ]


def test_known_values_are_replaced_and_counted() -> None:
    """The submit token and the server address are replaced everywhere; the
    redaction notes carry one entry per kind with the occurrence count."""
    display, redactions = build_prompt_display_copy(
        blocks_with(SERVER, TOKEN),
        [("submit_token", TOKEN), ("server_address", SERVER)],
    )
    joined = "\n".join(block["text"] for block in display)
    assert SERVER not in joined
    assert TOKEN not in joined
    assert joined.count(REDACTED_TEXT) == 4  # 1 token + 3 address occurrences
    assert {"kind": "submit_token", "occurrences": 1} in redactions
    assert {"kind": "server_address", "occurrences": 3} in redactions
    # The replaced text keeps its surrounding shape (the URL stays readable)
    assert f"/api/internal/output-submit?token={REDACTED_TEXT}" in joined


def test_original_blocks_stay_untouched() -> None:
    """The input list is deep-copied: the delivered prompt keeps its raw text."""
    blocks = blocks_with(SERVER, TOKEN)
    build_prompt_display_copy(blocks, [("submit_token", TOKEN)])
    assert TOKEN in blocks[0]["text"]
    assert SERVER in blocks[1]["text"]


def test_empty_and_unmatched_secrets_are_not_reported() -> None:
    """An empty value hides nothing; a value that does not appear produces no
    redaction entry — the notes list only what was actually hidden."""
    blocks = [{"type": "text", "text": "plain prompt"}]
    display, redactions = build_prompt_display_copy(
        blocks, [("server_address", ""), ("submit_token", "absent-token")]
    )
    assert display == blocks
    assert redactions == []


def test_nested_structures_are_searched() -> None:
    """Attachment-like nested blocks (lists of dicts) are covered too."""
    blocks = [
        {
            "type": "attachment",
            "items": [{"name": "a.txt", "url": f"{SERVER}/uploads/a.txt"}],
        }
    ]
    display, redactions = build_prompt_display_copy(blocks, [("server_address", SERVER)])
    assert SERVER not in str(display)
    assert redactions == [{"kind": "server_address", "occurrences": 1}]

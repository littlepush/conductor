"""Prompt write entries share rules without changing the submitted data."""

import copy
import subprocess
import sys

import pytest

from baton import app
from baton.protocol.prompt import InvalidPromptBlock, prompt_text, validate_prompt_blocks
from podium import turn_manager


@pytest.mark.parametrize(
    "blocks",
    [None, [], "text", [None], [1], [{}], [{"type": "image"}], [{"type": []}], [{"type": {}}]],
)
def test_write_entries_reject_the_same_invalid_blocks(blocks: object) -> None:
    assert app.validate_prompt_blocks is validate_prompt_blocks
    assert turn_manager.validate_prompt_blocks is validate_prompt_blocks
    for validate in [app.validate_prompt_blocks, turn_manager.validate_prompt_blocks]:
        with pytest.raises(InvalidPromptBlock):
            validate(blocks)


def test_valid_blocks_are_preserved_and_rendered() -> None:
    blocks = [
        {"type": "text", "text": "  Review\nthis  "},
        {"type": "resource_link", "uri": "file:///work/report.txt"},
        {"type": "text"},
    ]
    saved = copy.deepcopy(blocks)
    for validate in [app.validate_prompt_blocks, turn_manager.validate_prompt_blocks]:
        validate(blocks)
    assert blocks == saved
    assert prompt_text(blocks) == "  Review\nthis  \nfile:///work/report.txt\n"


def test_protocol_import_does_not_initialize_providers() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import baton.protocol.prompt; "
            "assert not any(n.startswith('baton.providers') for n in sys.modules)",
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr

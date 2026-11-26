"""Test llm extract module."""

from __future__ import annotations

import json

from podium.conductor.llm_extract import (
    build_extract_user_message,
    format_spec_to_json_schema,
)

RESPONSE = "this is step original output full text."


def test_user_message_with_instruction() -> None:
    """Test that user message with instruction."""
    spec = {
        "type": "list",
        "items": {"type": "string"},
        "instruction": "extract every task list item, each item only preserve pine ocean rain dune description.",
    }
    schema_json = json.dumps(format_spec_to_json_schema(spec), ensure_ascii=False)
    message = build_extract_user_message(RESPONSE, spec)
    assert message == (
        f"[Existing Task Output]\n{RESPONSE}\n"
        "\n[Your Task]\n"
        "Extract the result according to the format requirements below, then call the "
        "submit_formatted_result tool to submit it (the tool's value argument is the extracted result):\n"
        f"{schema_json}\n"
        "Additional note: extract every task list item, each item only preserve pine ocean rain dune description."
    )
    # The Additional note line comes after the schema JSON (inside the task part, not after it)
    assert message.index(schema_json) < message.index("Additional note:")


def test_user_message_omits_instruction_line() -> None:
    """Test that user message omits instruction line."""
    for spec in ({"type": "boolean"}, {"type": "string", "instruction": "  "}):
        message = build_extract_user_message(RESPONSE, spec)
        assert message.startswith(f"[Existing Task Output]\n{RESPONSE}\n\n[Your Task]\n")
        assert message.endswith(
            "Extract the result according to the format requirements below, then call the "
            "submit_formatted_result tool to submit it (the tool's value argument is the extracted result):\n"
            + json.dumps(format_spec_to_json_schema(spec), ensure_ascii=False)
        )
        assert "Additional note" not in message

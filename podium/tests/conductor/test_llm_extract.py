"""The llm_endpoint extraction channel's user-message tests (design doc §6.3 / §6.4).

Coverage: the extraction user message asserted verbatim in both forms — with the
format declaration's instruction appended as a「补充说明」line after the schema,
and without it (missing / blank instruction omits the line).
"""

from __future__ import annotations

import json

from podium.conductor.llm_extract import (
    build_extract_user_message,
    format_spec_to_json_schema,
)

RESPONSE = "这是步骤的原始输出全文。"


def test_user_message_with_instruction() -> None:
    """instruction declared: the 补充说明 line rides after the schema JSON, verbatim."""
    spec = {
        "type": "list",
        "items": {"type": "string"},
        "instruction": "提取待办清单的每个条目，每条只保留一句话说明。",
    }
    schema_json = json.dumps(format_spec_to_json_schema(spec), ensure_ascii=False)
    message = build_extract_user_message(RESPONSE, spec)
    assert message == (
        f"[Existing Task Output]\n{RESPONSE}\n"
        "\n[Your Task]\n"
        "Extract the result according to the format requirements below, then call the "
        "submit_formatted_result tool to submit it (the tool's value argument is the extracted result):\n"
        f"{schema_json}\n"
        "Additional note: 提取待办清单的每个条目，每条只保留一句话说明。"
    )
    # The Additional note line comes after the schema JSON (inside the task part, not after it)
    assert message.index(schema_json) < message.index("Additional note:")


def test_user_message_omits_instruction_line() -> None:
    """instruction missing / blank: the whole 补充说明 line is omitted."""
    for spec in ({"type": "boolean"}, {"type": "string", "instruction": "  "}):
        message = build_extract_user_message(RESPONSE, spec)
        assert message.startswith(f"[Existing Task Output]\n{RESPONSE}\n\n[Your Task]\n")
        assert message.endswith(
            "Extract the result according to the format requirements below, then call the "
            "submit_formatted_result tool to submit it (the tool's value argument is the extracted result):\n"
            + json.dumps(format_spec_to_json_schema(spec), ensure_ascii=False)
        )
        assert "Additional note" not in message

"""Test renderer module."""

from __future__ import annotations

import pytest

from podium.conductor.renderer import (
    PromptAssemblyError,
    configure_prompt_byte_limit,
    describe_format_schema,
    escape_additional_input_title,
    render_additional_input,
    render_formatter_prompt,
    render_step_prompt,
)

USER_INPUT = "\u8bf7\u628a\u767b\u5f55\u9875\u7684\u62a5\u9519\u63d0\u793a\u6539\u5f97\u53cb\u597d\u4e00\u4e9b"
CONFIG = "please pond cloud moss violet"


def test_full_three_sections_exact_layout() -> None:
    """All three sections: fixed headings, blank lines between sections, verbatim content."""
    prompt = render_step_prompt(
        user_input=USER_INPUT,
        config=CONFIG,
        extra_inputs=[("plan", "plan body", "Approved plan")],
    )
    assert prompt == (
        f"# Current Turn Input\n{USER_INPUT}\n\n# Additional Input: Approved plan\nplan body"
        f"\n\n# What You Are To Do\n{CONFIG}"
    )


def test_no_readable_inputs_omits_section() -> None:
    """Test that no readable inputs omits section."""
    prompt = render_step_prompt(user_input=USER_INPUT, config=CONFIG)
    assert prompt == f"# Current Turn Input\n{USER_INPUT}\n\n# What You Are To Do\n{CONFIG}"
    assert "# Additional Input:" not in prompt
    # An explicit empty list is omitted as well
    prompt2 = render_step_prompt(user_input=USER_INPUT, config=CONFIG, extra_inputs=[])
    assert "# Additional Input:" not in prompt2


def test_extra_inputs_multiple_keys_in_declared_order() -> None:
    """Test that extra inputs multiple keys in declared order."""
    prompt = render_step_prompt(
        user_input=USER_INPUT,
        config=CONFIG,
        extra_inputs=[
            ("plan", "hazel violet pond meadow\nmultiple lines content\n END_OF_PLAN", "Plan"),
            ("report", "full report A", "Report"),
        ],
    )
    assert prompt.index("# Additional Input: Plan") < prompt.index("# Additional Input: Report")
    assert "hazel violet pond meadow\nmultiple lines content\n END_OF_PLAN" in prompt
    assert "full report A" in prompt


def test_input_value_verbatim() -> None:
    """The input values are carried in verbatim (the value-sourcing and consume semantics
    are the engine's / the artifacts module's job; this test only asserts the assembler
    passes the given text through verbatim)."""
    final_message = "ocean linden snow stone: requires changes\n\nVERDICT: requires changes"
    prompt = render_step_prompt(
        user_input=USER_INPUT,
        config=CONFIG,
        extra_inputs=[("review-opinion", final_message, None)],
    )
    assert final_message in prompt


def test_additional_input_uses_name_when_title_is_missing() -> None:
    assert render_additional_input(name="plan.step_response", content="Body") == (
        "# Additional Input: plan\\.step\\_response\nBody"
    )


def test_empty_additional_input_content_keeps_the_heading() -> None:
    prompt = render_step_prompt(
        user_input="Request",
        config="Act",
        extra_inputs=[("empty", "", "Empty input")],
    )
    assert prompt == (
        "# Current Turn Input\nRequest\n\n# Additional Input: Empty input\n\n\n# What You Are To Do\nAct"
    )


def test_additional_input_title_escapes_each_ascii_punctuation_character_once() -> None:
    punctuation = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
    escaped = "".join(f"\\{character}" for character in punctuation)
    assert escape_additional_input_title(punctuation) == escaped
    assert escape_additional_input_title("  Plan during text  ") == "  Plan during text  "
    assert (
        render_additional_input(name="unused", content="Body", prompt_title="Plan [v2]")
        == "# Additional Input: Plan \\[v2\\]\nBody"
    )


def test_oversize_prompt_names_offending_section() -> None:
    """An assembled prompt over 1 MiB -> PromptAssemblyError whose message locates the oversize section and its size."""
    big = "character" * (
        1024 * 1024
    )  # a 1 MiB body alone is already over the limit (headings and blank lines add more)
    # A single oversize section: the message contains that section's name and its size.
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_step_prompt(user_input=big, config=CONFIG)
    assert "current turn input" in exc_info.value.message
    assert "bytes" in exc_info.value.message
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_step_prompt(user_input="x", config=big)
    assert "what you are to do" in exc_info.value.message
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_step_prompt(user_input="x", config="c", extra_inputs=[("plan", big, None)])
    assert "additional input" in exc_info.value.message
    # A formatter prompt over the limit also locates the section (the raw content to format)
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_formatter_prompt(
            response_text=big,
            format_spec={"type": "boolean"},
            submit_url=SUBMIT_URL,
            submit_token=TOKEN,
        )
    assert "existing task output" in exc_info.value.message
    # Each 400K-char section is itself over the limit: the message names every oversize section
    head = "character" * (400 * 1024)
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_step_prompt(user_input=head, config=head, extra_inputs=[("plan", head, None)])
    assert "total" in exc_info.value.message
    assert "additional input" in exc_info.value.message  # every oversize section is named
    # The exact boundary under the limit: within 1 MiB returns normally
    ok = render_step_prompt(user_input="character" * 1000, config="c")
    assert len(ok.encode("utf-8")) <= 1024 * 1024


def test_prompt_byte_limit_can_be_increased_or_disabled() -> None:
    content = "x" * (1024 * 1024 + 1)
    try:
        configure_prompt_byte_limit(2 * 1024 * 1024)
        assert content in render_step_prompt(user_input=content, config="Review")
        configure_prompt_byte_limit(None)
        assert content in render_step_prompt(user_input=content, config="Review")
    finally:
        configure_prompt_byte_limit(1024 * 1024)


# ---- Formatter prompt ----

SUBMIT_URL = "http://127.0.0.1:4099/api/internal/output-submit"
TOKEN = "tok-test"

RESPONSE = "\u8fd9\u662f\u6b65\u9aa4\u7684\u539f\u59cb\u8f93\u51fa\u5168\u6587\u3002"


def test_formatter_prompt_verbatim_with_instruction() -> None:
    """Test that formatter prompt verbatim with instruction."""
    spec = {
        "type": "enum",
        "values": ["approve", "requires changes"],
        "instruction": "ocean wind teal wave CI willow coral fog willow state, olive pond hill spring content output conclusion.",
    }
    prompt = render_formatter_prompt(
        response_text=RESPONSE, format_spec=spec, submit_url=SUBMIT_URL, submit_token=TOKEN
    )
    assert prompt == (
        f"[Existing Task Output]\n{RESPONSE}\n"
        "\n"
        "[Your Task]\n"
        "Extract the required information from the text under [Existing Task Output] "
        "according to the format requirements, then submit the result to the upstream "
        "service via http post. Give your final reply only after the submission succeeds.\n"
        "\n"
        "<http api>\n"
        f"POST {SUBMIT_URL}\n"
        f"Authorization: Bearer {TOKEN}\n"
        "Content-Type: application/json\n"
        "\n"
        "The request body must be JSON in the following shape (value is the result you extracted; submit only the result itself):\n"
        '{"value": <result>}\n'
        "\n"
        "The format requirement is:\n"
        "one of the following enum values: approve, requires changes\n"
        "Additional note: ocean wind teal wave CI willow coral fog willow state, olive pond hill spring content output conclusion.\n"
        "\n"
        "* Do not put the extracted result in your reply body; submit it only via HTTP"
    )


def test_formatter_prompt_omits_instruction_line() -> None:
    """Test that formatter prompt omits instruction line."""
    for spec in ({"type": "boolean"}, {"type": "string", "instruction": "  "}):
        prompt = render_formatter_prompt(
            response_text=RESPONSE, format_spec=spec, submit_url=SUBMIT_URL, submit_token=TOKEN
        )
        assert (
            "Extract the required information from the text under [Existing Task Output]" in prompt
        )
        assert "instruction" not in prompt
        assert "Additional note" not in prompt


def test_structure_description_five_types() -> None:
    """The structure description text of the five types (per-type generation rules)."""
    assert describe_format_schema({"type": "number"}) == "a number"
    assert (
        describe_format_schema({"type": "number", "min": 0, "max": 100})
        == "a number (>= 0 / <= 100)"
    )
    assert describe_format_schema({"type": "number", "min": 1}) == "a number (>= 1)"
    assert describe_format_schema({"type": "boolean"}) == "a boolean: true or false"
    assert (
        describe_format_schema({"type": "enum", "values": ["a", "b", "c"]})
        == "one of the following enum values: a, b, c"
    )
    assert describe_format_schema({"type": "string"}) == "a string"
    assert (
        describe_format_schema({"type": "string", "max_length": 50})
        == "a string (at most 50 characters)"
    )
    assert (
        describe_format_schema({"type": "list", "items": {"type": "string"}})
        == "a JSON array whose elements are a string"
    )
    assert (
        describe_format_schema(
            {
                "type": "list",
                "items": {"type": "enum", "values": ["high", "low"]},
            }
        )
        == "a JSON array whose elements are one of the following enum values: high, low"
    )


def test_formatter_prompt_oversize_fails() -> None:
    with pytest.raises(PromptAssemblyError):
        render_formatter_prompt(
            response_text="character" * (1024 * 1024),
            format_spec={"type": "boolean"},
            submit_url=SUBMIT_URL,
            submit_token=TOKEN,
        )


# ---- C6: orchestration-switch bridge sections ----


def test_bridge_sections_with_prev_response() -> None:
    """The bridge sections' authoritative format asserted verbatim (including the previous result + background note + history query hint)."""
    from podium.conductor.renderer import render_bridge_sections

    assert render_bridge_sections(
        prev_response="ridge sand wood meadow",
        history_url="http://127.0.0.1:4099/api/sessions/cs_x/messages",
    ) == (
        "# Result Of The Previous Turn\nridge sand wood meadow\n"
        "\n# Background Note\nThe conversation before this turn ran under a different workflow; this turn follows the new arrangement.\n"
        "To see the full conversation history before this turn, call GET "
        "http://127.0.0.1:4099/api/sessions/cs_x/messages (paginated history messages of this session)."
    )


def test_bridge_sections_omits_empty_result() -> None:
    """An empty previous result (failed / interrupted terminal): the result section is omitted entirely, leaving only the background note."""
    from podium.conductor.renderer import render_bridge_sections

    assert render_bridge_sections(
        prev_response=None, history_url="http://h/api/sessions/cs_x/messages"
    ) == (
        "# Background Note\nThe conversation before this turn ran under a different workflow; this turn follows the new arrangement.\n"
        "To see the full conversation history before this turn, call GET http://h/api/sessions/cs_x/messages"
        " (paginated history messages of this session)."
    )


def test_sugared_single_prompt_layout() -> None:
    """The sugared single bridge prompt: current input, previous result, and background note."""
    from podium.conductor.renderer import render_sugared_single_prompt

    assert render_sugared_single_prompt(
        user_input="cliff hazel hazel frost after of input",
        prev_response="A work result",
        history_url="http://h/api/sessions/cs_x/messages",
    ) == (
        "# User Input\ncliff hazel hazel frost after of input\n"
        "\n# Result Of The Previous Turn\nA work result\n"
        "\n# Background Note\nThe conversation before this turn ran under a different workflow; this turn follows the new arrangement.\n"
        "To see the full conversation history before this turn, call GET http://h/api/sessions/cs_x/messages"
        " (paginated history messages of this session)."
    )


def test_step_prompt_bridge_inserted_after_user_input() -> None:
    """Test that step prompt bridge inserted after user input."""
    prompt = render_step_prompt(
        user_input="orchestration input",
        config="do A",
        bridge_text="# Result Of The Previous Turn\nX\n\n# Background Note\ndescription text",
    )
    assert prompt == (
        "# Current Turn Input\norchestration input\n"
        "\n# Result Of The Previous Turn\nX\n\n# Background Note\ndescription text\n"
        "\n# What You Are To Do\ndo A"
    )


# ---- Execution environment hint block ----

from podium.conductor.renderer import (  # noqa: E402
    ASYNC_WORK_RULE,
    CONDUCTOR_VERSION,
    ENV_HINT_HEADER,
    append_environment_hint,
    async_work_rule_block,
    environment_hint_block,
)

ENV_KWARGS = {
    "session_id": "cs_x",
    "turn_id": "tn_x",
    "provider": "opencode",
    "server_base_url": "http://127.0.0.1:4099",
}


def test_environment_hint_simple_turn_verbatim() -> None:
    """Test that environment hint simple turn verbatim."""
    block = environment_hint_block(**ENV_KWARGS)
    assert block == {
        "type": "text",
        "text": (
            "(System note; it does not change any of your instructions)\n"
            "## Extra Execution Environment Info\n"
            f"* You are currently running as the opencode agent managed by Conductor - {CONDUCTOR_VERSION}.\n"
            "* Current SessionId: cs_x\n"
            "* TurnId for this turn: tn_x\n"
            "* To get the full context of this task, query Conductor's local HTTP API.\n"
            "\n"
            "## Conductor Info Query API\n"
            "* Server URL: http://127.0.0.1:4099\n"
            "* To create a session for a subtask or use Conductor without the Web UI, "
            "read GET http://127.0.0.1:4099/web/conductor-api/SKILL.md for the HTTP API guide.\n"
            "* Full conversation history of this session (messages across all turns, paginated): "
            "GET http://127.0.0.1:4099/api/sessions/cs_x/messages\n"
            "* Basic info of all turns in this session (paginated): "
            "GET http://127.0.0.1:4099/api/sessions/cs_x/turns\n"
            "* Details of the current turn (orchestration steps and execution records included): "
            "GET http://127.0.0.1:4099/api/sessions/cs_x/turns/tn_x\n"
            "* Pagination convention for list endpoints: append ?limit=N (default 50, max 1000) and ?offset=N to page through results\n"
            "* If a query returns 401, this deployment has access credentials configured and this query channel is unavailable; do not retry"
        ),
    }
    assert "Current step" not in block["text"]


def test_environment_hint_skill_url_line_same_for_step_and_positions() -> None:
    """The SKILL address line sits right after the Server URL line and renders the
    same URL derived from server_base_url for an orchestration step with full
    job-position values (the simple-turn form is pinned verbatim above)."""
    block = environment_hint_block(
        **ENV_KWARGS,
        step_id="fix_problem#2#write_code",
        turn_number=3,
        job_number=10,
        previous_job_step_id="fix_problem",
    )
    text = block["text"]
    line = (
        "* To create a session for a subtask or use Conductor without the Web UI, "
        "read GET http://127.0.0.1:4099/web/conductor-api/SKILL.md for the HTTP API guide."
    )
    assert line in text
    assert text.index("* Server URL: http://127.0.0.1:4099") < text.index(line)
    assert text.index(line) < text.index("* Full conversation history of this session")


def test_environment_hint_orchestration_renders_step_line() -> None:
    """Test that environment hint orchestration renders step line."""
    block = environment_hint_block(**ENV_KWARGS, step_id="review")
    assert "* Current step: review\n" in block["text"]
    assert (
        block["text"].index("* TurnId for this turn: tn_x")
        < block["text"].index("* Current step: review")
        < block["text"].index("* To get the full context of this task")
    )


def test_environment_hint_renders_fixed_job_position_example() -> None:
    """The third turn's tenth job identifies fix_problem as its preceding job."""
    block = environment_hint_block(
        **ENV_KWARGS,
        step_id="fix_problem#2#write_code",
        turn_number=3,
        job_number=10,
        previous_job_step_id="fix_problem",
    )
    text = block["text"]
    assert "* Turn number in this session: 3\n" in text
    assert "* Job number in this turn: 10\n" in text
    assert "* Previous job in this turn: fix_problem\n" in text
    assert text.index("* Current step: fix_problem#2#write_code") < text.index(
        "* Turn number in this session: 3"
    )
    assert text.index("* Turn number in this session: 3") < text.index(
        "* Job number in this turn: 10"
    )
    assert text.index("* Job number in this turn: 10") < text.index(
        "* Previous job in this turn: fix_problem"
    )


@pytest.mark.parametrize(
    ("kwargs", "missing_line"),
    [
        ({"turn_number": None}, "* Turn number in this session:"),
        ({"job_number": None}, "* Job number in this turn:"),
        ({"previous_job_step_id": None}, "* Previous job in this turn:"),
        ({"previous_job_step_id": ""}, "* Previous job in this turn:"),
    ],
)
def test_environment_hint_omits_missing_job_position_line(
    kwargs: dict[str, int | str | None], missing_line: str
) -> None:
    """A missing execution-position value omits only its own line."""
    values: dict[str, int | str | None] = {
        "turn_number": 3,
        "job_number": 10,
        "previous_job_step_id": "draft",
        **kwargs,
    }
    block = environment_hint_block(**ENV_KWARGS, **values)
    assert missing_line not in block["text"]
    expected_lines = {
        "turn_number": "* Turn number in this session: 3",
        "job_number": "* Job number in this turn: 10",
        "previous_job_step_id": "* Previous job in this turn: draft",
    }
    for name, line in expected_lines.items():
        if values[name] not in (None, ""):
            assert line in block["text"]


def test_append_environment_hint_appends_last_without_mutation() -> None:
    """The hint is appended as the last block in a new list; the input list is not modified."""
    original = [{"type": "text", "text": "user input"}]
    result = append_environment_hint(original, **ENV_KWARGS, step_id="draft")
    assert original == [{"type": "text", "text": "user input"}]
    assert len(result) == 3
    assert result[0] == {"type": "text", "text": "user input"}
    assert result[-2] == async_work_rule_block()
    assert result[-2]["text"] == f"{ENV_HINT_HEADER}\n{ASYNC_WORK_RULE}"
    assert result[-2]["text"].isascii()
    assert result[-1] == environment_hint_block(**ENV_KWARGS, step_id="draft")


def test_append_environment_hint_forwards_job_position_values() -> None:
    """The append helper forwards all execution-position values to the hint renderer."""
    result = append_environment_hint(
        [],
        **ENV_KWARGS,
        turn_number=3,
        job_number=10,
        previous_job_step_id="draft",
    )
    assert result[-1] == environment_hint_block(
        **ENV_KWARGS,
        turn_number=3,
        job_number=10,
        previous_job_step_id="draft",
    )

"""Assembler and formatter prompt generation tests (design doc §4.1 / §4.4.3 / §10 C0).

Coverage: the four sections' values and fixed headings, the entry step omitting
the second section, no extra_inputs omitting the third section, multiple keys
of the fourth section rendered in declaration order with the full content, the
previous step output carried in verbatim (the value-sourcing definition —
taking the final message of the rerun after a format-retry rerun — is
guaranteed by the engine; this test only asserts the assembler passes the given
text through verbatim), the 1 MiB oversize failure (prompt_assembly_error),
the authoritative formatter prompt text asserted verbatim, the omitted
instruction line, and the structure description text of the five types.
"""

from __future__ import annotations

import pytest

from podium.conductor.renderer import (
    PromptAssemblyError,
    describe_format_schema,
    render_formatter_prompt,
    render_step_prompt,
)

USER_INPUT = "请把登录页的报错提示改得友好一些"
CONFIG = "请审查上述需求并给出修改方案"


def test_full_four_sections_exact_layout() -> None:
    """All four sections: fixed headings, blank lines between sections, verbatim content."""
    prompt = render_step_prompt(
        user_input=USER_INPUT,
        config=CONFIG,
        previous_output="上一步的输出全文",
        extra_inputs=[("plan", "方案正文")],
    )
    assert prompt == (
        "# 用户输入\n"
        f"{USER_INPUT}\n"
        "\n"
        "# 上一步骤输出\n"
        "上一步的输出全文\n"
        "\n"
        "# 额外补充的信息\n"
        "## plan\n"
        "方案正文\n"
        "\n"
        "# 你要做的事情\n"
        f"{CONFIG}"
    )


def test_entry_step_omits_previous_output() -> None:
    """The entry step has no source job: the second section is omitted entirely (no dangling heading)."""
    prompt = render_step_prompt(user_input=USER_INPUT, config=CONFIG)
    assert prompt == f"# 用户输入\n{USER_INPUT}\n\n# 你要做的事情\n{CONFIG}"
    assert "上一步骤输出" not in prompt


def test_no_extra_inputs_omits_third_section() -> None:
    """Without an extra_inputs declaration: the third section is omitted entirely."""
    prompt = render_step_prompt(user_input=USER_INPUT, config=CONFIG, previous_output="x")
    assert "额外补充的信息" not in prompt
    # An explicit empty list is omitted as well
    prompt2 = render_step_prompt(user_input=USER_INPUT, config=CONFIG, extra_inputs=[])
    assert "额外补充的信息" not in prompt2


def test_extra_inputs_multiple_keys_in_declared_order() -> None:
    """Multiple keys of the fourth section are ordered by declaration, each key getting one ## subheading, rendering the full content."""
    prompt = render_step_prompt(
        user_input=USER_INPUT,
        config=CONFIG,
        extra_inputs=[
            ("plan", "第一份方案\n多行内容\n END_OF_PLAN"),
            ("report", "报告全文 A"),
        ],
    )
    assert prompt.index("## plan") < prompt.index("## report")
    assert "第一份方案\n多行内容\n END_OF_PLAN" in prompt
    assert "报告全文 A" in prompt


def test_previous_output_verbatim() -> None:
    """The previous step output is carried in verbatim.

    The value-sourcing definition (take the full final message of the source job
    that triggered the transition; after a format-retry rerun, take the rerun's
    final message) is implemented by the engine in the C3 phase; this test only
    covers the renderer passing the given text through verbatim.
    """
    final_message = "审查结论：需修改\n\nVERDICT: 需修改"
    prompt = render_step_prompt(user_input=USER_INPUT, config=CONFIG, previous_output=final_message)
    assert final_message in prompt


def test_oversize_prompt_names_offending_section() -> None:
    """An assembled prompt over 1 MiB -> PromptAssemblyError whose message locates the oversize section and its size."""
    big = "字" * (
        1024 * 1024
    )  # a 1 MiB body alone is already over the limit (headings and blank lines add more)
    # A single oversize section: the message contains that section's name (用户输入 / 你要做的事情) and its size
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_step_prompt(user_input=big, config=CONFIG)
    assert "用户输入" in exc_info.value.message
    assert "字节" in exc_info.value.message
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_step_prompt(user_input="x", config=big)
    assert "你要做的事情" in exc_info.value.message
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_step_prompt(user_input="x", config="c", previous_output=big)
    assert "上一步骤输出" in exc_info.value.message
    # A formatter prompt over the limit also locates the section (the raw content to format)
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_formatter_prompt(
            response_text=big,
            format_spec={"type": "boolean"},
            submit_url=SUBMIT_URL,
            submit_token=TOKEN,
        )
    assert "任务已有输出" in exc_info.value.message
    # Each section within the limit but the total over: reports the overall oversize and names the largest section
    head = "字" * (400 * 1024)
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_step_prompt(user_input=head, config=head, previous_output=head)
    assert "整体" in exc_info.value.message or "总体积" in exc_info.value.message
    assert (
        "上一步骤输出" in exc_info.value.message
    )  # the three sections are equal; any one of them is named
    # The exact boundary under the limit: within 1 MiB returns normally
    ok = render_step_prompt(user_input="字" * 1000, config="c")
    assert len(ok.encode("utf-8")) <= 1024 * 1024


# ---- Formatter prompt ----

SUBMIT_URL = "http://127.0.0.1:4099/api/internal/output-submit"
TOKEN = "tok-test"

RESPONSE = "这是步骤的原始输出全文。"


def test_formatter_prompt_verbatim_with_instruction() -> None:
    """The authoritative formatter prompt text asserted verbatim (including the instruction line)."""
    spec = {
        "type": "enum",
        "values": ["通过", "需修改"],
        "instruction": "先调用 CI 接口查询状态，再结合原始内容输出结论。",
    }
    prompt = render_formatter_prompt(
        response_text=RESPONSE, format_spec=spec, submit_url=SUBMIT_URL, submit_token=TOKEN
    )
    assert prompt == (
        f"[任务已有输出]\n{RESPONSE}\n"
        "\n"
        "[你的任务]\n"
        "针对「任务已有输出」的文本，按「格式化要求」进行格式化信息提取，"
        "并将结果通过 http post，返回给上游服务。提交成功后再给出你的最终回复。\n"
        "\n"
        "<http api>\n"
        f"POST {SUBMIT_URL}\n"
        f"Authorization: Bearer {TOKEN}\n"
        "Content-Type: application/json\n"
        "\n"
        "请求体必须是如下形态的 JSON（value 为你提取的结果，只提交结果本身）：\n"
        '{"value": <结果>}\n'
        "\n"
        "格式化要求为：\n"
        "以下枚举值之一：通过、需修改\n"
        "\n"
        "* 不要在你的回复正文里输出提取结果，只通过 HTTP 提交\n"
        "* 先调用 CI 接口查询状态，再结合原始内容输出结论。"
    )


def test_formatter_prompt_omits_instruction_line() -> None:
    """instruction missing / blank: the whole line is omitted."""
    for spec in ({"type": "boolean"}, {"type": "string", "instruction": "  "}):
        prompt = render_formatter_prompt(
            response_text=RESPONSE, format_spec=spec, submit_url=SUBMIT_URL, submit_token=TOKEN
        )
        assert "针对「任务已有输出」的文本" in prompt
        assert "instruction" not in prompt


def test_structure_description_five_types() -> None:
    """The structure description text of the five types (per-type generation rules)."""
    assert describe_format_schema({"type": "number"}) == "一个数字"
    assert (
        describe_format_schema({"type": "number", "min": 0, "max": 100})
        == "一个数字（≥ 0 / ≤ 100）"
    )
    assert describe_format_schema({"type": "number", "min": 1}) == "一个数字（≥ 1）"
    assert describe_format_schema({"type": "boolean"}) == "一个布尔值：true 或 false"
    assert (
        describe_format_schema({"type": "enum", "values": ["a", "b", "c"]})
        == "以下枚举值之一：a、b、c"
    )
    assert describe_format_schema({"type": "string"}) == "一个字符串"
    assert (
        describe_format_schema({"type": "string", "max_length": 50})
        == "一个字符串（最长 50 个字符）"
    )
    assert (
        describe_format_schema({"type": "list", "items": {"type": "string"}})
        == "一个 JSON 数组，元素为 一个字符串"
    )
    assert (
        describe_format_schema(
            {
                "type": "list",
                "items": {"type": "enum", "values": ["高", "低"]},
                "min_items": 1,
                "max_items": 3,
            }
        )
        == "一个 JSON 数组，元素为 以下枚举值之一：高、低（≥ 1 项 / ≤ 3 项）"
    )


def test_formatter_prompt_oversize_fails() -> None:
    with pytest.raises(PromptAssemblyError):
        render_formatter_prompt(
            response_text="字" * (1024 * 1024),
            format_spec={"type": "boolean"},
            submit_url=SUBMIT_URL,
            submit_token=TOKEN,
        )


# ---- C6: orchestration-switch bridge sections ----


def test_bridge_sections_with_prev_response() -> None:
    """The bridge sections' authoritative format asserted verbatim (including the previous result + background note + history query hint)."""
    from podium.conductor.renderer import render_bridge_sections

    assert render_bridge_sections(
        prev_response="上一轮的交付全文",
        history_url="http://127.0.0.1:4099/api/sessions/cs_x/messages",
    ) == (
        "# 上一轮任务的结果\n上一轮的交付全文\n"
        "\n# 背景说明\n本轮之前的对话由另一个不同的工作流处理，本轮按新的安排执行。\n"
        "如需了解本轮之前的完整对话历史，可调用 GET "
        "http://127.0.0.1:4099/api/sessions/cs_x/messages（分页查询本会话的历史消息）。"
    )


def test_bridge_sections_omits_empty_result() -> None:
    """An empty previous result (failed / interrupted terminal): the result section is omitted entirely, leaving only the background note."""
    from podium.conductor.renderer import render_bridge_sections

    assert render_bridge_sections(
        prev_response=None, history_url="http://h/api/sessions/cs_x/messages"
    ) == (
        "# 背景说明\n本轮之前的对话由另一个不同的工作流处理，本轮按新的安排执行。\n"
        "如需了解本轮之前的完整对话历史，可调用 GET http://h/api/sessions/cs_x/messages"
        "（分页查询本会话的历史消息）。"
    )


def test_sugared_single_prompt_layout() -> None:
    """The sugared single bridge prompt: user input + the previous turn's result + the background note (no config section)."""
    from podium.conductor.renderer import render_sugared_single_prompt

    assert render_sugared_single_prompt(
        user_input="换人后的输入",
        prev_response="A 的工作结果",
        history_url="http://h/api/sessions/cs_x/messages",
    ) == (
        "# 用户输入\n换人后的输入\n"
        "\n# 上一轮任务的结果\nA 的工作结果\n"
        "\n# 背景说明\n本轮之前的对话由另一个不同的工作流处理，本轮按新的安排执行。\n"
        "如需了解本轮之前的完整对话历史，可调用 GET http://h/api/sessions/cs_x/messages"
        "（分页查询本会话的历史消息）。"
    )


def test_step_prompt_bridge_inserted_after_user_input() -> None:
    """Orchestrated entry bridging: the bridge sections are inserted after "用户输入" and before "上一步骤输出 / 额外补充"."""
    prompt = render_step_prompt(
        user_input="编排输入",
        config="做 A",
        bridge_text="# 上一轮任务的结果\nX\n\n# 背景说明\n说明文字",
    )
    assert prompt == (
        "# 用户输入\n编排输入\n"
        "\n# 上一轮任务的结果\nX\n\n# 背景说明\n说明文字\n"
        "\n# 你要做的事情\n做 A"
    )


# ---- Multi-source second section (orchestration convergence T1) ----


def test_multi_source_upstream_section() -> None:
    """More than one arrival source: the second section's heading is "上游步骤输出", with one
    ## <step name> subsection per source in arrival order (the same layout as the multi-key third section)."""
    prompt = render_step_prompt(
        user_input=USER_INPUT,
        config=CONFIG,
        upstream_sources=[("research", "研究结论全文"), ("draft", "草稿全文")],
    )
    assert prompt == (
        "# 用户输入\n"
        f"{USER_INPUT}\n"
        "\n"
        "# 上游步骤输出\n"
        "## research\n"
        "研究结论全文\n"
        "\n"
        "## draft\n"
        "草稿全文\n"
        "\n"
        "# 你要做的事情\n"
        f"{CONFIG}"
    )
    # Arrival order is the subsection order
    assert prompt.index("## research") < prompt.index("## draft")


def test_single_source_keeps_legacy_format() -> None:
    """Exactly one source: the current format is kept (the heading "上一步骤输出" + the full text, no subsections),
    byte-identical with existing templates; the "上游步骤输出" heading does not appear."""
    legacy = render_step_prompt(
        user_input=USER_INPUT, config=CONFIG, previous_output="上一步的输出全文"
    )
    assert "# 上一步骤输出\n上一步的输出全文" in legacy
    assert "上游步骤输出" not in legacy
    assert "## " not in legacy.split("# 额外补充的信息")[0].split("# 上一步骤输出", 1)[1]

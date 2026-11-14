"""Assembler and formatter prompt generation tests (design doc §4.1 / §4.4.3 / §10 C0).

Coverage: the three sections' values and fixed headings (user input / 输入信息 /
你要做的事情), no readable inputs omitting the 输入信息 section, multiple keys
rendered in declaration order with the full content, the 1 MiB oversize failure
(prompt_assembly_error), the authoritative formatter prompt text asserted
verbatim, the omitted instruction line, and the structure description text of
the five types.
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


def test_full_three_sections_exact_layout() -> None:
    """All three sections: fixed headings, blank lines between sections, verbatim content."""
    prompt = render_step_prompt(
        user_input=USER_INPUT,
        config=CONFIG,
        extra_inputs=[("plan", "方案正文")],
    )
    assert prompt == (
        f"# 用户输入\n{USER_INPUT}\n\n# 输入信息\n## plan\n方案正文\n\n# 你要做的事情\n{CONFIG}"
    )


def test_no_readable_inputs_omits_section() -> None:
    """Without readable inputs: the 输入信息 section is omitted entirely (no dangling heading)."""
    prompt = render_step_prompt(user_input=USER_INPUT, config=CONFIG)
    assert prompt == f"# 用户输入\n{USER_INPUT}\n\n# 你要做的事情\n{CONFIG}"
    assert "输入信息" not in prompt
    # An explicit empty list is omitted as well
    prompt2 = render_step_prompt(user_input=USER_INPUT, config=CONFIG, extra_inputs=[])
    assert "输入信息" not in prompt2


def test_extra_inputs_multiple_keys_in_declared_order() -> None:
    """Multiple keys of the 输入信息 section are ordered by declaration, each key getting one ## subheading, rendering the full content."""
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


def test_input_value_verbatim() -> None:
    """The input values are carried in verbatim (the value-sourcing and consume semantics
    are the engine's / the artifacts module's job; this test only asserts the assembler
    passes the given text through verbatim)."""
    final_message = "审查结论：需修改\n\nVERDICT: 需修改"
    prompt = render_step_prompt(
        user_input=USER_INPUT, config=CONFIG, extra_inputs=[("review-opinion", final_message)]
    )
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
        render_step_prompt(user_input="x", config="c", extra_inputs=[("plan", big)])
    assert "输入信息" in exc_info.value.message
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
        render_step_prompt(user_input=head, config=head, extra_inputs=[("plan", head)])
    assert "整体" in exc_info.value.message or "总体积" in exc_info.value.message
    assert "输入信息" in exc_info.value.message  # the sections are equal; any one of them is named
    # The exact boundary under the limit: within 1 MiB returns normally
    ok = render_step_prompt(user_input="字" * 1000, config="c")
    assert len(ok.encode("utf-8")) <= 1024 * 1024


# ---- Formatter prompt ----

SUBMIT_URL = "http://127.0.0.1:4099/api/internal/output-submit"
TOKEN = "tok-test"

RESPONSE = "这是步骤的原始输出全文。"


def test_formatter_prompt_verbatim_with_instruction() -> None:
    """The authoritative formatter prompt text asserted verbatim (the instruction rides inside the 格式化要求 section)."""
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
        "补充说明：先调用 CI 接口查询状态，再结合原始内容输出结论。\n"
        "\n"
        "* 不要在你的回复正文里输出提取结果，只通过 HTTP 提交"
    )


def test_formatter_prompt_omits_instruction_line() -> None:
    """instruction missing / blank: the whole 补充说明 line is omitted."""
    for spec in ({"type": "boolean"}, {"type": "string", "instruction": "  "}):
        prompt = render_formatter_prompt(
            response_text=RESPONSE, format_spec=spec, submit_url=SUBMIT_URL, submit_token=TOKEN
        )
        assert "针对「任务已有输出」的文本" in prompt
        assert "instruction" not in prompt
        assert "补充说明" not in prompt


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
        describe_format_schema({"type": "list", "items": {"type": "enum", "values": ["高", "低"]}})
        == "一个 JSON 数组，元素为 以下枚举值之一：高、低"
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
    """Orchestrated entry bridging: the bridge sections are inserted after "用户输入" and before "输入信息"."""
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


# ---- Execution environment hint block ----

from podium.conductor.renderer import (  # noqa: E402
    ASYNC_WORK_RULE,
    CONDUCTOR_VERSION,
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
    """A simple turn (no step_id): the authoritative hint text asserted verbatim, no「当前步骤」line."""
    block = environment_hint_block(**ENV_KWARGS)
    assert block == {
        "type": "text",
        "text": (
            "（系统附加说明，不改变你的任何指令）\n"
            "## 额外执行环境信息\n"
            f"* 当前正在使用 Conductor - {CONDUCTOR_VERSION} 管理的 opencode 进行任务执行。\n"
            "* 当前的 SessionId 为：cs_x\n"
            "* 本轮 TurnId 为：tn_x\n"
            "* 如需了解本次任务的完整上下文，可以查询 Conductor 的本地 HTTP 接口。\n"
            "\n"
            "## Conductor 信息查询接口说明\n"
            "* Server URL：http://127.0.0.1:4099\n"
            "* 查询本会话完整对话历史（跨全部 Turn 的消息，分页返回）："
            "GET http://127.0.0.1:4099/api/sessions/cs_x/messages\n"
            "* 查询本会话所有 Turn 的基础信息（分页返回）："
            "GET http://127.0.0.1:4099/api/sessions/cs_x/turns\n"
            "* 查询当前 Turn 的详情（含编排步骤与执行记录）："
            "GET http://127.0.0.1:4099/api/sessions/cs_x/turns/tn_x\n"
            "* 列表接口分页约定：追加查询参数 ?limit=N（默认 50，最大 1000）与 ?offset=N 逐页翻取\n"
            "* 若查询返回 401，说明该部署启用了访问凭证，此查询通道不可用，无需重试"
        ),
    }
    assert "当前步骤" not in block["text"]


def test_environment_hint_orchestration_renders_step_line() -> None:
    """An orchestration job (step_id given): the「当前步骤」line is rendered right after the turn line."""
    block = environment_hint_block(**ENV_KWARGS, step_id="review")
    assert "* 当前步骤：review\n" in block["text"]
    assert (
        block["text"].index("* 本轮 TurnId 为：tn_x")
        < block["text"].index("* 当前步骤：review")
        < block["text"].index("* 如需了解本次任务的完整上下文")
    )


def test_append_environment_hint_appends_last_without_mutation() -> None:
    """The hint is appended as the last block in a new list; the input list is not modified."""
    original = [{"type": "text", "text": "用户输入"}]
    result = append_environment_hint(original, **ENV_KWARGS, step_id="draft")
    assert original == [{"type": "text", "text": "用户输入"}]
    assert len(result) == 3
    assert result[0] == {"type": "text", "text": "用户输入"}
    assert result[-2] == async_work_rule_block()
    assert result[-2]["text"] == ASYNC_WORK_RULE
    assert result[-2]["text"].isascii()
    assert result[-1] == environment_hint_block(**ENV_KWARGS, step_id="draft")

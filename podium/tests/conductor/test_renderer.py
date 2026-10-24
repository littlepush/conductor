"""拼接器与 formatter 提示词生成测试（设计文档 §4.1 / §4.4.3 / §10 C0）。

覆盖：四段取值与固定标题、入口步骤省略第二段、无 extra_inputs 省略第三段、
第四段多 key 按声明顺序渲染 content 全文、上一步骤输出逐字带入（含格式修复
重跑后取重跑后消息的取值口径由引擎保证，这里断言拼接逐字保真）、1 MiB 超限
失败（prompt_assembly_error）、formatter 提示词权威原文逐字断言、instruction
省略行、五种类型的结构说明文本。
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
    """四段全量：标题固定、段间空行、内容逐字。"""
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
    """入口步骤没有来源 job：第二段整段省略（不留空标题）。"""
    prompt = render_step_prompt(user_input=USER_INPUT, config=CONFIG)
    assert prompt == f"# 用户输入\n{USER_INPUT}\n\n# 你要做的事情\n{CONFIG}"
    assert "上一步骤输出" not in prompt


def test_no_extra_inputs_omits_third_section() -> None:
    """无 extra_inputs 声明：第三段整段省略。"""
    prompt = render_step_prompt(user_input=USER_INPUT, config=CONFIG, previous_output="x")
    assert "额外补充的信息" not in prompt
    # 显式空列表同样省略
    prompt2 = render_step_prompt(user_input=USER_INPUT, config=CONFIG, extra_inputs=[])
    assert "额外补充的信息" not in prompt2


def test_extra_inputs_multiple_keys_in_declared_order() -> None:
    """第四段多 key 按声明顺序排列，每个 key 一个 ## 子标题，渲染 content 全文。"""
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
    """上一步骤输出逐字保真。

    取值口径（取触发转移的来源 job 的最终消息全文；格式修复重跑后取重跑后的
    最终消息）由引擎在 C3 阶段实现；本测试只覆盖 renderer 对传入文本的逐字
    透传。"""
    final_message = "审查结论：需修改\n\nVERDICT: 需修改"
    prompt = render_step_prompt(user_input=USER_INPUT, config=CONFIG, previous_output=final_message)
    assert final_message in prompt


def test_oversize_prompt_names_offending_section() -> None:
    """拼接结果超过 1 MiB → PromptAssemblyError，错误信息定位超限的段与体积。"""
    big = "字" * (1024 * 1024)  # 1 MiB 的内容本体已超限（还有标题与空行）
    # 单段超限：错误信息含该段名（用户输入 / 你要做的事情）与体积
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
    # formatter 提示词超限同样定位到段（待格式化的原始内容）
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_formatter_prompt(response_text=big, format_spec={"type": "boolean"})
    assert "待格式化的原始内容" in exc_info.value.message
    # 各段都在限内但总体积超限：报整体超限并给出最大段
    head = "字" * (400 * 1024)
    with pytest.raises(PromptAssemblyError) as exc_info:
        render_step_prompt(user_input=head, config=head, previous_output=head)
    assert "整体" in exc_info.value.message or "总体积" in exc_info.value.message
    assert "上一步骤输出" in exc_info.value.message  # 三段等大，取其一即含段名
    # 恰好不超限的边界：1 MiB 以内正常返回
    ok = render_step_prompt(user_input="字" * 1000, config="c")
    assert len(ok.encode("utf-8")) <= 1024 * 1024


# ---- formatter 提示词 ----

RESPONSE = "这是步骤的原始输出全文。"


def test_formatter_prompt_verbatim_with_instruction() -> None:
    """formatter 提示词权威原文逐字断言（含 instruction 行）。"""
    spec = {
        "type": "enum",
        "values": ["通过", "需修改"],
        "instruction": "先调用 CI 接口查询状态，再结合原始内容输出结论。",
    }
    prompt = render_formatter_prompt(response_text=RESPONSE, format_spec=spec)
    assert prompt == (
        f"# 待格式化的原始内容\n{RESPONSE}\n"
        "\n"
        "# 格式化要求\n"
        "以下枚举值之一：通过、需修改\n"
        "\n"
        "# 你要做的事情\n"
        "请把「待格式化的原始内容」整理为「格式化要求」所描述的结果。\n"
        "先调用 CI 接口查询状态，再结合原始内容输出结论。\n"
        "你的输出必须且只能以一个 ```json 围栏代码块结尾，"
        "块内为符合要求的结果本身（不包裹解释文字、不使用变量名）。"
    )


def test_formatter_prompt_omits_instruction_line() -> None:
    """instruction 缺省 / 空白：该行整行省略。"""
    for spec in ({"type": "boolean"}, {"type": "string", "instruction": "  "}):
        prompt = render_formatter_prompt(response_text=RESPONSE, format_spec=spec)
        assert "整理为「格式化要求」所描述的结果。\n你的输出" in prompt
        assert "instruction" not in prompt


def test_structure_description_five_types() -> None:
    """五种类型的结构说明文本（逐类型生成规则）。"""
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
        render_formatter_prompt(response_text="字" * (1024 * 1024), format_spec={"type": "boolean"})


# ---- C6：编排切换桥接段 ----


def test_bridge_sections_with_prev_response() -> None:
    """桥接段权威格式逐字断言（含上一轮结果 + 背景说明 + 历史查询指引）。"""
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
    """上一轮结果为空（失败 / 中断终态）：结果段整段省略，仅背景说明。"""
    from podium.conductor.renderer import render_bridge_sections

    assert render_bridge_sections(
        prev_response=None, history_url="http://h/api/sessions/cs_x/messages"
    ) == (
        "# 背景说明\n本轮之前的对话由另一个不同的工作流处理，本轮按新的安排执行。\n"
        "如需了解本轮之前的完整对话历史，可调用 GET http://h/api/sessions/cs_x/messages"
        "（分页查询本会话的历史消息）。"
    )


def test_sugared_single_prompt_layout() -> None:
    """糖化 single 桥接 prompt：用户输入 + 上一轮任务的结果 + 背景说明（无 config 段）。"""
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
    """编排入口桥接：桥接段插在「用户输入」之后、「上一步骤输出 / 额外补充」之前。"""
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


# ---- 多来源第二段（编排汇聚 T1） ----


def test_multi_source_upstream_section() -> None:
    """到达来源大于 1：第二段标题「上游步骤输出」，按到达顺序每来源一个
    ## <步骤名> 小节（与第三段多 key 排版一致）。"""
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
    # 到达顺序即小节顺序
    assert prompt.index("## research") < prompt.index("## draft")


def test_single_source_keeps_legacy_format() -> None:
    """来源等于 1：保持现状格式（标题「上一步骤输出」+ 全文，无小节），
    与存量模板字节级一致；「上游步骤输出」标题不出现。"""
    legacy = render_step_prompt(
        user_input=USER_INPUT, config=CONFIG, previous_output="上一步的输出全文"
    )
    assert "# 上一步骤输出\n上一步的输出全文" in legacy
    assert "上游步骤输出" not in legacy
    assert "## " not in legacy.split("# 额外补充的信息")[0].split("# 上一步骤输出", 1)[1]

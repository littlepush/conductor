"""四段式提示词拼接器与 formatter 提示词生成（设计文档 §4.1 / §4.4.3）。

纯函数集合，不做任何 IO：
- render_step_prompt：固定四段拼接（用户输入 + 上一步骤输出 + 额外补充的
  信息 + 你要做的事情），两段各自有省略规则，拼接结果超过 1 MiB 抛
  PromptAssemblyError（error_code=prompt_assembly_error）；
- render_formatter_prompt：formatter（格式化执行）的提示词，由「待格式化的
  原始内容 + 格式化要求 + 你要做的事情」三段组成；
- describe_format_schema：format 声明 → 结构说明文本（逐类型生成规则）。

用法示例：
    prompt = render_step_prompt(
        user_input="把登录页改一下",
        config="请审查上一条方案",
        previous_output="方案全文……",
        extra_inputs=[("plan", "方案正文……")],
    )
"""

from __future__ import annotations

from typing import Any

# 拼接结果的整体长度上限：1 MiB（§4.1 长度保护，超限即失败不截断）
MAX_PROMPT_BYTES = 1024 * 1024

PROMPT_ASSEMBLY_ERROR = "prompt_assembly_error"

# 固定段标题（§4.1 权威格式，templates.md 保存原文）
HEADING_USER_INPUT = "# 用户输入"
HEADING_PREVIOUS_OUTPUT = "# 上一步骤输出"
# 多来源第二段的标题（到达来源大于 1 时启用；单来源保持上面的现状标题）
HEADING_UPSTREAM_OUTPUTS = "# 上游步骤输出"
HEADING_EXTRA_INPUTS = "# 额外补充的信息"
HEADING_TASK = "# 你要做的事情"

# formatter 提示词的固定段标题与固定指令行（§4.4.3 权威原文）
HEADING_RAW_CONTENT = "# 待格式化的原始内容"
HEADING_FORMAT_REQUIREMENT = "# 格式化要求"
FORMATTER_TASK_INTRO = "请把「待格式化的原始内容」整理为「格式化要求」所描述的结果。"
FORMATTER_TASK_CLOSING = (
    "你的输出必须且只能以一个 ```json 围栏代码块结尾，"
    "块内为符合要求的结果本身（不包裹解释文字、不使用变量名）。"
)


class PromptAssemblyError(Exception):
    """提示词拼接失败（当前只有超限一种；error_code 固定 prompt_assembly_error）。"""

    error_code = PROMPT_ASSEMBLY_ERROR

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def _join_sections(sections: list[str]) -> str:
    """段与段之间空一行拼接。"""
    return "\n\n".join(sections)


def ensure_prompt_size(prompt: str) -> None:
    """完整 prompt（含契约追加文本）的 1 MiB 长度检查（§4.1 长度保护）。

    超限抛 PromptAssemblyError（不做截断）。契约追加文本由调用方在
    append_contract 之后纳入本检查。
    """
    size = len(prompt.encode("utf-8"))
    if size > MAX_PROMPT_BYTES:
        raise PromptAssemblyError(
            f"提示词拼接结果超限：总体积 {size} 字节，超过上限 {MAX_PROMPT_BYTES} 字节"
        )


def _check_size(sections: list[tuple[str, str]]) -> str:
    """超 1 MiB 即失败（不做截断；utf-8 字节数计）。

    sections 为 (段名, 已含标题的段文本) 列表；超限时定位说明是哪一段：
    某一段自身超限 → 报该段名与体积；否则报整体超限与最大段的段名、体积。
    """
    prompt = _join_sections([text for _, text in sections])
    size = len(prompt.encode("utf-8"))
    if size <= MAX_PROMPT_BYTES:
        return prompt
    sizes = [(name, len(text.encode("utf-8"))) for name, text in sections]
    biggest_name, biggest_size = max(sizes, key=lambda item: item[1])
    oversize = [(name, size_) for name, size_ in sizes if size_ > MAX_PROMPT_BYTES]
    if oversize:
        detail = "；".join(f"段「{name}」体积 {size_} 字节" for name, size_ in oversize)
    else:
        detail = f"最大段为「{biggest_name}」（{biggest_size} 字节）"
    raise PromptAssemblyError(
        f"提示词拼接结果超限：总体积 {size} 字节，超过上限 {MAX_PROMPT_BYTES} 字节（{detail}）"
    )


# turn 级桥接的背景说明权威原文（§4.11.3，C6；{history_url} 为会话历史查询端点）
BRIDGE_NOTE_LINES = (
    "本轮之前的对话由另一个不同的工作流处理，本轮按新的安排执行。",
    "如需了解本轮之前的完整对话历史，可调用 GET {history_url}（分页查询本会话的历史消息）。",
)
HEADING_PREV_TURN_RESULT = "# 上一轮任务的结果"
HEADING_BRIDGE_NOTE = "# 背景说明"


def render_bridge_sections(*, prev_response: str | None, history_url: str) -> str:
    """编排切换桥接段（§4.11.3，插在「用户输入」段之后）。

    - prev_response 非空：「上一轮任务的结果」段（上一 turn 的 final
      response 全文）+「背景说明」段；
    - prev_response 为空（失败 / 中断终态）：结果段整段省略，仅背景说明。
    """
    note = "\n".join(line.replace("{history_url}", history_url) for line in BRIDGE_NOTE_LINES)
    if prev_response:
        return f"{HEADING_PREV_TURN_RESULT}\n{prev_response}\n\n{HEADING_BRIDGE_NOTE}\n{note}"
    return f"{HEADING_BRIDGE_NOTE}\n{note}"


def render_sugared_single_prompt(
    *, user_input: str, prev_response: str | None, history_url: str
) -> str:
    """糖化 single 的桥接 prompt（§4.11.3：用户输入 + 上一轮任务的结果 +
    背景说明；糖化 single 无 config 段）。超过 1 MiB 抛 PromptAssemblyError。"""
    sections = [f"{HEADING_USER_INPUT}\n{user_input}"]
    if prev_response:
        sections.append(f"{HEADING_PREV_TURN_RESULT}\n{prev_response}")
    note = "\n".join(line.replace("{history_url}", history_url) for line in BRIDGE_NOTE_LINES)
    sections.append(f"{HEADING_BRIDGE_NOTE}\n{note}")
    return _join_sections(sections)


def annotate_same_names(
    sources: list[tuple[str, str]],
) -> list[tuple[str, str]]:
    """同名来源小节标题带迭代号（T2 分流，§4.2.3 跨轮合并渲染）。

    仅同名时追加：某个来源步骤名出现多次时，第 2 次及以后的小节标题变为
    `<名>（第 N 次）`（N 为该名的出现序号）；只出现一次的来源保持原名。
    """
    counts: dict[str, int] = {}
    for name, _ in sources:
        counts[name] = counts.get(name, 0) + 1
    seen: dict[str, int] = {}
    result: list[tuple[str, str]] = []
    for name, content in sources:
        if counts[name] > 1:
            seen[name] = seen.get(name, 0) + 1
            if seen[name] > 1:
                name = f"{name}（第 {seen[name]} 次）"
        result.append((name, content))
    return result


def render_step_prompt(
    *,
    user_input: str,
    config: str,
    previous_output: str | None = None,
    upstream_sources: list[tuple[str, str]] | None = None,
    extra_inputs: list[tuple[str, str]] | None = None,
    bridge_text: str | None = None,
) -> str:
    """四段式拼接一个步骤执行的完整 prompt（§4.1）。

    - user_input：本次 turn 的用户输入全文（每步骤恒定携带）；
    - bridge_text：编排切换桥接段（§4.11.3，C6；仅入口步骤且编排标识变化
      时由调用方提供，插在「用户输入」段之后；None = 不桥接）；
    - previous_output：触发本次转移的来源 job 的最终消息全文；None 时整段省略
      （入口步骤没有来源 job）。单来源现状格式（无小节），与存量模板字节级一致；
    - upstream_sources：多到达来源列表（(来源步骤名, 输出全文)，按到达顺序）。
      长度大于 1 时第二段改用「上游步骤输出」标题、每个来源一个
      `## <步骤名>` 小节（与第三段多 key 排版一致）；长度恰为 1 时不走多来源
      格式，调用方应转走 previous_output（单来源现状格式）。单来源场景一律走
      previous_output，不要与 upstream_sources 同时给；两者同时给且列表长度
      大于 1 时以多来源为准；
    - extra_inputs：(key, content) 列表，按声明顺序渲染为 `## <key>` 小节、
      content 全文；空列表 / None 时整段省略；
    - config：步骤指令原文（最后一段，贴近结尾利于遵照执行）。
    超过 1 MiB 抛 PromptAssemblyError。
    """
    sections: list[tuple[str, str]] = [("用户输入", f"{HEADING_USER_INPUT}\n{user_input}")]
    if bridge_text:
        sections.append(("编排切换桥接", bridge_text))
    if upstream_sources is not None and upstream_sources:
        if len(upstream_sources) == 1:
            # 加固（T2-2 补充登记 B）：来源恰为 1 时按单来源现状格式渲染，
            # 不静默丢段（调用方通常已转走 previous_output，这里补全渲染）
            sections.append(
                ("上一步骤输出", f"{HEADING_PREVIOUS_OUTPUT}\n{upstream_sources[0][1]}")
            )
        else:
            parts = [f"## {name}\n{content}" for name, content in upstream_sources]
            sections.append(("上游步骤输出", f"{HEADING_UPSTREAM_OUTPUTS}\n" + "\n\n".join(parts)))
    elif previous_output is not None:
        sections.append(("上一步骤输出", f"{HEADING_PREVIOUS_OUTPUT}\n{previous_output}"))
    if extra_inputs:
        parts = [f"## {key}\n{content}" for key, content in extra_inputs]
        sections.append(("额外补充的信息", f"{HEADING_EXTRA_INPUTS}\n" + "\n\n".join(parts)))
    sections.append(("你要做的事情", f"{HEADING_TASK}\n{config}"))
    return _check_size(sections)


def describe_format_schema(format_spec: dict[str, Any]) -> str:
    """format 声明 → 结构说明文本（§4.4.3 逐类型生成规则）。

    调用方应先经 templates.validate_template 校验声明合法性。
    """
    ftype = format_spec.get("type")
    if ftype == "number":
        text = "一个数字"
        bounds = []
        if format_spec.get("min") is not None:
            bounds.append(f"≥ {format_spec['min']}")
        if format_spec.get("max") is not None:
            bounds.append(f"≤ {format_spec['max']}")
        return f"{text}（{' / '.join(bounds)}）" if bounds else text
    if ftype == "boolean":
        return "一个布尔值：true 或 false"
    if ftype == "enum":
        values = format_spec.get("values", [])
        return "以下枚举值之一：" + "、".join(str(v) for v in values)
    if ftype == "string":
        if format_spec.get("max_length") is not None:
            return f"一个字符串（最长 {format_spec['max_length']} 个字符）"
        return "一个字符串"
    if ftype == "list":
        items = format_spec.get("items", {})
        text = f"一个 JSON 数组，元素为 {describe_format_schema(items)}"
        bounds = []
        if format_spec.get("min_items") is not None:
            bounds.append(f"≥ {format_spec['min_items']} 项")
        if format_spec.get("max_items") is not None:
            bounds.append(f"≤ {format_spec['max_items']} 项")
        return f"{text}（{' / '.join(bounds)}）" if bounds else text
    # 校验过的声明不会走到这里；作为保护返回类型名，保证函数总返回字符串
    return f"类型 {ftype!r} 的结果"


def render_formatter_prompt(
    *,
    response_text: str,
    format_spec: dict[str, Any],
) -> str:
    """formatter（格式化执行）的提示词（§4.4.3 权威原文）。

    - response_text：该次 step 执行的 response 全文；
    - format_spec：format 声明（其中可选的 instruction 为模板作者的补充指令，
      声明为空 / 缺省时该行整行省略）。
    超过 1 MiB 抛 PromptAssemblyError。
    """
    instruction = format_spec.get("instruction") or ""
    task_lines = [FORMATTER_TASK_INTRO]
    if instruction.strip():
        task_lines.append(instruction)
    task_lines.append(FORMATTER_TASK_CLOSING)
    sections = [
        ("待格式化的原始内容", f"{HEADING_RAW_CONTENT}\n{response_text}"),
        ("格式化要求", f"{HEADING_FORMAT_REQUIREMENT}\n{describe_format_schema(format_spec)}"),
        (
            "你要做的事情",
            f"{HEADING_TASK}\n" + "\n".join(task_lines),
        ),
    ]
    return _check_size(sections)

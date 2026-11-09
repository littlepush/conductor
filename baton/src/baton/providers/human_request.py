"""agent 发起的人工请求：归一形态、决定处理与应答翻译。

agent 运行中会反向发起需要人应答才能继续的请求。本模块固定三件事：

1. 各 provider 会发出的人工请求方法与载荷归一（协议文档
   report-protocol-v1.md §7.1 是权威源）；
2. server 下发的决定命令（human_request_resolve）到应答动作的对应关系；
3. 把决定翻译回该 provider 的应答格式。

baton 收到人工请求后一律挂起（不应答 agent）并上报 human_request 事件，
等 server 的决定命令到了再应答——模板属性不传给 baton，决定点集中在 server。
"""

from __future__ import annotations

import asyncio
import itertools
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

# ---- 人工请求的两种类别（协议文档 §4.2 的 kind 字段）----

KIND_PERMISSION = "permission"
KIND_QUESTION = "question"

# ---- 各 provider 的人工请求方法（协议文档 §7.1.1）----

# ACP：授权类与提问类共用同一个方法，靠 toolCall.title 区分
ACP_REQUEST_PERMISSION = "session/request_permission"
# ACP 提问类的判定依据：toolCall.title 等于这个值（实测：kimi 提问时是它）
# 注意：这个判断只适用于 session/request_permission；表单形态的提问请求
# （elicitation/create）不带 toolCall.title，一律按提问类处理。
ACP_QUESTION_TITLE = "AskUserQuestion"
# ACP：表单形态的提问请求（opencode 从 v2.0.22 起用它发提问）
ACP_ELICITATION_CREATE = "elicitation/create"
# ACP：opencode 配了 permission.question=ask 时会多发一条授权请求，
# 它的 toolCall.title 是 "question"——那条只是要放行提问工具，不是提问本身
ACP_OPENCODE_QUESTION_TITLE = "question"

# zcode：提问类与授权类各一个方法
ZCODE_REQUEST_USER_INPUT = "interaction/requestUserInput"
ZCODE_REQUEST_PERMISSION = "interaction/requestPermission"

# zcode 模式切换审批请求的固定提示文案（interaction/requestUserInput 的 prompt
# 字段）：zcode 调用 ExitPlanMode 工具（plan 模式切换到执行模式前的计划审批）
# 时发出，选项只有 Approve 一项，拒绝的唯一通路是 decline 应答。文案真机实测
# 于 zcode 3.15.x 与 3.17.x（归一后成为 human_request 事件的 title）；zcode 与
# AskUserQuestion 共用「Tool {工具名} requires user interaction」这一格式，所以
# 用本常量做精确匹配不会命中真实的用户提问。zcode 升级改文案时改这一处即可，
# 识别失效的行为是退回挂起上报（现状），不会错误拒绝。
ZCODE_MODE_SWITCH_PROMPT = "Tool ExitPlanMode requires user interaction"


def is_zcode_mode_switch_request(params: dict) -> bool:
    """是否命中 zcode 模式切换审批请求（--decline-mode-switch 的识别条件）。

    判据：interaction/requestUserInput 的 params.prompt 精确等于固定文案
    （ZCODE_MODE_SWITCH_PROMPT）。AskUserQuestion 的 prompt 是另一条文案，
    授权类走 interaction/requestPermission 不经过本判定。
    """
    return str(params.get("prompt") or "") == ZCODE_MODE_SWITCH_PROMPT


# ---- 应答 agent 用的专用错误码（协议文档 §7.1.4）----

# 「本环境不允许等待人工，请结束本轮并把问题写进最终回复」
ERR_HUMAN_REQUEST_TERMINATED = -32001
TERMINATED_MESSAGE = "本环境不允许等待人工，请结束本轮并把问题写进最终回复"

# 决定内容无法翻译成该 provider 的应答格式时用的错误码（JSON-RPC 标准码：参数非法）
ERR_INVALID_ANSWER = -32602

# 关闭动作的标记值（不是 server 下发的决定）：agent 在决定到达前自行结束了
# 该请求（如旧版 zcode 对 AskUserQuestion 的内置计时器到点自动作答并继续
# 执行，协议文档 §7.1.5「agent 自行收尾」的轮次中途形态）。等待方收到它后
# 按拒绝形态干净退出——agent 对该请求的任何写回都早已丢弃，应答形态无语义。
DECISION_CLOSED = "closed"


def is_free_text_decision(decision: HumanRequestDecision) -> bool:
    """自由文本应答（协议文档 §7.1.3 的放行形态）：answer 且不带选项、只带文本。

    zcode 单问题把 text 装进 content.answer 直达；ACP 表单带自由填写字段时
    自动填入；其余形态走接续（拒绝 + 同连接补发 prompt，§7.1.7）。它不登记
    进 §7.1.6 的决定复用——同 decline 的理由：agent 再问同一个问题应当重新
    问用户，不能拿旧文本自动重答。
    """
    return (
        decision.action == "answer" and not decision.choice.strip() and bool(decision.text.strip())
    )


class HumanRequestTerminated(Exception):
    """不允许等待人工：以专用错误码应答 agent，让它结束本轮。

    语义与错误码见协议文档 §7.1.4（取值 -32001）。
    """

    def __init__(self, message: str = TERMINATED_MESSAGE) -> None:
        self.code = ERR_HUMAN_REQUEST_TERMINATED
        self.message = message
        super().__init__(message)


class HumanRequestAnswerInvalid(Exception):
    """决定内容无法翻译成该 provider 的应答格式（例如选项对不上）。

    以 JSON-RPC 标准错误码 -32602 应答 agent，agent 走自己的失败路径。
    """


@dataclass(frozen=True)
class FormFields:
    """表单字段的信息（ACP elicitation/create 用）。

    field 是答案要填进的字段名（如 "q0"）；custom_field 是自由填写用的字段名
    （如 "q0_custom"，没有则为空串）；multi 为 True 表示该字段的答案是数组。
    """

    field: str
    custom_field: str = ""
    multi: bool = False


@dataclass(frozen=True)
class RequestQuestion:
    """多问题请求里的单个问题。

    header 是问题的小标题，question 是问题正文，options 是该问题自己的
    选项文字。zcode 回答多问题请求时按「问题正文 → 选中选项」映射应答
    （§7.1.3），question 同时是应答键——正文为空的条目进不了 questions
    （键会撞在一起，回不了答案），只并进旧的单问题呈现字段。
    field / custom_field / multi 只供 ACP 表单按字段写回答案，不上报。
    """

    header: str
    question: str
    options: tuple[str, ...] = ()
    field: str = ""
    custom_field: str = ""
    multi: bool = False

    def to_payload(self) -> dict:
        """human_request 事件 data.questions[] 的条目（协议文档 §4.2）。"""
        return {"header": self.header, "question": self.question, "options": list(self.options)}


@dataclass(frozen=True)
class HumanRequest:
    """归一后的人工请求：human_request 事件的 data 由此生成。

    options 是给用户看的选项文字（按出现顺序）；raw_options 是同一顺序下的
    provider 原始选项条目——回选时要用它（如 ACP 的 optionId、zcode 的 response）。
    form 只在表单形态的请求（ACP elicitation/create）里有值，其余为 None。
    tool_call_id 是 provider 的底层请求标识（ACP 的 toolCallId）；zcode 没有
    这个概念，取 None——去重时改走文本键（§7.1.6 的替代键）。subagent 是
    子代理归属（envelope 的 subagent 字段，决策 17）：只有能从请求载荷里
    翻译出该信号的通道才有值（opencode 实测可用），取不到如实为 None。
    questions 只在 provider 一次请求带多个问题时非空（zcode 的 questions[]、
    ACP 表单的多个问题字段）：每问自带标题、正文与选项，客户端按组呈现、
    逐问应答（answers）。旧的单问题字段（title / description / options）
    照常填充（多问题时 options 是逐问铺平的并集），老消费方不认识
    questions 也能照旧工作。
    """

    request_id: str
    kind: str
    title: str
    description: str
    options: tuple[str, ...] = ()
    raw_options: tuple[dict, ...] = ()
    form: FormFields | None = None
    tool_call_id: str | None = None
    subagent: str | None = None
    questions: tuple[RequestQuestion, ...] = ()

    def to_payload(self) -> dict:
        """human_request 事件的 data（协议文档 §4.2 的载荷形态）。"""
        data = {
            "request_id": self.request_id,
            "kind": self.kind,
            "title": self.title,
            "description": self.description,
            "options": list(self.options),
            "tool_call_id": self.tool_call_id,
        }
        if self.questions:
            data["questions"] = [question.to_payload() for question in self.questions]
        return data

    def find_option(self, choice: str, field: str = "") -> dict | None:
        """按选项文字找到原始选项条目；传 field 时只找该表单字段的选项。"""
        for index, label in enumerate(self.options):
            if label != choice or index >= len(self.raw_options):
                continue
            option = self.raw_options[index]
            if field and option.get("field") != field:
                continue
            return option
        return None


@dataclass(frozen=True)
class HumanRequestDecision:
    """server 下发的决定（human_request_resolve 命令的内容）。

    action 有三个取值：
    - "terminate"：终止本轮（以专用错误码 -32001 应答 agent）；
    - "answer"：给出答案让 agent 继续。单问题请求用 choice（选中的选项
      文字）+ text（补充说明）；多问题请求用 answers（逐问的选项文字，
      顺序与请求的 questions 一致，每问必答）；
    - "decline"：拒绝该请求（不给答案，按各 provider 的拒绝形态应答 agent），
      choice / text / answers 恒空——三个拒绝形态都没有自由文本字段，带内容的
      decline 在 server 侧就该拦下（podium api.md）。
    """

    action: str
    choice: str = ""
    text: str = ""
    answers: tuple[str, ...] = ()


# ---- ACP 的归一与应答翻译（协议文档 §7.1.2 / §7.1.3）----


def normalize_acp_request(params: dict, request_id: str) -> HumanRequest:
    """ACP session/request_permission → 归一形态。

    授权类与提问类共用同一个方法，靠 toolCall.title 区分：等于
    "AskUserQuestion" 是提问类，其余是授权类（实测：kimi 提问时是它）。
    这个判断只适用于本方法——表单形态的提问请求（elicitation/create）不带
    toolCall.title，一律按提问类处理。
    """
    tool_call = params.get("toolCall")
    tool_call = tool_call if isinstance(tool_call, dict) else {}
    title = str(tool_call.get("title") or "")
    kind = KIND_QUESTION if title == ACP_QUESTION_TITLE else KIND_PERMISSION
    raw_options = tuple(
        option for option in (params.get("options") or []) if isinstance(option, dict)
    )
    labels = tuple(str(option.get("name") or "") for option in raw_options)
    return HumanRequest(
        request_id=request_id,
        kind=kind,
        title=title,
        description=_acp_description(tool_call),
        options=labels,
        raw_options=raw_options,
        tool_call_id=_acp_tool_call_id(tool_call),
    )


def translate_acp_answer(request: HumanRequest, decision: HumanRequestDecision) -> dict:
    """决定 → ACP 应答格式：选中选项的 optionId（协议文档 §7.1.3）。

    ACP 的应答格式只有「选中某个选项」一种，没有自由文本字段——决定里的
    text 送不到 agent（协议文档 §7.1.3 已固定该形态）。
    """
    option = request.find_option(decision.choice)
    if option is None:
        raise HumanRequestAnswerInvalid(f"选项不在该请求的可选范围内：{decision.choice}")
    option_id = option.get("optionId")
    if not isinstance(option_id, str) or not option_id:
        raise HumanRequestAnswerInvalid(f"选项缺少 optionId，无法回选：{decision.choice}")
    return {"outcome": {"outcome": "selected", "optionId": option_id}}


def _acp_description(tool_call: dict) -> str:
    """问题正文：toolCall.content 里的文本；取不到时用 title + rawInput。"""
    text = _content_text(tool_call.get("content"))
    if text:
        return text
    title = str(tool_call.get("title") or "")
    raw_input = tool_call.get("rawInput")
    if isinstance(raw_input, dict) and raw_input:
        rendered = json.dumps(raw_input, ensure_ascii=False, sort_keys=True)
        return f"{title}\n{rendered}" if title else rendered
    return title


def _acp_tool_call_id(source: dict) -> str | None:
    """底层请求标识（toolCallId）：表单形态在 params 顶层，权限形态在 toolCall 里。

    两种形态带的是同一个值——实测（kimi 2.1.1）：kimi 退回老路时，
    elicitation/create 与 session/request_permission 用的是同一个 toolCallId，
    据此把两次请求认成同一个问题（协议文档 §7.1 的去重规则）。
    """
    for holder in (source, source.get("toolCall")):
        if isinstance(holder, dict):
            value = holder.get("toolCallId")
            if isinstance(value, str) and value:
                return value
    return None


# ---- ACP 表单形态的归一与应答翻译（elicitation/create）----


def normalize_acp_elicitation(params: dict, request_id: str) -> HumanRequest:
    """ACP elicitation/create（表单形态）→ 归一形态（协议文档 §7.1.2）。

    表单形态与选项列表形态完全不同：问题与可选值都在 requestedSchema 里——
    properties 的每个字段是一个问题（字段名形如 q0、q1…），字段里的 oneOf 或
    enum 是这个问题的可选值；同名前缀加 _custom 后缀的字段是同一个问题的自由
    填写入口。

    每个非自由填写字段都保留下来。多问题时上报 questions，回答按字段名逐问
    写回；单问题仍只用旧的 title / description / options 字段。自由填写字段的
    标题作为对应问题的最后一个选项。
    """
    schema = params.get("requestedSchema")
    schema = schema if isinstance(schema, dict) else {}
    properties = schema.get("properties")
    properties = properties if isinstance(properties, dict) else {}
    fields = _form_fields(properties)
    message = str(params.get("message") or "")
    message_lines = message.splitlines()

    options: list[str] = []
    raw_options: list[dict] = []
    grouped: list[RequestQuestion] = []
    first_custom_field = ""
    first_multi = False
    for index, (field_name, spec) in enumerate(fields):
        field_options, field_raw_options, multi = _form_field_options(spec, field_name)
        custom_field = ""
        custom_spec = properties.get(f"{field_name}_custom")
        if isinstance(custom_spec, dict):
            custom_title = str(custom_spec.get("title") or "")
            if custom_title:
                custom_field = f"{field_name}_custom"
                field_options.append(custom_title)
                field_raw_options.append(
                    {
                        "const": custom_title,
                        "title": custom_title,
                        "description": str(custom_spec.get("description") or ""),
                        "field": custom_field,
                    }
                )

        header = str(spec.get("title") or "") or field_name
        text = str(spec.get("description") or "")
        if not text:
            if len(fields) > 1 and len(message_lines) == len(fields):
                text = message_lines[index]
            else:
                text = message
        grouped.append(
            RequestQuestion(
                header=header,
                question=text,
                options=tuple(field_options),
                field=field_name,
                custom_field=custom_field,
                multi=multi,
            )
        )
        options.extend(field_options)
        raw_options.extend(field_raw_options)
        if index == 0:
            first_custom_field = custom_field
            first_multi = multi

    first_field = fields[0][0] if fields else ""
    title = grouped[0].header if grouped else ""
    description = "\n\n".join(question.question for question in grouped) if grouped else message
    return HumanRequest(
        request_id=request_id,
        kind=KIND_QUESTION,
        title=title,
        description=description,
        options=tuple(options),
        raw_options=tuple(raw_options),
        form=FormFields(field=first_field, custom_field=first_custom_field, multi=first_multi),
        tool_call_id=_acp_tool_call_id(params),
        questions=tuple(grouped) if len(grouped) > 1 else (),
    )


def translate_acp_elicitation_answer(request: HumanRequest, decision: HumanRequestDecision) -> dict:
    """决定 → ACP elicitation/create 的应答：{"action": "accept", "content": {…}}。

    content 的键名就是 requestedSchema 里的字段名（q0、q1…），值要符合那个字段
    的类型：多选字段（type 为 array）的值是数组，其余是字符串。多问题请求用
    answers 逐问作答，每一问只能选自己的选项。单问题选了自由填写字段时，content
    填自由文本——opencode 以自由文本代替所选选项（实测：两个都填时模型看到的是
    自由文本）。
    """
    form = request.form
    if form is None or not form.field:
        raise HumanRequestAnswerInvalid("该请求不是表单形态，无法按字段应答")
    if request.questions and (len(request.questions) > 1 or decision.answers):
        if decision.text:
            raise HumanRequestAnswerInvalid("多问题应答不支持整体补充说明（text）")
        if len(decision.answers) != len(request.questions):
            raise HumanRequestAnswerInvalid(
                f"答案数量与问题数量不一致：{len(decision.answers)} != {len(request.questions)}"
            )
        content: dict[str, object] = {}
        for question, chosen in zip(request.questions, decision.answers, strict=True):
            option = request.find_option(chosen, field=question.field)
            if option is None and question.custom_field:
                option = request.find_option(chosen, field=question.custom_field)
            if chosen not in question.options or option is None:
                raise HumanRequestAnswerInvalid(
                    f"选项不在问题「{question.question}」的可选范围内：{chosen}"
                )
            field = str(option.get("field") or "")
            if not field:
                raise HumanRequestAnswerInvalid("选项缺少字段信息，无法按字段应答")
            if field == question.custom_field:
                raise HumanRequestAnswerInvalid("多问题应答不支持逐问自由填写，请改用选项作答")
            content[field] = [chosen] if question.multi else chosen
        return {"action": "accept", "content": content}

    option = request.find_option(decision.choice)
    if option is None:
        raise HumanRequestAnswerInvalid(f"选项不在该请求的可选范围内：{decision.choice}")
    field = str(option.get("field") or "")
    if not field:
        raise HumanRequestAnswerInvalid("选项缺少字段信息，无法按字段应答")
    if field == form.custom_field:
        if not decision.text:
            raise HumanRequestAnswerInvalid("选了自由填写，但没给出自由文本")
        return {"action": "accept", "content": {field: decision.text}}
    value: object = decision.choice
    if form.multi:
        value = [decision.choice]
    return {"action": "accept", "content": {field: value}}


def acp_free_text_direct(request: HumanRequest, text: str) -> dict | None:
    """ACP 自由文本应答的直接翻译：单问题表单带自由填写字段时把 text 填进去。

    返回 None 表示该请求形态无法携带自由文本（多问题表单、表单没有 *_custom
    字段、或不是表单形态）——调用方走接续（协议文档 §7.1.7：拒绝形态应答 +
    同连接补发 prompt），不强行塞值：kimi 的反向映射只认逐字等于选项 label
    的值，自由文本填进选项字段会被它防御性丢弃、等同用户放弃（2.4.1 包体反查）。
    """
    form = request.form
    if request.questions or form is None or not form.custom_field:
        return None
    return {"action": "accept", "content": {form.custom_field: text}}


def is_opencode_question_permission(params: dict) -> bool:
    """判断是不是 opencode 的提问授权请求（session/request_permission）。

    opencode 配了 permission.question=ask 时会先发一条授权请求来要「提问工具的
    放行许可」——它的 toolCall.title 是 "question"，载荷里带着完整的问题原文，
    但它不是提问请求本身（真正的问题走 elicitation/create）。
    """
    tool_call = params.get("toolCall")
    tool_call = tool_call if isinstance(tool_call, dict) else {}
    return str(tool_call.get("title") or "") == ACP_OPENCODE_QUESTION_TITLE


def acp_allow_once_outcome(params: dict) -> dict:
    """自动放行的应答：选中「只这一次」那个选项（allow_once）。

    绝不回 allow_always——自动放行只放这一次（协议文档 §7.1.3）。
    """
    for option in params.get("options") or []:
        if isinstance(option, dict) and option.get("kind") == "allow_once":
            option_id = option.get("optionId")
            if isinstance(option_id, str) and option_id:
                return {"outcome": {"outcome": "selected", "optionId": option_id}}
    # 选项里没有 allow_once 时按 opencode 的固定取值放行（实测：opencode 的
    # optionId 就是 "once"）
    return {"outcome": {"outcome": "selected", "optionId": "once"}}


def _form_fields(properties: dict) -> list[tuple[str, dict]]:
    """按原顺序取出全部问题字段，跳过自由填写用的 *_custom 字段。

    字段顺序即问题顺序（q0、q1…）；自由填写字段（q0_custom）是同一个问题的
    补充入口，不算独立问题。
    """
    return [
        (str(name), spec)
        for name, spec in properties.items()
        if isinstance(spec, dict) and not str(name).endswith("_custom")
    ]


def _form_field_options(spec: dict, field: str) -> tuple[list[str], list[dict], bool]:
    """表单字段的可选值：文字列表、原始条目列表、是否多选。

    可选值取 oneOf 里每一项的 const（没有 oneOf 时取 enum）；多选字段
    （type 为 array）的可选值在 items 里。
    """
    multi = spec.get("type") == "array"
    source = spec
    if multi:
        items = spec.get("items")
        source = items if isinstance(items, dict) else spec
    options: list[str] = []
    raw_options: list[dict] = []
    one_of = source.get("oneOf")
    if isinstance(one_of, list):
        for item in one_of:
            if isinstance(item, dict) and "const" in item:
                options.append(_option_text(item["const"]))
                raw_options.append({**item, "field": field})
    if not options:
        enum = source.get("enum")
        if isinstance(enum, list):
            for value in enum:
                options.append(_option_text(value))
                raw_options.append({"const": value, "field": field})
    return options, raw_options, multi


def _option_text(value: object) -> str:
    """选项文字：字符串原样；其他类型（多选字段的数组）用 JSON 文本。"""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _content_text(content: object) -> str:
    """内容块里的文本：兼容 ACP 的两种形态（直接 text / 嵌套 content.text）。"""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, dict):
        text = content.get("text")
        if isinstance(text, str):
            return text.strip()
        if "content" in content:
            return _content_text(content.get("content"))
        return ""
    if isinstance(content, list):
        parts = [_content_text(item) for item in content]
        return "\n".join(part for part in parts if part)
    return ""


# ---- zcode 的归一与应答翻译（协议文档 §7.1.2 / §7.1.3）----


def normalize_zcode_user_input(params: dict, request_id: str) -> HumanRequest:
    """zcode interaction/requestUserInput → 归一形态（提问类）。

    多问题：questions[] 每问一条（header / question / options），逐问保留
    进 questions（客户端按组呈现、逐问应答）；旧的单问题字段照常填充
    （description 是逐问正文拼接、options 是逐问选项铺平）——老消费方
    不认识 questions 时的退化呈现与合并前完全一致。正文为空的条目进
    不了 questions（zcode 多问题应答按问题正文做键，空正文没法回答案）。
    """
    questions = params.get("questions")
    questions = questions if isinstance(questions, list) else []
    header = ""
    texts: list[str] = []
    labels: list[str] = []
    raw_options: list[dict] = []
    grouped: list[RequestQuestion] = []
    for question in questions:
        if not isinstance(question, dict):
            continue
        if not header:
            header = str(question.get("header") or "")
        text = str(question.get("question") or "")
        question_labels: list[str] = []
        options = question.get("options")
        for option in options if isinstance(options, list) else []:
            if not isinstance(option, dict):
                continue
            label = str(option.get("label") or option.get("value") or "")
            labels.append(label)
            question_labels.append(label)
            raw_options.append(option)
        if text:
            texts.append(text)
            grouped.append(
                RequestQuestion(
                    header=str(question.get("header") or ""),
                    question=text,
                    options=tuple(question_labels),
                )
            )
    title = str(params.get("prompt") or "") or header
    return HumanRequest(
        request_id=request_id,
        kind=KIND_QUESTION,
        title=title,
        description="\n\n".join(texts),
        options=tuple(labels),
        raw_options=tuple(raw_options),
        questions=tuple(grouped),
    )


def normalize_zcode_permission(params: dict, request_id: str) -> HumanRequest:
    """zcode interaction/requestPermission → 归一形态（授权类）。

    该方法的载荷与选项形态取自 zcode 源码，真机未触发过（协议文档 §7.1.1
    标注为「源码推断」）。
    """
    raw_options = tuple(
        option for option in (params.get("options") or []) if isinstance(option, dict)
    )
    labels = tuple(str(option.get("name") or "") for option in raw_options)
    return HumanRequest(
        request_id=request_id,
        kind=KIND_PERMISSION,
        title=str(params.get("toolName") or ""),
        description=str(params.get("reason") or ""),
        options=labels,
        raw_options=raw_options,
    )


def translate_zcode_user_input_answer(
    request: HumanRequest, decision: HumanRequestDecision
) -> dict:
    """决定 → zcode 提问类应答。

    多问题请求（questions 非空且带逐问答案）：{"action": "accept",
    "content": {"answers": {问题正文: 选中选项, …}}}——zcode 按问题正文取
    每问的答案（裸的 content.answer 只在单问题请求生效，多问题时会被
    整个丢弃、工具以「requires user answers」失败，2026-11-05 实测）。

    单问题请求（或服务端只给了 choice）：{"action": "accept",
    "content": {"answer": …}}——该形态支持自由文本：选项文字与补充说明
    都放进 answer。
    """
    if request.questions and (len(request.questions) > 1 or decision.answers):
        if decision.text:
            raise HumanRequestAnswerInvalid(
                "多问题应答不支持整体补充说明（text）；补充意见请在服务端按问题给出"
            )
        if not decision.answers:
            raise HumanRequestAnswerInvalid("多问题请求必须逐问给答案（answers）")
        if len(decision.answers) != len(request.questions):
            raise HumanRequestAnswerInvalid(
                f"答案数量与问题数量不一致：{len(decision.answers)} != {len(request.questions)}"
            )
        answers: dict[str, str] = {}
        # 数量在上一段已校验相等；strict=False 只为过静态检查
        for question, chosen in zip(request.questions, decision.answers, strict=False):
            if chosen not in question.options:
                raise HumanRequestAnswerInvalid(
                    f"选项不在问题「{question.question}」的可选范围内：{chosen}"
                )
            answers[question.question] = chosen
        return {"action": "accept", "content": {"answers": answers}}
    answer = decision.choice
    if decision.text:
        answer = f"{answer}\n{decision.text}" if answer else decision.text
    if not answer:
        raise HumanRequestAnswerInvalid("回答内容为空，无法应答 agent")
    return {"action": "accept", "content": {"answer": answer}}


def translate_zcode_permission_answer(
    request: HumanRequest, decision: HumanRequestDecision
) -> dict:
    """决定 → zcode 授权类应答：选中选项自带的 response 对象原样回给 zcode。"""
    option = request.find_option(decision.choice)
    if option is None:
        raise HumanRequestAnswerInvalid(f"选项不在该请求的可选范围内：{decision.choice}")
    response = option.get("response")
    if not isinstance(response, dict):
        raise HumanRequestAnswerInvalid(f"选项缺少 response 对象，无法回传：{decision.choice}")
    return dict(response)


# ---- decline（拒绝）的应答翻译（协议文档 §7.1.3 的拒绝形态行）----
# 拒绝形态都不依赖请求内容，签名与应答翻译保持一致（吃请求、吐应答内容），
# 不支持拒绝的方法在这里直接抛 HumanRequestAnswerInvalid（-32602 应答 agent）。


def decline_zcode_user_input(request: HumanRequest) -> dict:
    """决定 decline → zcode 提问类应答：放弃（协议文档 §7.1.3 记载的形态）。

    zcode 对 ExitPlanMode / AskUserQuestion 只发一个选项时（如只有 Approve），
    拒绝就走这里——桌面客户端拒绝计划用的同一个形态。
    """
    return {"action": "decline"}


def decline_zcode_permission(request: HumanRequest) -> dict:
    """zcode 授权类不支持拒绝：协议文档 §7.1.3 没有该方法的拒绝形态。

    授权请求自带 deny 类选项，拒绝靠选项应答（answer 选中 deny 项）。
    """
    raise HumanRequestAnswerInvalid("zcode 的授权类请求不支持 decline，请用选项应答拒绝")


def decline_acp_elicitation(request: HumanRequest) -> dict:
    """决定 decline → ACP 表单提问应答：拒绝（ACP 规范定义，未真机验证）。"""
    return {"action": "decline"}


def decline_acp_permission(request: HumanRequest) -> dict:
    """决定 decline → ACP 授权 / 提问类（session/request_permission）应答：取消。

    ACP 规范定义的取消形态（协议文档 §7.1.3，未真机验证）。
    """
    return {"outcome": {"outcome": "cancelled"}}


# ---- 挂起中的请求的登记与决定下发（ACP 与 zcode 共用）----


@dataclass
class _PendingRequest:
    """一条挂起中的人工请求：等 server 的决定命令。"""

    request: HumanRequest
    future: asyncio.Future = field(default_factory=asyncio.Future)


class HumanRequestGate:
    """挂起中的人工请求的登记、上报与决定下发。

    一次人工请求的生命周期：登记（同时排队一条待上报的通知）→ 等决定命令 →
    决定到达后唤醒等待方 → 等待方按 provider 的格式应答 agent。

    waiting 为 False 时表示「没有 server 可询问」（probe 调试模式）：
    请求照样上报，但不挂起等待，直接以终止语义应答。

    同一底层请求被重复上报时的处理（协议文档 §7.1.6 的去重规则）：带
    tool_call_id 的请求键 = (session_id, tool_call_id)；没有 tool_call_id 的
    请求（zcode）改走文本键 = (session_id, kind, title, description)——键相同
    且已有终局决定时不再上报、不再问用户，直接复用那个决定。键相同但上一个
    请求还在等决定（未决期间的重试，真机 zcode 实测会在一两秒内重发同一
    问题）也不重复上报：两条请求共用同一个决定 Future，决定下来一起得到
    应答。记忆随进程存活（baton 每 turn 一个进程），不写入磁盘。
    """

    def __init__(self, *, waiting: bool = True) -> None:
        self._waiting = waiting
        self._pending: dict[str, _PendingRequest] = {}
        self._notices: asyncio.Queue[HumanRequest] = asyncio.Queue()
        self._seq = itertools.count(1)
        # 本轮的 session id（去重的键要用它）：baton 每 turn 一个进程，
        # 同一进程内固定，prompt 开始时绑定一次。
        self._session_id = ""
        # 已有终局决定的键 → 决定（键见 _dedup_key）
        self._decided: dict[tuple[str, ...], HumanRequestDecision] = {}
        # 未决中的键 → 当前挂起的 Future（未决期间的重复请求共用它，见 register）
        self._pending_by_key: dict[tuple[str, ...], asyncio.Future] = {}

    @property
    def waiting(self) -> bool:
        """是否挂起等待 server 的决定命令。"""
        return self._waiting

    def bind_session(self, session_id: str) -> None:
        """绑定本轮的 session id（去重键里都有它，见 _dedup_key）。"""
        self._session_id = session_id

    def next_request_id(self) -> str:
        """进程内唯一标识（协议文档 §4.2 的 request_id 字段）。"""
        return f"hr_{next(self._seq)}"

    def take_notice(self) -> HumanRequest | None:
        """取一条待上报的人工请求通知（没有就返回 None）。

        会话的 prompt 循环用它把请求变成 `human_request` 事件。
        """
        if self._notices.empty():
            return None
        return self._notices.get_nowait()

    def report(self, request: HumanRequest) -> None:
        """排队一条待上报的人工请求通知（不挂起等待）。"""
        self._notices.put_nowait(request)

    def register(self, request: HumanRequest) -> asyncio.Future:
        """登记一条挂起中的请求，返回等待决定的 Future。

        同一键已有未决中的请求时（agent 未拿到决定就重发了同一个问题），
        不再排队第二条上报通知，直接复用那条请求的 Future——决定下来两条
        请求得到同一个应答，server 侧只看到一次提问、只记一次数。
        """
        key = self._dedup_key(request)
        shared = self._pending_by_key.get(key)
        if shared is not None and not shared.done():
            self._pending[request.request_id] = _PendingRequest(request=request, future=shared)
            return shared
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[request.request_id] = _PendingRequest(request=request, future=future)
        self._pending_by_key[key] = future
        self.report(request)
        return future

    def unregister(self, request_id: str) -> None:
        """请求已结束：从登记表里去掉。"""
        pending = self._pending.pop(request_id, None)
        if pending is None:
            return
        key = self._dedup_key(pending.request)
        still_shared = any(p.future is pending.future for p in self._pending.values())
        if self._pending_by_key.get(key) is pending.future and not still_shared:
            self._pending_by_key.pop(key, None)

    def _dedup_key(self, request: HumanRequest) -> tuple[str, ...]:
        """去重键（协议文档 §7.1.6）：带 tool_call_id 走标识键，否则走文本键。

        - 标识键 ("tool", session_id, tool_call_id)：ACP 类请求，底层请求
          标识是权威依据；
        - 文本键 ("text", session_id, kind, title, description)：没有
          tool_call_id 的请求（zcode）——zcode 的 tool_call_id 恒为 null，
          标识键永远不命中，被拒后退回老路重试时同一问题会被再问一次；
          问题文本相同就认成同一个问题。
        """
        if request.tool_call_id:
            return ("tool", self._session_id, request.tool_call_id)
        return ("text", self._session_id, request.kind, request.title, request.description)

    def reuse_decision(self, request: HumanRequest) -> HumanRequestDecision | None:
        """同一底层请求已有终局决定时，返回那个决定（没有则 None）。"""
        key = self._dedup_key(request)
        return self._decided.get(key)

    def remember_terminate(self, request: HumanRequest) -> None:
        """记下「以终止语义应答」这个终局决定（没有 server 可询问时用）。

        没有 server 可询问时（probe 模式）第一个请求直接以终止语义应答，
        agent 若因此退回老路再问一次，第二次复用同一个结论——不再上报第二次。
        """
        self._remember(request, HumanRequestDecision(action="terminate"))

    def resolve(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
        answers: object = None,
    ) -> bool:
        """执行 server 的决定命令。

        answers 是多问题请求的逐问答案（可选，列表元素取字符串，其余丢弃）。
        返回 True 表示找到了对应的挂起请求并已唤醒等待方；False 表示找不到
        （迟到的决定，幂等回绝——不回错误给 agent）。
        """
        if not isinstance(request_id, str):
            return False
        pending = self._pending.get(request_id)
        if pending is None or pending.future.done():
            return False
        grouped: tuple[str, ...] = ()
        if isinstance(answers, list):
            grouped = tuple(str(item) for item in answers if isinstance(item, str))
        decision = HumanRequestDecision(
            action=str(action) if isinstance(action, str) else "",
            choice=str(choice) if isinstance(choice, str) else "",
            text=str(text) if isinstance(text, str) else "",
            answers=grouped,
        )
        pending.future.set_result(decision)
        # 自由文本应答不登记复用（is_free_text_decision 的说明）：agent 再问
        # 同一个问题重新问用户；decline 同理不登记。
        if decision.action != "decline" and not is_free_text_decision(decision):
            self._remember(pending.request, decision)
        return True

    def close_self_resolved(self) -> HumanRequest | None:
        """agent 自行结束了最早的挂起提问：关闭它并返回该请求（没有则 None）。

        触发场景（协议文档 §7.1.5「agent 自行收尾」的轮次中途形态）：部分
        agent 对提问类反向请求有内置计时器，到点自动作答并继续执行——此时
        该请求对应的底层调用已被 agent 放弃，等待方不应再写回应答，服务端
        的等待也应当结束（baton 上报 human_request_closed 事件，server 撤掉
        等待态）。识别在 provider 的会话层（如 zcode 看到 AskUserQuestion
        工具调用到达终态），这里只负责关闭。

        只关 question 类请求：授权类（permission）没有「agent 自行作答」的
        语义，其终局只有 server 的决定。被关闭的请求不进 _decided（同
        decline 的理由：agent 自行作答后若换个方式再问同一个问题，应当重新
        走正常的挂起上报，不能复用这个关闭标记）。
        """
        for request_id, pending in list(self._pending.items()):
            if pending.request.kind != KIND_QUESTION or pending.future.done():
                continue
            pending.future.set_result(HumanRequestDecision(action=DECISION_CLOSED))
            self._pending.pop(request_id, None)
            key = self._dedup_key(pending.request)
            still_shared = any(p.future is pending.future for p in self._pending.values())
            if self._pending_by_key.get(key) is pending.future and not still_shared:
                self._pending_by_key.pop(key, None)
            return pending.request
        return None

    def _remember(self, request: HumanRequest, decision: HumanRequestDecision) -> None:
        """记下这个键的终局决定，供同一底层请求的重复请求复用。

        decline 故意不进来（见 resolve）：拒绝一个计划后 agent 改一版再提交，
        请求文本完全一样（ExitPlanMode 的 title / description 是固定文案，
        zcode 又只有文本去重键），登记 decline 会让之后的每次提交都被自动
        拒绝、永远拿不到批准。拒绝过一次后 agent 再发同一请求，应当重新
        问用户。未决期间的重复请求走 register 的共用 Future，不受影响。
        """
        self._decided[self._dedup_key(request)] = decision

    def release_all(self) -> None:
        """释放全部挂起中的请求（agent 自行收尾或连接断开时调用）。

        等待方收到取消——不再等人工，agent 那边也不需要应答了。
        """
        for pending in self._pending.values():
            if not pending.future.done():
                pending.future.cancel()
        self._pending.clear()
        self._pending_by_key.clear()


def replay_decision(
    request: HumanRequest,
    decision: HumanRequestDecision,
    translate: AnswerTranslator,
) -> dict:
    """复用同一底层请求的既有终局决定：直接产出给 agent 的应答。

    三种情形（协议文档 §7.1 的去重规则）：
    - 上次是终止 → 同样以专用错误码 -32001 应答，agent 接着收尾；
    - 上次是回答且那个选项仍在本次的选项里 → 原样重答该选项；
    - 上次是回答但那个选项已不在 → 以 -32001 应答，消息注明选项已变化
      （旧答案套不上新选项，继续等人工违背「不再问用户」的决定）。
      多问题的逐问答案（answers）同理：任何一问的选项对不上就以 -32001
      收尾（多问题决定的 choice 恒空，不走单问题的选项校验）。
    """
    if decision.action == "terminate":
        raise HumanRequestTerminated()
    if decision.action != "answer":
        raise HumanRequestAnswerInvalid(f"未知的决定动作：{decision.action}")
    if decision.answers:
        for question, chosen in zip(request.questions, decision.answers, strict=False):
            if chosen not in question.options:
                raise HumanRequestTerminated(
                    f"选项已变化，无法复用上次的逐问答案"
                    f"（问题「{question.question}」上次选的是「{chosen}」）；{TERMINATED_MESSAGE}"
                )
        return translate(request, decision)
    if decision.choice not in request.options:
        raise HumanRequestTerminated(
            f"选项已变化，无法复用上次的答案（上次选的是「{decision.choice}」）；{TERMINATED_MESSAGE}"
        )
    return translate(request, decision)


# 应答翻译函数的类型：吃归一请求与决定，吐该 provider 的应答内容
AnswerTranslator = Callable[[HumanRequest, HumanRequestDecision], dict[str, Any]]

# 拒绝翻译函数的类型：吃归一请求，吐该 provider 的拒绝应答内容
DeclineTranslator = Callable[[HumanRequest], dict[str, Any]]

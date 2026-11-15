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

# codex：提问类一个方法 + 授权类两个方法（命令执行 / 文件修改）。权限授权
# （item/permissions/requestApproval）的应答是权限 profile 形态（构造复杂且
# approvalPolicy=never 首期不触发），按终止语义处理，不在此登记。
CODEX_REQUEST_USER_INPUT = "item/tool/requestUserInput"
CODEX_REQUEST_COMMAND_APPROVAL = "item/commandExecution/requestApproval"
CODEX_REQUEST_FILE_CHANGE_APPROVAL = "item/fileChange/requestApproval"

# zcode 模式切换审批请求的固定提示文案（interaction/requestUserInput 的 prompt
# 字段）：zcode 调用 ExitPlanMode 工具（plan 模式切换到执行模式前的计划审批）
# 时发出，选项只有 Approve 一项，拒绝的唯一通路是 decline 应答。文案真机实测
# 于 zcode 3.15.x 与 3.17.x；zcode 与 AskUserQuestion 共用
# 「Tool {工具名} requires user interaction」这一格式，所以用本常量做精确匹配
# 不会命中真实的用户提问。zcode 升级改文案时改这一处即可，识别失效的行为是
# 退回挂起上报（现状），不会错误拒绝。
ZCODE_MODE_SWITCH_PROMPT = "Tool ExitPlanMode requires user interaction"


def is_zcode_mode_switch_request(params: dict) -> bool:
    """是否命中 zcode 模式切换审批请求（--decline-mode-switch 的识别条件）。

    判据：interaction/requestUserInput 的 params.prompt 精确等于固定文案
    （ZCODE_MODE_SWITCH_PROMPT）。AskUserQuestion 的 prompt 是另一条文案，
    授权类走 interaction/requestPermission 不经过本判定。
    """
    return str(params.get("prompt") or "") == ZCODE_MODE_SWITCH_PROMPT


# 模式切换审批的工具名（各通道同一字面量，单一出处）：下面 ACP 请求识别的
# toolCall.title，以及 normalizer 对工具帧的整体抑制（Issue #237：审批被
# 自动拒绝后该调用永远不会再有终态帧，帧上报出去就是一行永远 pending 的
# 调用），都用它做精确匹配。
MODE_SWITCH_TOOL_NAME = "ExitPlanMode"

# ACP 模式切换审批请求的 toolCall.title（session/request_permission 的
# toolCall 字段）：kimi 调用 ExitPlanMode 工具（plan 模式切换到执行模式前的
# 计划审批）时发出，真机实测于 kimi 2.4.x（现场 cs_01m7d8erpw4kke8snh9qg17bvx，
# Issue #220）；提问类的 title 是 "AskUserQuestion"、授权类是工具名（如
# "Bash"），精确匹配不会命中。agent 改工具名时识别失效，行为退回挂起上报
# （现状），不会错误拒绝。
ACP_MODE_SWITCH_TOOL_TITLE = MODE_SWITCH_TOOL_NAME


def is_acp_mode_switch_permission(params: dict) -> bool:
    """是否命中 ACP 模式切换审批请求（--decline-mode-switch 的识别条件）。

    判据：session/request_permission 的 params.toolCall.title 精确等于
    "ExitPlanMode"（ACP_MODE_SWITCH_TOOL_TITLE）。提问类（AskUserQuestion）
    与普通授权类（工具名）不命中；表单形态（elicitation/create）不带
    toolCall，不经过本判定。
    """
    tool_call = params.get("toolCall")
    tool_call = tool_call if isinstance(tool_call, dict) else {}
    return str(tool_call.get("title") or "") == ACP_MODE_SWITCH_TOOL_TITLE


# ---- 应答 agent 用的专用错误码（协议文档 §7.1.4）----

# 「本环境不允许等待人工，请结束本轮并把问题写进最终回复」
ERR_HUMAN_REQUEST_TERMINATED = -32001
TERMINATED_MESSAGE = (
    "waiting for a human is not allowed in this environment; "
    "end this turn and put the question in your final reply"
)

# 决定内容无法翻译成该 provider 的应答格式时用的错误码（JSON-RPC 标准码：参数非法）
ERR_INVALID_ANSWER = -32602

# 关闭动作的标记值（不是 server 下发的决定）：agent 在决定到达前自行结束了
# 该请求（如旧版 zcode 对 AskUserQuestion 的内置计时器到点自动作答并继续
# 执行，协议文档 §7.1.5「agent 自行收尾」的轮次中途形态）。等待方收到它后
# 按拒绝形态干净退出——agent 对该请求的任何写回都早已丢弃，应答形态无语义。
DECISION_CLOSED = "closed"

# decline 决定合成的自动回复文本（Issue #102）：decline 的语义是「用户拒绝
# 做选择，请 agent 用推荐答案继续」，不是取消提问——baton 把 decline 合成
# 成这条文本应答，走 answer 的既有翻译与送达路径（直达或接续）。
DECLINE_TEXT = "the user declined to choose; use the recommended answer"


def is_free_text_decision(decision: HumanRequestDecision) -> bool:
    """自由文本应答（协议文档 §7.1.3 的放行形态）：answer 且不带选项、只带文本。

    zcode 单问题把 text 装进 content.answer 直达；ACP 表单带自由填写字段时
    自动填入；其余形态走接续（拒绝 + 同连接补发 prompt，§7.1.7）。decline
    决定也先合成成这种形态（见 DECLINE_TEXT）再进各送达路径。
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
    选项文字，descriptions 是与 options 对齐的选项说明（没有说明的项为空
    串，全空时不输出）。multi 为 True 表示该问可多选（Issue #102 起随
    questions[] 上报，客户端按多选渲染）。zcode 回答多问题请求时按
    「问题正文 → 选中选项」映射应答（§7.1.3），question 同时是应答键——
    正文为空的条目进不了 questions（键会撞在一起，回不了答案），只并进
    旧的单问题呈现字段。field / custom_field 只供 ACP 表单按字段写回答案，
    不上报。
    """

    header: str
    question: str
    options: tuple[str, ...] = ()
    descriptions: tuple[str, ...] = ()
    multi: bool = False
    field: str = ""
    custom_field: str = ""

    def to_payload(self) -> dict:
        """human_request 事件 data.questions[] 的条目（协议文档 §4.2）。"""
        payload: dict[str, object] = {
            "header": self.header,
            "question": self.question,
            "options": list(self.options),
        }
        if self.multi:
            payload["multiSelect"] = True
        if any(self.descriptions):
            payload["option_details"] = [
                {"label": label, "description": description}
                for label, description in zip(self.options, self.descriptions, strict=True)
            ]
        return payload


@dataclass(frozen=True)
class HumanRequest:
    """归一后的人工请求：human_request 事件的 data 由此生成。

    options 是给用户看的选项文字（按出现顺序）；raw_options 是同一顺序下的
    provider 原始选项条目——回选时要用它（如 ACP 的 optionId、zcode 的
    response）。form 只在表单形态的请求（ACP elicitation/create）里有值，其余为 None。
    tool_call_id 是 provider 的底层请求标识（ACP 的 toolCallId）；zcode 没有
    这个概念，取 None（只作回指信息上报，不参与任何去重）。subagent 是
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
class QuestionAnswer:
    """多问题请求里一问的答案（human_request_resolve 的 answers 条目）。

    Issue #102 定稿：逐问 {choice, text}——choice 是选中的选项文字（多选
    问题可以多项），text 是该问的自由输入或补充（choice 与 text 至少给
    一项，由 server 校验；baton 侧宽容解析、翻译时再校验）。
    """

    choices: tuple[str, ...] = ()
    text: str = ""

    def display(self) -> str:
        """该问答案的合并文字（zcode 单选 + 补充的既有拼法：选项\\n文本）。"""
        head = "\n".join(self.choices)
        if head and self.text:
            return f"{head}\n{self.text}"
        return self.text or head


@dataclass(frozen=True)
class HumanRequestDecision:
    """server 下发的决定（human_request_resolve 命令的内容）。

    action 有三个取值：
    - "terminate"：终止本轮（以专用错误码 -32001 应答 agent）；
    - "answer"：给出答案让 agent 继续。单问题请求用 choice（选中的选项
      文字）+ text（补充说明或自由回答）；多问题请求用 answers（逐问的
      QuestionAnswer，顺序与请求的 questions 一致，每问必答，可带自由输入）；
    - "decline"：用户拒绝做选择（Issue #102 起语义为「请用推荐答案继续」，
      不是取消提问）：choice / text / answers 恒空，等待方把它合成成
      DECLINE_TEXT 的文本应答再走 answer 的翻译与送达路径。
    """

    action: str
    choice: str = ""
    text: str = ""
    answers: tuple[QuestionAnswer, ...] = ()


def parse_question_answers(raw: object) -> tuple[QuestionAnswer, ...]:
    """human_request_resolve 命令的 answers 字段 → 逐问答案元组。

    宽容解析（server 已按 api.md 校验过形状，这里只防畸形生产者）：条目
    取 {choice: 字符串或字符串数组, text: 字符串}；解析不出的条目保留为
    空答案，让翻译层按「答案为空」回绝（-32602），不在解析层丢条目——
    丢条目会造成数量错位。
    """
    if not isinstance(raw, list):
        return ()
    answers: list[QuestionAnswer] = []
    for item in raw:
        if isinstance(item, str):
            # 旧形态（纯选项文字）兼容：当作该问只选了这一项
            answers.append(QuestionAnswer(choices=(item,) if item else ()))
            continue
        if not isinstance(item, dict):
            answers.append(QuestionAnswer())
            continue
        raw_choice = item.get("choice")
        if isinstance(raw_choice, str):
            choices = (raw_choice,) if raw_choice else ()
        elif isinstance(raw_choice, list):
            choices = tuple(str(value) for value in raw_choice if isinstance(value, str) and value)
        else:
            choices = ()
        text = str(item.get("text") or "")
        answers.append(QuestionAnswer(choices=choices, text=text))
    return tuple(answers)


# ---- ACP 的归一与应答翻译（协议文档 §7.1.2 / §7.1.3）----


def normalize_acp_request(params: dict, request_id: str) -> HumanRequest:
    """ACP session/request_permission → 归一形态。

    授权类与提问类共用同一个方法，靠 toolCall.title 区分：等于
    "AskUserQuestion" 是提问类，其余是授权类（实测：kimi 提问时是它）。
    这个判断只适用于本方法——表单形态的提问请求（elicitation/create）不带
    toolCall.title，一律按提问类处理。

    提问类的 reject_once 选项（kimi 的 "Skip"）不进选项列表（Issue #102）：
    拒绝语义由 DECLINE 按钮承载，混在选项里会渲染成一条普通选项；授权类
    保留（reject_once 就是授权的 deny 通路，podium 的校验依赖它）。
    """
    tool_call = params.get("toolCall")
    tool_call = tool_call if isinstance(tool_call, dict) else {}
    title = str(tool_call.get("title") or "")
    kind = KIND_QUESTION if title == ACP_QUESTION_TITLE else KIND_PERMISSION
    raw_options = tuple(
        option
        for option in (params.get("options") or [])
        if isinstance(option, dict)
        and (kind == KIND_PERMISSION or option.get("kind") != "reject_once")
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
        raise HumanRequestAnswerInvalid(
            f"the chosen option is not one of this request's options: {decision.choice}"
        )
    option_id = option.get("optionId")
    if not isinstance(option_id, str) or not option_id:
        raise HumanRequestAnswerInvalid(
            f"the option has no optionId, so it cannot be selected: {decision.choice}"
        )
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

    每个非自由填写字段都保留下来。questions 逐问上报（含逐问 multiSelect 与
    选项说明，Issue #102；单问题也带恰好 1 条，与 zcode 一致——多问题的判定
    门槛是数量 ≥ 2，单问题消费方继续走 title / description / options 旧字段）。
    自由填写字段只记名不上报——不再追加成 "(other)" 伪选项，客户端统一用每问
    的输入框收自由输入，逐问自由文本由应答翻译写回该字段（无该字段的形态走
    接续）。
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
        if isinstance(custom_spec, dict) and str(custom_spec.get("title") or ""):
            custom_field = f"{field_name}_custom"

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
                descriptions=tuple(
                    str(item.get("description") or "") for item in field_raw_options
                ),
                multi=multi,
                field=field_name,
                custom_field=custom_field,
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
        questions=tuple(grouped),
    )


def acp_multi_answer_content(request: HumanRequest, decision: HumanRequestDecision) -> dict | None:
    """多问题决定 → ACP 表单的 content 字典；有问写不回时返回 None（走接续）。

    逐问规则（Issue #102 的 {choice, text}）：
    - text 非空且该问有自由填写字段 → text 写进该字段（文本优先，opencode
      实测两个都填时模型看到的是自由文本，选项不再重复写）；
    - text 非空但没有自由填写字段 → 整体改走接续（None；kimi 表单没有
      _custom 字段，自由文本只能经补发 prompt 送达，由会话层登记接续）；
    - 其余按选项写回：多选字段的值是数组，单选是字符串。
    数量不符或选项越界抛 HumanRequestAnswerInvalid。
    """
    if len(decision.answers) != len(request.questions):
        raise HumanRequestAnswerInvalid(
            f"the number of answers does not match the number of questions: "
            f"{len(decision.answers)} != {len(request.questions)}"
        )
    content: dict[str, object] = {}
    needs_followup = False
    for question, answer in zip(request.questions, decision.answers, strict=True):
        if answer.text:
            if question.custom_field:
                content[question.custom_field] = answer.text
            else:
                needs_followup = True
            continue
        if not answer.choices:
            raise HumanRequestAnswerInvalid(
                f'the answer for question "{question.question}" is empty'
            )
        if not question.multi and len(answer.choices) > 1:
            raise HumanRequestAnswerInvalid(
                f'the question "{question.question}" allows only one choice'
            )
        values: list[str] = []
        for chosen in answer.choices:
            if chosen not in question.options:
                raise HumanRequestAnswerInvalid(
                    f'the choice "{chosen}" is not one of the options for question "{question.question}"'
                )
            option = request.find_option(chosen, field=question.field)
            if option is None:
                raise HumanRequestAnswerInvalid(
                    "the option has no field info, so the answer cannot be written by field"
                )
            values.append(chosen)
        content[question.field] = values if question.multi else values[0]
    if needs_followup:
        return None
    return content


def answers_followup_text(request: HumanRequest, decision: HumanRequestDecision) -> str:
    """多问题答案的接续文本：逐问一行（小标题：选择 / 回答），补发 prompt 用。

    接续是整段送达——按字段写不回的问（自由输入无字段）会连带其余各问的
    答案一起进这段文本，agent 在下一轮看到全部答案。
    """
    lines: list[str] = []
    for question, answer in zip(request.questions, decision.answers, strict=True):
        head = ", ".join(answer.choices)
        if head and answer.text:
            value = f'chose "{head}", added "{answer.text}"'
        elif head:
            value = f'chose "{head}"'
        else:
            value = f'answered "{answer.text}"'
        label = question.header or question.question
        lines.append(f"{label}: {value}")
    return "\n".join(lines)


def translate_acp_elicitation_answer(request: HumanRequest, decision: HumanRequestDecision) -> dict:
    """决定 → ACP elicitation/create 的应答：{"action": "accept", "content": {…}}。

    content 的键名就是 requestedSchema 里的字段名（q0、q1…），值要符合那个字段
    的类型：多选字段（type 为 array）的值是数组，其余是字符串。多问题请求逐问
    写回（acp_multi_answer_content；自由输入写不回的由会话层转接续，走到这里
    说明全部可写回）。单问题的自由文本在会话层已分流（acp_free_text_direct /
    接续），到这里的 choice 一定是真实选项。
    """
    form = request.form
    if form is None or not form.field:
        raise HumanRequestAnswerInvalid(
            "this request is not a form, so the answer cannot be written by field"
        )
    if request.questions and (len(request.questions) > 1 or decision.answers):
        if decision.text:
            raise HumanRequestAnswerInvalid(
                "multi-question responses do not support one overall text (text)"
            )
        content = acp_multi_answer_content(request, decision)
        if content is None:
            raise HumanRequestAnswerInvalid(
                "free text in a multi-question response must go through a continuation "
                "(the session layer routes it)"
            )
        return {"action": "accept", "content": content}
    if not decision.choice:
        raise HumanRequestAnswerInvalid(
            "the response is empty, so there is nothing to answer the agent with"
        )
    option = request.find_option(decision.choice)
    if option is None:
        raise HumanRequestAnswerInvalid(
            f"the chosen option is not one of this request's options: {decision.choice}"
        )
    field = str(option.get("field") or "")
    if not field:
        raise HumanRequestAnswerInvalid(
            "the option has no field info, so the answer cannot be written by field"
        )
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
    单问题表单现在也带恰好 1 条 questions（Issue #102），只有多问题才挡直达。
    """
    form = request.form
    if (request.questions and len(request.questions) > 1) or form is None or not form.custom_field:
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

    多问题：questions[] 每问一条（header / question / options / multiSelect /
    选项说明，Issue #102 起逐问保留多选与说明），客户端按组呈现、逐问应答；
    旧的单问题字段照常填充（description 是逐问正文拼接、options 是逐问选项
    铺平）——老消费方不认识 questions 时的退化呈现与合并前完全一致。正文为
    空的条目进不了 questions（zcode 多问题应答按问题正文做键，空正文没法回
    答案）。prompt 是协议提示语（"Tool … requires user interaction"）不是给人
    看的标题——归一时过滤，标题改用第一问的 header（Issue #102），识别不到
    该格式时保留 prompt 原文。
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
        question_descriptions: list[str] = []
        options = question.get("options")
        for option in options if isinstance(options, list) else []:
            if not isinstance(option, dict):
                continue
            label = str(option.get("label") or option.get("value") or "")
            labels.append(label)
            question_labels.append(label)
            question_descriptions.append(str(option.get("description") or ""))
            raw_options.append(option)
        if text:
            texts.append(text)
            grouped.append(
                RequestQuestion(
                    header=str(question.get("header") or ""),
                    question=text,
                    options=tuple(question_labels),
                    descriptions=tuple(question_descriptions),
                    multi=bool(question.get("multiSelect")),
                )
            )
    prompt = str(params.get("prompt") or "")
    if prompt.startswith("Tool ") and prompt.endswith(" requires user interaction"):
        title = header
    else:
        title = prompt or header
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
    "content": {"answers": {问题正文: 答案, …}}}——zcode 按问题正文取每问的
    答案（裸的 content.answer 只在单问题请求生效，多问题时会被整个丢弃、工具
    以「requires user answers」失败，2026-11-05 实测）。每问的答案取自逐问
    {choice, text}（Issue #102）：单选 + 补充 → 「选项\\n文本」拼进一个字符串；
    多选 → 字符串数组（原生多选形态，带补充时附加在数组末尾）；纯自由输入 →
    文本本身（zcode 不认非选项值时由接续 / 新 turn 重发承载，Issue #102 定稿）。

    单问题请求（或服务端只给了 choice）：{"action": "accept",
    "content": {"answer": …}}——该形态支持自由文本：选项文字与补充说明
    都放进 answer。
    """
    if request.questions and (len(request.questions) > 1 or decision.answers):
        if decision.text:
            raise HumanRequestAnswerInvalid(
                "multi-question responses do not support one overall text (text); "
                "give any notes per question"
            )
        if not decision.answers:
            raise HumanRequestAnswerInvalid(
                "a multi-question request needs an answer for every question (answers)"
            )
        if len(decision.answers) != len(request.questions):
            raise HumanRequestAnswerInvalid(
                f"the number of answers does not match the number of questions: "
                f"{len(decision.answers)} != {len(request.questions)}"
            )
        answers: dict[str, str | list[str]] = {}
        # 数量在上一段已校验相等；strict=False 只为过静态检查
        for question, answer in zip(request.questions, decision.answers, strict=False):
            if not answer.choices and not answer.text:
                raise HumanRequestAnswerInvalid(
                    f'the answer for question "{question.question}" is empty'
                )
            for chosen in answer.choices:
                if chosen not in question.options:
                    raise HumanRequestAnswerInvalid(
                        f'the choice "{chosen}" is not one of the options for question "{question.question}"'
                    )
            if len(answer.choices) > 1:
                value: str | list[str] = list(answer.choices)
                if answer.text:
                    value = [*answer.choices, answer.text]
            else:
                value = answer.display()
            answers[question.question] = value
        return {"action": "accept", "content": {"answers": answers}}
    answer = decision.choice
    if decision.text:
        answer = f"{answer}\n{decision.text}" if answer else decision.text
    if not answer:
        raise HumanRequestAnswerInvalid(
            "the response is empty, so there is nothing to answer the agent with"
        )
    return {"action": "accept", "content": {"answer": answer}}


def translate_zcode_permission_answer(
    request: HumanRequest, decision: HumanRequestDecision
) -> dict:
    """决定 → zcode 授权类应答：选中选项自带的 response 对象原样回给 zcode。"""
    option = request.find_option(decision.choice)
    if option is None:
        raise HumanRequestAnswerInvalid(
            f"the chosen option is not one of this request's options: {decision.choice}"
        )
    response = option.get("response")
    if not isinstance(response, dict):
        raise HumanRequestAnswerInvalid(
            f"the option has no response object, so it cannot be sent back: {decision.choice}"
        )
    return dict(response)


# ---- provider 原生拒绝形态（协议文档 §7.1.3 的拒绝形态行）----
# 注意：这些只是内部基础件，供三处使用——自由文本应答的接续（拒绝形态应答 +
# 同连接补发 prompt，§7.1.7）、agent 自行结束请求后的干净退出（DECISION_CLOSED，
# 写回的内容 agent 早已丢弃）、ExitPlanMode 模式切换审批的自动拒绝。
# server 下发的 decline 决定（用户点 DECLINE）自 Issue #102 起不再走它们：
# 语义是「用户拒绝做选择，请用推荐答案继续」，由 decline_answer_decision
# 合成成 DECLINE_TEXT 文本应答再走 answer 的翻译与送达路径。
# 拒绝形态都不依赖请求内容，签名与应答翻译保持一致（吃请求、吐应答内容），
# 不支持拒绝的方法在这里直接抛 HumanRequestAnswerInvalid（-32602 应答 agent）。


def decline_answer_decision(request: HumanRequest) -> HumanRequestDecision:
    """decline 决定 → DECLINE_TEXT 的文本应答决定（Issue #102）。

    多问题请求逐问都填这条自动回复（每问的答案就是它）；其余形态走自由
    文本形态（choice 空、text 非空）——单问题由会话层的自由文本分流决定
    直达还是接续，zcode 直接进 translate 的单问题路径。
    """
    if request.questions and len(request.questions) > 1:
        return HumanRequestDecision(
            action="answer",
            answers=tuple(QuestionAnswer(text=DECLINE_TEXT) for _ in request.questions),
        )
    return HumanRequestDecision(action="answer", text=DECLINE_TEXT)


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
    raise HumanRequestAnswerInvalid(
        "zcode permission requests do not support decline; reject by choosing a deny option"
    )


# ---- codex 的归一与应答翻译（协议 schema 核实，0.167.0-alpha.4.1）----
# 请求 / 应答形态（真机实测 2026-11-13 + generate-json-schema 输出）：
# - item/tool/requestUserInput：params.questions[]{id, header, question,
#   options?[{label, description}]}，应答 {answers: {问题id: {answers: [文字]}}}；
#   itemId 归一为 tool_call_id（未决去重走标识键，item 终态防护按它关联）。
# - item/commandExecution/requestApproval / item/fileChange/requestApproval：
#   params 无选项列表（只有 command / reason / grantRoot 等描述字段），decision
#   是固定枚举（accept / acceptForSession / decline / cancel；命令另有
#   execpolicy / network 变体，首期不呈现）——选项列表由归一层按枚举构造
#   （枚举词表是协议事实，呈现文字是翻译），回选按 raw_options 的 decision 回答。


# codex 授权类的固定选项：呈现文字 → decision 枚举（acceptForSession 的语义
# 是「本会话内同缓存不再询问」；cancel 会立刻打断本轮）。
CODEX_PERMISSION_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Allow once", "accept"),
    ("Allow for this session", "acceptForSession"),
    ("Decline", "decline"),
    ("Decline and end this turn", "cancel"),
)

# 授权方法名 → 归一标题（protocol 层的固定文案）
_CODEX_PERMISSION_TITLES = {
    CODEX_REQUEST_COMMAND_APPROVAL: "Command execution approval",
    CODEX_REQUEST_FILE_CHANGE_APPROVAL: "File change approval",
}


def normalize_codex_user_input(params: dict, request_id: str) -> HumanRequest:
    """codex item/tool/requestUserInput → 归一形态（提问类）。

    questions[] 每问一条（header / question / options / descriptions），
    question.id 记进 field（应答按 id 写回）；旧的单问题字段照常填充
    （description 是逐问正文拼接、options 是逐问选项铺平）。itemId 归一为
    tool_call_id：未决去重走标识键；翻译层不解读 autoResolutionMs / isBlocking
    （自动作答的历史行为由会话层的 item 终态防护兜住，见 session.py）。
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
        question_id = str(question.get("id") or "")
        question_labels: list[str] = []
        question_descriptions: list[str] = []
        options = question.get("options")
        for option in options if isinstance(options, list) else []:
            if not isinstance(option, dict):
                continue
            label = str(option.get("label") or "")
            labels.append(label)
            question_labels.append(label)
            question_descriptions.append(str(option.get("description") or ""))
            raw_options.append({**option, "field": question_id})
        if text:
            texts.append(text)
            grouped.append(
                RequestQuestion(
                    header=str(question.get("header") or ""),
                    question=text,
                    options=tuple(question_labels),
                    descriptions=tuple(question_descriptions),
                    # codex 的应答形态每问是文字数组，开放多选
                    multi=True,
                    field=question_id,
                )
            )
    item_id = params.get("itemId")
    return HumanRequest(
        request_id=request_id,
        kind=KIND_QUESTION,
        title=header or "codex question",
        description="\n\n".join(texts),
        options=tuple(labels),
        raw_options=tuple(raw_options),
        tool_call_id=item_id if isinstance(item_id, str) and item_id else None,
        questions=tuple(grouped),
    )


def normalize_codex_async_questions(items: list[dict], request_id: str) -> HumanRequest:
    """codex 异步提问 item（delivery=async 的 agentMessage）→ 归一形态（提问类）。

    Issue #194：模型调用 request_user_input_async 工具时 codex 产生一个
    agentMessage item（delivery=async + questions[]，item id 是提问调用的
    call_id），没有反向请求——会话层打断当前轮后把收集到的全部提问合成
    一次 human_request 上报。异步形态的 questions[] 条目是
    {title, options: [字符串]}：没有独立的问题正文字段，title 即问题全文
    （0.167 / 0.169 真机一致）；没有逐项说明与多选信号。应答不走
    raw_options 回选（送达是接续文本，不是对反向请求的应答）。
    """
    grouped: list[RequestQuestion] = []
    for item in items:
        questions = item.get("questions")
        for question in questions if isinstance(questions, list) else []:
            if not isinstance(question, dict):
                continue
            title = str(question.get("title") or "")
            if not title:
                # 正文为空的条目进不了 questions（应答没有可对齐的键），跳过
                continue
            options = question.get("options")
            labels = tuple(
                str(option)
                for option in (options if isinstance(options, list) else [])
                if str(option)
            )
            grouped.append(RequestQuestion(header=title[:24], question=title, options=labels))
    first = grouped[0] if grouped else None
    first_item_id = items[0].get("item_id") if items else None
    return HumanRequest(
        request_id=request_id,
        kind=KIND_QUESTION,
        title=(first.header if first else "codex question"),
        description="\n\n".join(q.question for q in grouped),
        options=tuple(label for q in grouped for label in q.options),
        tool_call_id=first_item_id if isinstance(first_item_id, str) and first_item_id else None,
        questions=tuple(grouped),
    )


def normalize_codex_permission(method: str, params: dict, request_id: str) -> HumanRequest:
    """codex 授权类请求（命令执行 / 文件修改）→ 归一形态。

    请求不带选项列表（decision 是协议固定枚举），选项由 CODEX_PERMISSION_
    OPTIONS 构造；raw_options 带 decision 供回选翻译。description 取请求的
    描述字段（命令串 / reason / grantRoot，有什么带什么）。
    """
    descriptions: list[str] = []
    command = params.get("command")
    if isinstance(command, str) and command:
        descriptions.append(command)
    reason = params.get("reason")
    if isinstance(reason, str) and reason:
        descriptions.append(reason)
    grant_root = params.get("grantRoot")
    if isinstance(grant_root, str) and grant_root:
        descriptions.append(f"granted directory: {grant_root}")
    raw_options = tuple(
        {"decision": decision, "field": ""} for _, decision in CODEX_PERMISSION_OPTIONS
    )
    labels = tuple(label for label, _ in CODEX_PERMISSION_OPTIONS)
    item_id = params.get("itemId")
    return HumanRequest(
        request_id=request_id,
        kind=KIND_PERMISSION,
        title=_CODEX_PERMISSION_TITLES.get(method, method),
        description="\n".join(descriptions),
        options=labels,
        raw_options=raw_options,
        tool_call_id=item_id if isinstance(item_id, str) and item_id else None,
    )


def translate_codex_user_input_answer(
    request: HumanRequest, decision: HumanRequestDecision
) -> dict:
    """决定 → codex 提问类应答：{answers: {问题id: {answers: [文字数组]}}}。

    逐问 {choice, text}：选中的选项文字进数组；自由文本也进数组（codex 的
    answers 数组承载任意文字，含选项外的自由输入）。多问请求必须带逐问答案；
    单问题请求（或服务端只给了 choice / text）按唯一问题写回。
    """
    if not request.questions:
        raise HumanRequestAnswerInvalid(
            "the request has no questions, so there is nowhere to write the answers"
        )
    if len(request.questions) > 1 or decision.answers:
        if not decision.answers:
            raise HumanRequestAnswerInvalid(
                "a multi-question request needs an answer for every question (answers)"
            )
        if len(decision.answers) != len(request.questions):
            raise HumanRequestAnswerInvalid(
                f"the number of answers does not match the number of questions: "
                f"{len(decision.answers)} != {len(request.questions)}"
            )
        pairs = list(zip(request.questions, decision.answers, strict=False))
    else:
        question = request.questions[0]
        answer = (
            decision.answers[0]
            if decision.answers
            else QuestionAnswer(
                choices=(decision.choice,) if decision.choice else (),
                text=decision.text,
            )
        )
        pairs = [(question, answer)]
    payload: dict[str, dict] = {}
    for question, answer in pairs:
        if not answer.choices and not answer.text:
            raise HumanRequestAnswerInvalid(
                f'the answer for question "{question.question}" is empty'
            )
        for chosen in answer.choices:
            if question.options and chosen not in question.options:
                raise HumanRequestAnswerInvalid(
                    f'the choice "{chosen}" is not one of the options for question "{question.question}"'
                )
        values = list(answer.choices)
        if answer.text:
            values.append(answer.text)
        key = question.field or question.question
        payload[key] = {"answers": values}
    return {"answers": payload}


def translate_codex_permission_answer(
    request: HumanRequest, decision: HumanRequestDecision
) -> dict:
    """决定 → codex 授权类应答：{"decision": 枚举值}。"""
    option = request.find_option(decision.choice)
    if option is None:
        raise HumanRequestAnswerInvalid(
            f"the chosen option is not one of this request's options: {decision.choice}"
        )
    decision_value = option.get("decision")
    if not isinstance(decision_value, str) or not decision_value:
        raise HumanRequestAnswerInvalid(
            "the option has no decision value, so it cannot be selected"
        )
    return {"decision": decision_value}


def decline_codex_user_input(request: HumanRequest) -> dict:
    """DECISION_CLOSED（agent 自行结束提问）→ codex 提问应答：空答案数组。

    agent 自行结束后写回什么都会被丢弃（DECISION_CLOSED 的语义），逐问空
    answers 是最保守的合法形态（ToolRequestUserInputResponse 的 answers 映射）。
    """
    answers: dict[str, dict] = {}
    for question in request.questions:
        if question.field:
            answers[question.field] = {"answers": []}
    return {"answers": answers}


def decline_codex_permission(request: HumanRequest) -> dict:
    """codex 授权类的基础件拒绝形态：decline（agent 继续执行本轮，协议枚举
    的语义注释；server 下发的 decline 决定不走这里，见 decline_answer_decision）。"""
    return {"decision": "decline"}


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

    未决去重（2026-11-10 恢复，Issue #106）：zcode 对未应答的
    interaction/requestUserInput 会持续重发同一问题——实测节奏 1/2/4/8s
    后稳定每 10s 一次，2 分钟 17 条，之后超时放弃（现场
    cs_01m70v2btm86z17pats6wwdjhy：17 条独立挂起里 16 条无人应答，turn
    永久卡死）。同键请求在等待决定期间共用同一个挂起 Future、不重复上报；
    决定下来（或 agent 放弃）时所有底层请求一起得到应答。决定复用（决定
    做出之后的同键重放）维持删除（Issue #102，未被证伪）。
    """

    def __init__(self, *, waiting: bool = True) -> None:
        self._waiting = waiting
        self._pending: dict[str, _PendingRequest] = {}
        self._notices: asyncio.Queue[HumanRequest] = asyncio.Queue()
        self._seq = itertools.count(1)
        # 本轮的 session id（去重键要用它）：baton 每 turn 一个进程，
        # 同一进程内固定，prompt 开始时绑定一次。
        self._session_id = ""
        # 未决中的键 → 当前挂起的 Future（等待期间的同键重发共用它，见 register）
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

    async def await_decision(
        self,
        request: HumanRequest,
        translate: AnswerTranslator,
        decline_translate: DeclineTranslator,
        *,
        turn_active: bool,
    ) -> dict:
        """Wait for a human decision, then use the provider's response translator.

        Example: await gate.await_decision(request, answer, decline, turn_active=True)
        Duplicate pending requests share one decision. Finished requests are
        unregistered even when waiting is cancelled or the translator fails.
        """
        if not self.waiting:
            self.report(request)
            raise HumanRequestTerminated()
        if not turn_active:
            raise HumanRequestTerminated()
        future = self.register(request)
        try:
            decision = await future
        finally:
            self.unregister(request.request_id)
        if decision.action == "terminate":
            raise HumanRequestTerminated()
        if decision.action == DECISION_CLOSED:
            return decline_translate(request)
        if decision.action == "decline":
            decision = decline_answer_decision(request)
        if decision.action != "answer":
            raise HumanRequestAnswerInvalid(f"unknown decision action: {decision.action}")
        return translate(request, decision)

    def register(self, request: HumanRequest) -> asyncio.Future:
        """登记一条挂起中的请求，返回等待决定的 Future。

        同一键已有未决中的请求时（agent 未拿到决定就重发了同一个问题，
        如 zcode 的 10 秒重试），不再排队第二条上报通知，直接复用那条
        请求的 Future——决定下来两条请求得到同一个应答，server 侧只看到
        一次提问（Issue #106 恢复；删除期间曾导致 16 条重发永久无响应、
        turn 卡死）。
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
        """请求已结束：从登记表里去掉；共享该 Future 的请求都结束后清键。"""
        pending = self._pending.pop(request_id, None)
        if pending is None:
            return
        key = self._dedup_key(pending.request)
        still_shared = any(p.future is pending.future for p in self._pending.values())
        if self._pending_by_key.get(key) is pending.future and not still_shared:
            self._pending_by_key.pop(key, None)

    def _dedup_key(self, request: HumanRequest) -> tuple[str, ...]:
        """未决去重的键：带 tool_call_id 走标识键，否则走文本键。

        - 标识键 ("tool", session_id, tool_call_id)：ACP 类请求，底层请求
          标识是权威依据；
        - 文本键 ("text", session_id, kind, title, description)：没有
          tool_call_id 的请求（zcode）——zcode 的 tool_call_id 恒为 null，
          重发同一问题时换新的 requestId / toolCallId，标识键永远不命中，
          问题文本相同就认成同一个问题（重发载荷逐字段一致，实测 17 条
          唯一载荷数 = 1，Issue #106）。
        """
        if request.tool_call_id:
            return ("tool", self._session_id, request.tool_call_id)
        return ("text", self._session_id, request.kind, request.title, request.description)

    def resolve(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
        answers: object = None,
    ) -> bool:
        """执行 server 的决定命令。

        answers 是多问题请求的逐问答案（{choice, text} 对象数组，宽容解析见
        parse_question_answers）。返回 True 表示找到了对应的挂起请求并已唤醒
        等待方；False 表示找不到（迟到的决定，幂等回绝——不回错误给 agent）。
        """
        if not isinstance(request_id, str):
            return False
        pending = self._pending.get(request_id)
        if pending is None or pending.future.done():
            return False
        decision = HumanRequestDecision(
            action=str(action) if isinstance(action, str) else "",
            choice=str(choice) if isinstance(choice, str) else "",
            text=str(text) if isinstance(text, str) else "",
            answers=parse_question_answers(answers),
        )
        pending.future.set_result(decision)
        return True

    def pending_questions(self) -> list[HumanRequest]:
        """当前挂起中的全部提问类请求（快照，最早在前）。

        会话层用它做「提问被 agent 自行结束」的关联判定（如 codex 按
        requestUserInput 的 itemId 对照 item 终态帧）；判定命中后再调
        close_all_self_resolved 关闭。
        """
        return [
            pending.request
            for pending in self._pending.values()
            if pending.request.kind == KIND_QUESTION and not pending.future.done()
        ]

    def close_all_self_resolved(self) -> list[HumanRequest]:
        """agent 自行结束了挂起的提问：关闭**全部**并返回被关闭的请求（最早在前）。

        触发场景（协议文档 §7.1.5「agent 自行收尾」的轮次中途形态）：部分
        agent 对提问类反向请求有内置重试与放弃——zcode 重发约 2 分钟无人
        应答后把提问工具调用置为终态。此时**每一批**挂起提问（含未决去重
        共用同一 Future 的全部重发条目）都已被 agent 放弃，等待方不应再写
        回应答，服务端的等待也应当结束（baton 上报 human_request_closed
        事件，server 撤掉等待态）。只关最早一批会导致其余条目永久无响应
        （Issue #106 现场：17 条挂起只关了 1 条，其余 16 条把 turn 卡死）。
        识别在 provider 的会话层（如 zcode 看到 AskUserQuestion 工具调用
        到达终态），这里只负责关闭；上报 closed 事件用返回列表的首条。

        只关 question 类请求：授权类（permission）没有「agent 自行作答」的
        语义，其终局只有 server 的决定。
        """
        # 先快照再唤醒：共享同一 Future 的条目在首条被唤醒后 future 即 done，
        # 边遍历边唤醒会把其余共享条目漏掉（决定已到的条目不在此列，不动它们）
        to_close = [
            (request_id, pending)
            for request_id, pending in self._pending.items()
            if pending.request.kind == KIND_QUESTION and not pending.future.done()
        ]
        woken_futures: set[int] = set()
        closed: list[HumanRequest] = []
        for request_id, pending in to_close:
            # 共用同一 Future 的重发条目只唤醒一次，但每条都要登记与移除
            if id(pending.future) not in woken_futures:
                woken_futures.add(id(pending.future))
                pending.future.set_result(HumanRequestDecision(action=DECISION_CLOSED))
            closed.append(pending.request)
            self._pending.pop(request_id, None)
        if closed:
            self._prune_pending_keys()
        return closed

    def _prune_pending_keys(self) -> None:
        """清掉已无挂起条目对应的未决键（共享条目全部结束后键才消失）。"""
        live = {id(pending.future) for pending in self._pending.values()}
        self._pending_by_key = {
            key: future for key, future in self._pending_by_key.items() if id(future) in live
        }

    def release_all(self) -> None:
        """释放全部挂起中的请求（agent 自行收尾或连接断开时调用）。

        等待方收到取消——不再等人工，agent 那边也不需要应答了。
        """
        for pending in self._pending.values():
            if not pending.future.done():
                pending.future.cancel()
        self._pending.clear()
        self._pending_by_key.clear()


# 应答翻译函数的类型：吃归一请求与决定，吐该 provider 的应答内容
AnswerTranslator = Callable[[HumanRequest, HumanRequestDecision], dict[str, Any]]

# 拒绝翻译函数的类型：吃归一请求，吐该 provider 的拒绝应答内容
DeclineTranslator = Callable[[HumanRequest], dict[str, Any]]

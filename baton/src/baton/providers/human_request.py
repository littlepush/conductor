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
ACP_QUESTION_TITLE = "AskUserQuestion"

# zcode：提问类与授权类各一个方法
ZCODE_REQUEST_USER_INPUT = "interaction/requestUserInput"
ZCODE_REQUEST_PERMISSION = "interaction/requestPermission"

# ---- 应答 agent 用的专用错误码（协议文档 §7.1.4）----

# 「本环境不允许等待人工，请结束本轮并把问题写进最终回复」
ERR_HUMAN_REQUEST_TERMINATED = -32001
TERMINATED_MESSAGE = "本环境不允许等待人工，请结束本轮并把问题写进最终回复"

# 决定内容无法翻译成该 provider 的应答格式时用的错误码（JSON-RPC 标准码：参数非法）
ERR_INVALID_ANSWER = -32602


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
class HumanRequest:
    """归一后的人工请求：human_request 事件的 data 由此生成。

    options 是给用户看的选项文字（按出现顺序）；raw_options 是同一顺序下的
    provider 原始选项条目——回选时要用它（如 ACP 的 optionId、zcode 的 response）。
    """

    request_id: str
    kind: str
    title: str
    description: str
    options: tuple[str, ...] = ()
    raw_options: tuple[dict, ...] = ()

    def to_payload(self) -> dict:
        """human_request 事件的 data（协议文档 §4.2 的载荷形态）。"""
        return {
            "request_id": self.request_id,
            "kind": self.kind,
            "title": self.title,
            "description": self.description,
            "options": list(self.options),
        }

    def find_option(self, choice: str) -> dict | None:
        """按选项文字找到 provider 的原始选项条目；对不上返回 None。"""
        for index, label in enumerate(self.options):
            if label == choice:
                if index < len(self.raw_options):
                    return self.raw_options[index]
                return None
        return None


@dataclass(frozen=True)
class HumanRequestDecision:
    """server 下发的决定（human_request_resolve 命令的内容）。

    action 为 "terminate"（终止本轮）或 "answer"（给出答案让 agent 继续）；
    choice 是选中的选项文字，text 是补充说明。
    """

    action: str
    choice: str = ""
    text: str = ""


# ---- ACP 的归一与应答翻译（协议文档 §7.1.2 / §7.1.3）----


def normalize_acp_request(params: dict, request_id: str) -> HumanRequest:
    """ACP session/request_permission → 归一形态。

    授权类与提问类共用同一个方法，靠 toolCall.title 区分：等于
    "AskUserQuestion" 是提问类，其余是授权类（实测：kimi 提问时是它）。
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
    """zcode interaction/requestUserInput → 归一形态（提问类）。"""
    questions = params.get("questions")
    questions = questions if isinstance(questions, list) else []
    header = ""
    texts: list[str] = []
    labels: list[str] = []
    raw_options: list[dict] = []
    for question in questions:
        if not isinstance(question, dict):
            continue
        if not header:
            header = str(question.get("header") or "")
        text = str(question.get("question") or "")
        if text:
            texts.append(text)
        options = question.get("options")
        for option in options if isinstance(options, list) else []:
            if not isinstance(option, dict):
                continue
            labels.append(str(option.get("label") or option.get("value") or ""))
            raw_options.append(option)
    title = str(params.get("prompt") or "") or header
    return HumanRequest(
        request_id=request_id,
        kind=KIND_QUESTION,
        title=title,
        description="\n\n".join(texts),
        options=tuple(labels),
        raw_options=tuple(raw_options),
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
    """决定 → zcode 提问类应答：{"action": "accept", "content": {"answer": …}}。

    该形态支持自由文本：选项文字与补充说明都放进 answer。
    """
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
    """

    def __init__(self, *, waiting: bool = True) -> None:
        self._waiting = waiting
        self._pending: dict[str, _PendingRequest] = {}
        self._notices: asyncio.Queue[HumanRequest] = asyncio.Queue()
        self._seq = itertools.count(1)

    @property
    def waiting(self) -> bool:
        """是否挂起等待 server 的决定命令。"""
        return self._waiting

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
        """登记一条挂起中的请求，返回等待决定的 Future。"""
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[request.request_id] = _PendingRequest(request=request, future=future)
        self.report(request)
        return future

    def unregister(self, request_id: str) -> None:
        """请求已结束：从登记表里去掉。"""
        self._pending.pop(request_id, None)

    def resolve(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
    ) -> bool:
        """执行 server 的决定命令。

        返回 True 表示找到了对应的挂起请求并已唤醒等待方；False 表示找不到
        （迟到的决定，幂等回绝——不回错误给 agent）。
        """
        if not isinstance(request_id, str):
            return False
        pending = self._pending.get(request_id)
        if pending is None or pending.future.done():
            return False
        pending.future.set_result(
            HumanRequestDecision(
                action=str(action) if isinstance(action, str) else "",
                choice=str(choice) if isinstance(choice, str) else "",
                text=str(text) if isinstance(text, str) else "",
            )
        )
        return True

    def release_all(self) -> None:
        """释放全部挂起中的请求（agent 自行收尾或连接断开时调用）。

        等待方收到取消——不再等人工，agent 那边也不需要应答了。
        """
        for pending in self._pending.values():
            if not pending.future.done():
                pending.future.cancel()
        self._pending.clear()


# 应答翻译函数的类型：吃归一请求与决定，吐该 provider 的应答内容
AnswerTranslator = Callable[[HumanRequest, HumanRequestDecision], dict[str, Any]]

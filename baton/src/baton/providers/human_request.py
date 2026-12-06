"""Human request module."""

from __future__ import annotations

import asyncio
import itertools
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

KIND_PERMISSION = "permission"
KIND_QUESTION = "question"


ACP_REQUEST_PERMISSION = "session/request_permission"


ACP_QUESTION_TITLE = "AskUserQuestion"

ACP_ELICITATION_CREATE = "elicitation/create"


ACP_OPENCODE_QUESTION_TITLE = "question"


ZCODE_REQUEST_USER_INPUT = "interaction/requestUserInput"
ZCODE_REQUEST_PERMISSION = "interaction/requestPermission"


CODEX_REQUEST_USER_INPUT = "item/tool/requestUserInput"
CODEX_REQUEST_COMMAND_APPROVAL = "item/commandExecution/requestApproval"
CODEX_REQUEST_FILE_CHANGE_APPROVAL = "item/fileChange/requestApproval"


ZCODE_MODE_SWITCH_PROMPT = "Tool ExitPlanMode requires user interaction"


def is_zcode_mode_switch_request(params: dict) -> bool:
    """Is zcode mode switch request."""
    return str(params.get("prompt") or "") == ZCODE_MODE_SWITCH_PROMPT


MODE_SWITCH_TOOL_NAME = "ExitPlanMode"


ACP_MODE_SWITCH_TOOL_TITLE = MODE_SWITCH_TOOL_NAME


def is_acp_mode_switch_permission(params: dict) -> bool:
    """Is acp mode switch permission."""
    tool_call = params.get("toolCall")
    tool_call = tool_call if isinstance(tool_call, dict) else {}
    return str(tool_call.get("title") or "") == ACP_MODE_SWITCH_TOOL_TITLE


ERR_HUMAN_REQUEST_TERMINATED = -32001
TERMINATED_MESSAGE = (
    "waiting for a human is not allowed in this environment; "
    "end this turn and put the question in your final reply"
)


ERR_INVALID_ANSWER = -32602


DECISION_CLOSED = "closed"


DECLINE_TEXT = "the user declined to choose; use the recommended answer"


def is_free_text_decision(decision: HumanRequestDecision) -> bool:
    """Is free text decision."""
    return (
        decision.action == "answer" and not decision.choice.strip() and bool(decision.text.strip())
    )


class HumanRequestTerminated(Exception):
    """Human Request Terminated."""

    def __init__(self, message: str = TERMINATED_MESSAGE) -> None:
        self.code = ERR_HUMAN_REQUEST_TERMINATED
        self.message = message
        super().__init__(message)


class HumanRequestAnswerInvalid(Exception):
    """Human Request Answer Invalid."""


@dataclass(frozen=True)
class FormFields:
    """Form Fields."""

    field: str
    custom_field: str = ""
    multi: bool = False


@dataclass(frozen=True)
class RequestQuestion:
    """Request Question."""

    header: str
    question: str
    options: tuple[str, ...] = ()
    descriptions: tuple[str, ...] = ()
    multi: bool = False
    field: str = ""
    custom_field: str = ""

    def to_payload(self) -> dict:
        """To payload."""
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
    """Human Request."""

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
        """To payload."""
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
        """Find option."""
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
    """Question Answer."""

    choices: tuple[str, ...] = ()
    text: str = ""

    def display(self) -> str:
        """Display."""
        head = "\n".join(self.choices)
        if head and self.text:
            return f"{head}\n{self.text}"
        return self.text or head


@dataclass(frozen=True)
class HumanRequestDecision:
    """Human Request Decision."""

    action: str
    choice: str = ""
    text: str = ""
    answers: tuple[QuestionAnswer, ...] = ()


def parse_question_answers(raw: object) -> tuple[QuestionAnswer, ...]:
    """Parse question answers."""
    if not isinstance(raw, list):
        return ()
    answers: list[QuestionAnswer] = []
    for item in raw:
        if isinstance(item, str):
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


def normalize_acp_request(params: dict, request_id: str) -> HumanRequest:
    """Normalize acp request."""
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
    """Translate acp answer."""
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
    """Acp description."""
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
    """Acp tool call id."""
    for holder in (source, source.get("toolCall")):
        if isinstance(holder, dict):
            value = holder.get("toolCallId")
            if isinstance(value, str) and value:
                return value
    return None


def normalize_acp_elicitation(params: dict, request_id: str) -> HumanRequest:
    """Normalize acp elicitation."""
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
    """Acp multi answer content."""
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
    """Answers followup text."""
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
    """Translate acp elicitation answer."""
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
    """Acp free text direct."""
    form = request.form
    if (request.questions and len(request.questions) > 1) or form is None or not form.custom_field:
        return None
    return {"action": "accept", "content": {form.custom_field: text}}


def is_opencode_question_permission(params: dict) -> bool:
    """Is opencode question permission."""
    tool_call = params.get("toolCall")
    tool_call = tool_call if isinstance(tool_call, dict) else {}
    return str(tool_call.get("title") or "") == ACP_OPENCODE_QUESTION_TITLE


def acp_allow_once_outcome(params: dict) -> dict:
    """Acp allow once outcome."""
    for option in params.get("options") or []:
        if isinstance(option, dict) and option.get("kind") == "allow_once":
            option_id = option.get("optionId")
            if isinstance(option_id, str) and option_id:
                return {"outcome": {"outcome": "selected", "optionId": option_id}}

    return {"outcome": {"outcome": "selected", "optionId": "once"}}


def _form_fields(properties: dict) -> list[tuple[str, dict]]:
    """Form fields."""
    return [
        (str(name), spec)
        for name, spec in properties.items()
        if isinstance(spec, dict) and not str(name).endswith("_custom")
    ]


def _form_field_options(spec: dict, field: str) -> tuple[list[str], list[dict], bool]:
    """Form field options."""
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
    """Option text."""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _content_text(content: object) -> str:
    """Content text."""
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


def normalize_zcode_user_input(params: dict, request_id: str) -> HumanRequest:
    """Normalize zcode user input."""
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
    """Normalize zcode permission."""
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
    """Translate zcode user input answer."""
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
    """Translate zcode permission answer."""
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


def decline_answer_decision(request: HumanRequest) -> HumanRequestDecision:
    """Decline answer decision."""
    if request.questions and len(request.questions) > 1:
        return HumanRequestDecision(
            action="answer",
            answers=tuple(QuestionAnswer(text=DECLINE_TEXT) for _ in request.questions),
        )
    return HumanRequestDecision(action="answer", text=DECLINE_TEXT)


def decline_zcode_user_input(request: HumanRequest) -> dict:
    """Decline zcode user input."""
    return {"action": "decline"}


def decline_zcode_permission(request: HumanRequest) -> dict:
    """Decline zcode permission."""
    raise HumanRequestAnswerInvalid(
        "zcode permission requests do not support decline; reject by choosing a deny option"
    )


CODEX_PERMISSION_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Allow once", "accept"),
    ("Allow for this session", "acceptForSession"),
    ("Decline", "decline"),
    ("Decline and end this turn", "cancel"),
)


_CODEX_PERMISSION_TITLES = {
    CODEX_REQUEST_COMMAND_APPROVAL: "Command execution approval",
    CODEX_REQUEST_FILE_CHANGE_APPROVAL: "File change approval",
}


def normalize_codex_user_input(params: dict, request_id: str) -> HumanRequest:
    """Normalize codex user input."""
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
    """Normalize codex async questions."""
    grouped: list[RequestQuestion] = []
    for item in items:
        questions = item.get("questions")
        for question in questions if isinstance(questions, list) else []:
            if not isinstance(question, dict):
                continue
            title = str(question.get("title") or "")
            if not title:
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
    """Normalize codex permission."""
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
    """Translate codex user input answer."""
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
    """Translate codex permission answer."""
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
    """Decline codex user input."""
    answers: dict[str, dict] = {}
    for question in request.questions:
        if question.field:
            answers[question.field] = {"answers": []}
    return {"answers": answers}


def decline_codex_permission(request: HumanRequest) -> dict:
    """Decline codex permission."""
    return {"decision": "decline"}


def decline_acp_elicitation(request: HumanRequest) -> dict:
    """Decline acp elicitation."""
    return {"action": "decline"}


def decline_acp_permission(request: HumanRequest) -> dict:
    """Decline acp permission."""
    return {"outcome": {"outcome": "cancelled"}}


@dataclass
class _PendingRequest:
    """Pending Request."""

    request: HumanRequest
    future: asyncio.Future = field(default_factory=asyncio.Future)


class HumanRequestGate:
    """Human Request Gate."""

    def __init__(self, *, waiting: bool = True) -> None:
        self._waiting = waiting
        self._pending: dict[str, _PendingRequest] = {}
        self._notices: asyncio.Queue[HumanRequest] = asyncio.Queue()
        self._seq = itertools.count(1)

        self._session_id = ""

        self._pending_by_key: dict[tuple[str, ...], asyncio.Future] = {}

    @property
    def waiting(self) -> bool:
        """Waiting."""
        return self._waiting

    def bind_session(self, session_id: str) -> None:
        """Bind session."""
        self._session_id = session_id

    def next_request_id(self) -> str:
        """Next request id."""
        return f"hr_{next(self._seq)}"

    def take_notice(self) -> HumanRequest | None:
        """Take notice."""
        if self._notices.empty():
            return None
        return self._notices.get_nowait()

    def report(self, request: HumanRequest) -> None:
        """Report."""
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
        """Register."""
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
        """Unregister."""
        pending = self._pending.pop(request_id, None)
        if pending is None:
            return
        key = self._dedup_key(pending.request)
        still_shared = any(p.future is pending.future for p in self._pending.values())
        if self._pending_by_key.get(key) is pending.future and not still_shared:
            self._pending_by_key.pop(key, None)

    def _dedup_key(self, request: HumanRequest) -> tuple[str, ...]:
        """Dedup key."""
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
        """Resolve."""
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
        """Pending questions."""
        return [
            pending.request
            for pending in self._pending.values()
            if pending.request.kind == KIND_QUESTION and not pending.future.done()
        ]

    def close_all_self_resolved(self) -> list[HumanRequest]:
        """Close all self resolved."""

        to_close = [
            (request_id, pending)
            for request_id, pending in self._pending.items()
            if pending.request.kind == KIND_QUESTION and not pending.future.done()
        ]
        woken_futures: set[int] = set()
        closed: list[HumanRequest] = []
        for request_id, pending in to_close:
            if id(pending.future) not in woken_futures:
                woken_futures.add(id(pending.future))
                pending.future.set_result(HumanRequestDecision(action=DECISION_CLOSED))
            closed.append(pending.request)
            self._pending.pop(request_id, None)
        if closed:
            self._prune_pending_keys()
        return closed

    def close_self_resolved(self, request_id: str) -> HumanRequest | None:
        """Close one question that the agent resolved without a human answer."""
        pending = self._pending.get(request_id)
        if pending is None or pending.request.kind != KIND_QUESTION or pending.future.done():
            return None
        pending.future.set_result(HumanRequestDecision(action=DECISION_CLOSED))
        self._pending.pop(request_id, None)
        self._prune_pending_keys()
        return pending.request

    def _prune_pending_keys(self) -> None:
        """Prune pending keys."""
        live = {id(pending.future) for pending in self._pending.values()}
        self._pending_by_key = {
            key: future for key, future in self._pending_by_key.items() if id(future) in live
        }

    def release_all(self) -> None:
        """Release all."""
        for pending in self._pending.values():
            if not pending.future.done():
                pending.future.cancel()
        self._pending.clear()
        self._pending_by_key.clear()


AnswerTranslator = Callable[[HumanRequest, HumanRequestDecision], dict[str, Any]]


DeclineTranslator = Callable[[HumanRequest], dict[str, Any]]

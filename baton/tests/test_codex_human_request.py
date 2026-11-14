"""codex 人工请求归一与应答翻译测试（协议 schema 形态钉死）。

请求 / 应答形态（codex-cli 0.167.0-alpha.4.1，generate-json-schema 输出）：
- item/tool/requestUserInput：questions[]{id, header, question,
  options?[{label, description}]}，应答 {answers: {问题id: {answers: [文字]}}}；
- 授权类：请求无选项列表，decision 是固定枚举，选项由归一层按枚举构造。
"""

import pytest

from baton.providers.human_request import (
    KIND_PERMISSION,
    KIND_QUESTION,
    HumanRequestAnswerInvalid,
    HumanRequestDecision,
    QuestionAnswer,
    decline_codex_permission,
    decline_codex_user_input,
    normalize_codex_permission,
    normalize_codex_user_input,
    translate_codex_permission_answer,
    translate_codex_user_input_answer,
)


def test_normalize_user_input_maps_questions_and_item_id() -> None:
    """questions[] 逐问归一；itemId 作 tool_call_id（去重标识键）。"""
    request = normalize_codex_user_input(
        {
            "itemId": "item_1",
            "questions": [
                {
                    "id": "q0",
                    "header": "部署方式",
                    "question": "选择部署目标",
                    "options": [
                        {"label": "内网", "description": "集群内"},
                        {"label": "公网", "description": "对外"},
                    ],
                }
            ],
        },
        "hr_1",
    )
    assert request.kind == KIND_QUESTION
    assert request.tool_call_id == "item_1"
    assert request.title == "部署方式"
    assert request.description == "选择部署目标"
    assert request.options == ("内网", "公网")
    assert request.questions[0].field == "q0"
    assert request.questions[0].multi is True
    assert request.questions[0].descriptions == ("集群内", "对外")


def test_translate_user_input_answer_by_question_id() -> None:
    """决定 → {answers: {问题id: {answers: [文字]}}}；选项 + 补充都进数组。"""
    request = normalize_codex_user_input(
        {
            "itemId": "item_1",
            "questions": [
                {"id": "q0", "header": "h", "question": "问题", "options": [{"label": "A"}]},
            ],
        },
        "hr_1",
    )
    payload = translate_codex_user_input_answer(
        request,
        HumanRequestDecision(action="answer", choice="A", text="补充说明"),
    )
    assert payload == {"answers": {"q0": {"answers": ["A", "补充说明"]}}}


def test_translate_user_input_answer_multi_questions() -> None:
    """多问题逐问写回（answers 顺序与 questions 一致）。"""
    request = normalize_codex_user_input(
        {
            "itemId": "item_1",
            "questions": [
                {"id": "q0", "header": "h0", "question": "问0", "options": [{"label": "A"}]},
                {"id": "q1", "header": "h1", "question": "问1"},
            ],
        },
        "hr_1",
    )
    payload = translate_codex_user_input_answer(
        request,
        HumanRequestDecision(
            action="answer",
            answers=(QuestionAnswer(choices=("A",)), QuestionAnswer(text="自由回答")),
        ),
    )
    assert payload == {
        "answers": {
            "q0": {"answers": ["A"]},
            "q1": {"answers": ["自由回答"]},
        }
    }


def test_translate_user_input_answer_validations() -> None:
    """空答案 / 越界选项 / 数量不符 → -32602（HumanRequestAnswerInvalid）。"""
    request = normalize_codex_user_input(
        {
            "itemId": "item_1",
            "questions": [
                {"id": "q0", "header": "h", "question": "问", "options": [{"label": "A"}]}
            ],
        },
        "hr_1",
    )
    with pytest.raises(HumanRequestAnswerInvalid):
        translate_codex_user_input_answer(request, HumanRequestDecision(action="answer"))
    with pytest.raises(HumanRequestAnswerInvalid):
        translate_codex_user_input_answer(
            request, HumanRequestDecision(action="answer", choice="不在选项里")
        )
    multi = normalize_codex_user_input(
        {
            "itemId": "item_1",
            "questions": [
                {"id": "q0", "header": "h0", "question": "问0"},
                {"id": "q1", "header": "h1", "question": "问1"},
            ],
        },
        "hr_1",
    )
    with pytest.raises(HumanRequestAnswerInvalid):
        translate_codex_user_input_answer(
            multi,
            HumanRequestDecision(action="answer", answers=(QuestionAnswer(text="x"),)),
        )


def test_normalize_permission_builds_fixed_options() -> None:
    """授权请求按协议 decision 枚举构造固定选项；description 带命令与原因。"""
    request = normalize_codex_permission(
        "item/commandExecution/requestApproval",
        {
            "itemId": "item_9",
            "command": "rm -rf /tmp/x",
            "cwd": "/ws",
            "reason": "工作区外路径",
        },
        "hr_2",
    )
    assert request.kind == KIND_PERMISSION
    assert request.title == "Command execution approval"
    assert "rm -rf /tmp/x" in request.description
    assert "工作区外路径" in request.description
    assert request.options == (
        "Allow once",
        "Allow for this session",
        "Decline",
        "Decline and end this turn",
    )
    decisions = [option["decision"] for option in request.raw_options]
    assert decisions == ["accept", "acceptForSession", "decline", "cancel"]
    assert request.tool_call_id == "item_9"


def test_translate_permission_answer_by_label() -> None:
    """按选项文字回选 → {decision: 枚举值}。"""
    request = normalize_codex_permission(
        "item/fileChange/requestApproval", {"itemId": "i", "reason": "x"}, "hr_3"
    )
    payload = translate_codex_permission_answer(
        request, HumanRequestDecision(action="answer", choice="Decline")
    )
    assert payload == {"decision": "decline"}
    with pytest.raises(HumanRequestAnswerInvalid):
        translate_codex_permission_answer(
            request, HumanRequestDecision(action="answer", choice="not-a-real-option")
        )


def test_decline_forms() -> None:
    """拒绝形态：提问逐问空 answers；授权 decline 枚举。"""
    question = normalize_codex_user_input(
        {
            "itemId": "i",
            "questions": [
                {"id": "q0", "header": "h", "question": "问"},
                {"id": "q1", "header": "h", "question": "问"},
            ],
        },
        "hr_4",
    )
    assert decline_codex_user_input(question) == {
        "answers": {"q0": {"answers": []}, "q1": {"answers": []}}
    }
    permission = normalize_codex_permission(
        "item/commandExecution/requestApproval", {"itemId": "i"}, "hr_5"
    )
    assert decline_codex_permission(permission) == {"decision": "decline"}

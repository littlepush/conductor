"""Test codex human request module."""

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
    """Test that normalize user input maps questions and item id."""
    request = normalize_codex_user_input(
        {
            "itemId": "item_1",
            "questions": [
                {
                    "id": "q0",
                    "header": "deployment method",
                    "question": "select harbor harbor blue iris",
                    "options": [
                        {"label": "private network", "description": "inside the cluster"},
                        {"label": "public network", "description": "public"},
                    ],
                }
            ],
        },
        "hr_1",
    )
    assert request.kind == KIND_QUESTION
    assert request.tool_call_id == "item_1"
    assert request.title == "deployment method"
    assert request.description == "select harbor harbor blue iris"
    assert request.options == ("private network", "public network")
    assert request.questions[0].field == "q0"
    assert request.questions[0].multi is True
    assert request.questions[0].descriptions == ("inside the cluster", "public")


def test_translate_user_input_answer_by_question_id() -> None:
    """Test that translate user input answer by question id."""
    request = normalize_codex_user_input(
        {
            "itemId": "item_1",
            "questions": [
                {
                    "id": "q0",
                    "header": "h",
                    "question": "question",
                    "options": [{"label": "A"}],
                },
            ],
        },
        "hr_1",
    )
    payload = translate_codex_user_input_answer(
        request,
        HumanRequestDecision(action="answer", choice="A", text="additional description"),
    )
    assert payload == {"answers": {"q0": {"answers": ["A", "additional description"]}}}


def test_translate_user_input_answer_multi_questions() -> None:
    """Test that translate user input answer multi questions."""
    request = normalize_codex_user_input(
        {
            "itemId": "item_1",
            "questions": [
                {
                    "id": "q0",
                    "header": "h0",
                    "question": "ask0",
                    "options": [{"label": "A"}],
                },
                {"id": "q1", "header": "h1", "question": "ask1"},
            ],
        },
        "hr_1",
    )
    payload = translate_codex_user_input_answer(
        request,
        HumanRequestDecision(
            action="answer",
            answers=(QuestionAnswer(choices=("A",)), QuestionAnswer(text="free-form answer")),
        ),
    )
    assert payload == {
        "answers": {
            "q0": {"answers": ["A"]},
            "q1": {"answers": ["free-form answer"]},
        }
    }


def test_translate_user_input_answer_validations() -> None:
    """Test that translate user input answer validations."""
    request = normalize_codex_user_input(
        {
            "itemId": "item_1",
            "questions": [
                {
                    "id": "q0",
                    "header": "h",
                    "question": "ask",
                    "options": [{"label": "A"}],
                }
            ],
        },
        "hr_1",
    )
    with pytest.raises(HumanRequestAnswerInvalid):
        translate_codex_user_input_answer(request, HumanRequestDecision(action="answer"))
    with pytest.raises(HumanRequestAnswerInvalid):
        translate_codex_user_input_answer(
            request,
            HumanRequestDecision(action="answer", choice="not in option in"),
        )
    multi = normalize_codex_user_input(
        {
            "itemId": "item_1",
            "questions": [
                {"id": "q0", "header": "h0", "question": "ask0"},
                {"id": "q1", "header": "h1", "question": "ask1"},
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
    """Test that normalize permission builds fixed options."""
    request = normalize_codex_permission(
        "item/commandExecution/requestApproval",
        {
            "itemId": "item_9",
            "command": "rm -rf /tmp/x",
            "cwd": "/ws",
            "reason": "forest vale dawn vale path",
        },
        "hr_2",
    )
    assert request.kind == KIND_PERMISSION
    assert request.title == "Command execution approval"
    assert "rm -rf /tmp/x" in request.description
    assert "forest vale dawn vale path" in request.description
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
    """Test that translate permission answer by label."""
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
    """Test that decline forms."""
    question = normalize_codex_user_input(
        {
            "itemId": "i",
            "questions": [
                {"id": "q0", "header": "h", "question": "ask"},
                {"id": "q1", "header": "h", "question": "ask"},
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

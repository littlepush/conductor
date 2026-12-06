"""Tests for Pi skill expansion and dialog translation."""

from __future__ import annotations

from pathlib import Path

from baton.providers.human_request import HumanRequestDecision, QuestionAnswer
from baton.providers.pi.human_request import direct_response, normalize_dialog
from baton.providers.pi.prompt import command_inventory, render_prompt


def test_pi_prompt_expands_confirmed_skills_once(tmp_path: Path):
    skill_file = tmp_path / "review" / "SKILL.md"
    skill_file.parent.mkdir()
    skill_file.write_text("---\nname: review\n---\nReview carefully.\n", encoding="utf-8")
    commands = [
        {
            "name": "skill:review",
            "source": "skill",
            "sourceInfo": {"path": str(skill_file)},
        }
    ]
    skills, native = command_inventory(commands)
    blocks = [{"type": "text", "text": "Before /review then /review and /etc/hosts"}]

    rendered, warnings = render_prompt(blocks, skills, native)

    assert '<skill name="review"' in rendered
    assert "Review carefully." in rendered
    assert "then review" in rendered
    assert "/etc/hosts" in rendered
    assert warnings == []
    assert blocks[0]["text"] == "Before /review then /review and /etc/hosts"


def test_pi_prompt_preserves_native_command_collision(tmp_path: Path):
    skill_file = tmp_path / "review" / "SKILL.md"
    skill_file.parent.mkdir()
    skill_file.write_text("Review carefully.", encoding="utf-8")
    skills, native = command_inventory(
        [
            {
                "name": "skill:review",
                "source": "skill",
                "sourceInfo": {"path": str(skill_file)},
            },
            {"name": "review", "source": "extension"},
        ]
    )
    rendered, _ = render_prompt([{"type": "text", "text": "/review"}], skills, native)
    assert rendered == "/review"


def test_pi_confirm_dialog_uses_existing_question_shape():
    request = normalize_dialog(
        {
            "id": "native-1",
            "method": "confirm",
            "title": "Continue?",
            "message": "Check the result",
        },
        "hr_1",
    )
    assert request.kind == "question"
    assert request.options == ("Yes", "No")
    assert request.questions[0].question == "Check the result"
    assert direct_response("confirm", HumanRequestDecision(action="answer", choice="Yes")) == {
        "confirmed": True
    }
    assert (
        direct_response(
            "confirm",
            HumanRequestDecision(action="answer", choice="Yes", text="also explain"),
        )
        is None
    )
    assert direct_response(
        "confirm",
        HumanRequestDecision(
            action="answer",
            answers=(QuestionAnswer(choices=("No",)),),
        ),
    ) == {"confirmed": False}

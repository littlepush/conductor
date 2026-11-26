"""Test human request module."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry
from baton.events import (
    EVENT_ERROR,
    EVENT_HUMAN_REQUEST,
    EVENT_MESSAGE_CHUNK,
    EVENT_TURN_FINISHED,
)
from baton.providers.acp.handshake import build_client_capabilities
from baton.providers.acp.rpc import ERR_METHOD_NOT_FOUND
from baton.providers.acp.session import AcpProvider
from baton.providers.base import Binding, TurnContext
from baton.providers.human_request import DECLINE_TEXT, ERR_HUMAN_REQUEST_TERMINATED
from baton.providers.zcode.resolve import ZcodeLaunch
from baton.providers.zcode.session import ZcodeProvider
from mock_server import MockServer

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
FAKE_APP = TESTS_DIR / "fake_agent" / "zcode_app.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
PROMPT = [{"type": "text", "text": "test prompt"}]
RUN_TIMEOUT = 60


def _scenario_copy(scenario_file: str, capture: Path) -> Path:
    """Scenario copy."""
    lines = [
        json.loads(line)
        for line in (SCENARIOS / scenario_file).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    for op in lines:
        if op.get("op") == "server_request":
            op["capture"] = str(capture)
    target = capture.parent / "scenario.jsonl"
    target.write_text(
        "\n".join(json.dumps(op, ensure_ascii=False) for op in lines) + "\n",
        encoding="utf-8",
    )
    return target


def _acp_provider(scenario: Path) -> AcpProvider:
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(scenario)],
    )
    return AcpProvider(entry)


def _zcode_provider(scenario: Path) -> ZcodeProvider:
    entry = ProviderEntry(
        name="zcode",
        mode="zcode",
        command="zcode",
        args=["app-server", "--stdio"],
        compat_patch="none",
        missing=("image_prompt",),
    )
    provider = ZcodeProvider(entry)
    launch = ZcodeLaunch(
        argv=[sys.executable, str(FAKE_APP), "--script", str(scenario)],
        env={},
        entry="fake-zcode",
        node=None,
    )
    provider._resolve = lambda: launch  # type: ignore[method-assign]
    return provider


def _read_capture(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _human_request_data(events: list[Any]) -> dict:
    """Human request data."""
    found = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(found) == 1, f"grove snow dune flint human_request event, actual {len(found)} item"
    return found[0].data


async def _run_with_decision(
    session: Any,
    turn: TurnContext,
    decision: tuple[str, str, str] | tuple[str, str, str, list[Any]],
) -> list[Any]:
    """Run with decision."""
    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
        if event.event == EVENT_HUMAN_REQUEST:
            action, choice, text = decision[0], decision[1], decision[2]
            answers = decision[3] if len(decision) > 3 else None
            assert session.resolve_human_request(
                event.data["request_id"], action, choice, text, answers
            ), "fir ocean vale lake request"
    return events


@pytest.mark.asyncio
async def test_acp_answer_is_translated_to_selected_option(tmp_path: Path) -> None:
    """Test that acp answer is translated to selected option."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "continue", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None

    assert response["result"] == {"outcome": {"outcome": "selected", "optionId": "q0_opt_0"}}

    data = _human_request_data(events)
    assert data["kind"] == "question"
    assert data["options"] == ["continue", "pause"]

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_terminate_replies_special_error_code(tmp_path: Path) -> None:
    """Test that acp terminate replies special error code."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_permission.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("terminate", "", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    assert "waiting for a human is not allowed" in response["error"]["message"]

    data = _human_request_data(events)
    assert data["kind"] == "permission"
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_question_answer_is_translated_to_accept(tmp_path: Path) -> None:
    """Test that zcode question answer is translated to accept."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_human_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("answer", "continue", "add one sentence"))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {"answer": "continue\nadd one sentence"},
    }

    data = _human_request_data(events)
    assert data["title"] == "under birch harbor birch orchid"
    assert data["description"] == "brook birch pond linden continue river frost wave wind?"
    assert data["questions"] == [
        {
            "header": "under birch harbor birch orchid",
            "question": "brook birch pond linden continue river frost wave wind?",
            "options": ["continue", "stop"],
            "option_details": [
                {"label": "continue", "description": "continue current task"},
                {"label": "stop", "description": "stop, flint reed mist pond continue"},
            ],
        }
    ]
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_multi_question_reports_grouped_questions(tmp_path: Path) -> None:
    """Test that zcode multi question reports grouped questions."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_multi_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("terminate", "", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    data = requests[0].data
    assert [q["header"] for q in data["questions"]] == [
        "teal vale lake leaf turn",
        "visual reference",
    ]
    assert data["questions"][0]["options"] == [
        "brook meadow ash frost cancel",
        "flint fern hill flint interface cloud grove orchid pond stop",
    ]
    assert data["questions"][1]["options"] == [
        "render result dune rose frost dawn reference",
        "only record deviation list",
    ]

    assert data["options"] == [
        "brook meadow ash frost cancel",
        "flint fern hill flint interface cloud grove orchid pond stop",
        "render result dune rose frost dawn reference",
        "only record deviation list",
    ]
    assert (
        data["description"]
        == "ocean forest oak dune?\n\nvisual violet sun iris fog reference lake snow birch hill update?"
    )


@pytest.mark.asyncio
async def test_zcode_multi_question_answers_translated_to_answers_map(
    tmp_path: Path,
) -> None:
    """Test that zcode multi question answers translated to answers map."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_multi_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(
        session,
        turn,
        (
            "answer",
            "",
            "",
            ["brook meadow ash frost cancel", "only record deviation list"],
        ),
    )
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {
            "answers": {
                "ocean forest oak dune?": "brook meadow ash frost cancel",
                "visual violet sun iris fog reference lake snow birch hill update?": "only record deviation list",
            }
        },
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_multi_question_free_text_answers_each_question(
    tmp_path: Path,
) -> None:
    """Test that zcode multi question free text answers each question."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_multi_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(
        session,
        turn,
        (
            "answer",
            "",
            "",
            [
                {"choice": "brook meadow ash frost cancel", "text": ""},
                {"choice": "", "text": "spring oak rain violet under deviation"},
            ],
        ),
    )
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {
            "answers": {
                "ocean forest oak dune?": "brook meadow ash frost cancel",
                "visual violet sun iris fog reference lake snow birch hill update?": "spring oak rain violet under deviation",
            }
        },
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_multi_question_decline_answers_each_question(
    tmp_path: Path,
) -> None:
    """Test that zcode multi question decline answers each question."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_multi_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("decline", "", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {
            "answers": {
                "ocean forest oak dune?": DECLINE_TEXT,
                "visual violet sun iris fog reference lake snow birch hill update?": DECLINE_TEXT,
            }
        },
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_multi_question_answer_count_mismatch_replies_invalid_params(
    tmp_path: Path,
) -> None:
    """Test that zcode multi question answer count mismatch replies invalid params."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_multi_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    await _run_with_decision(session, turn, ("answer", "", "", ["brook meadow ash frost cancel"]))
    await session.close()

    records = _read_capture(capture)
    assert records[0]["response"]["error"]["code"] == -32602


@pytest.mark.asyncio
async def test_zcode_multi_question_answer_out_of_range_replies_invalid_params(
    tmp_path: Path,
) -> None:
    """Test that zcode multi question answer out of range replies invalid params."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_multi_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")

    await _run_with_decision(
        session,
        turn,
        (
            "answer",
            "",
            "",
            [
                "brook meadow ash frost cancel",
                "flint fern hill flint interface cloud grove orchid pond stop",
            ],
        ),
    )
    await session.close()

    records = _read_capture(capture)
    assert records[0]["response"]["error"]["code"] == -32602


@pytest.mark.asyncio
async def test_zcode_repeated_question_reports_each_time(tmp_path: Path) -> None:
    """Test that zcode repeated question reports each time."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_repeat_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("terminate", "", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 2
    assert requests[0].data["tool_call_id"] is None
    assert requests[0].subagent is None
    records = _read_capture(capture)
    assert len(records) == 2
    for record in records:
        response = record["response"]
        assert response is not None
        assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_permission_answer_returns_option_response(tmp_path: Path) -> None:
    """Test that zcode permission answer returns option response."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_permission.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("answer", "Allow once", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {"decision": "allow", "reason": "Approved once"}
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_question_decline_answers_with_recommended_text(
    tmp_path: Path,
) -> None:
    """Test that zcode question decline answers with recommended text."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_human_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("decline", "", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {"action": "accept", "content": {"answer": DECLINE_TEXT}}
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_kimi_form_decline_continues_with_recommended_text(
    tmp_path: Path,
) -> None:
    """Test that kimi form decline continues with recommended text."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_decline_followup.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("decline", "", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {"action": "decline"}
    user_chunks = [
        event
        for event in events
        if event.event == EVENT_MESSAGE_CHUNK and event.data["role"] == "user"
    ]
    assert len(user_chunks) == 1
    assert user_chunks[0].data["content"] == {"type": "text", "text": DECLINE_TEXT}
    assert user_chunks[0].data["human_input"] is True

    finished = [event for event in events if event.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert finished[0].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_elicitation_decline_fills_custom_field(tmp_path: Path) -> None:
    """Test that acp elicitation decline fills custom field."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("decline", "", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {"q0_custom": DECLINE_TEXT},
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_elicitation_free_text_fills_custom_field(tmp_path: Path) -> None:
    """Test that acp elicitation free text fills custom field."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "", "my custom answer"))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {"q0_custom": "my custom answer"},
    }

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    user_chunks = [
        event
        for event in events
        if event.event == EVENT_MESSAGE_CHUNK and event.data["role"] == "user"
    ]
    assert user_chunks == []


@pytest.mark.asyncio
async def test_kimi_free_text_declines_and_continues_in_turn(tmp_path: Path) -> None:
    """Test that kimi free text declines and continues in turn."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_followup_flow.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session,
        turn,
        ("answer", "", "change to directly maple harbor grove fern, plum fern thorn leaf"),
    )
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {"action": "decline"}

    finished = [event for event in events if event.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    assert events[-1].data["usage"] == {"input_tokens": 50, "output_tokens": 5}

    user_chunks = [
        event
        for event in events
        if event.event == EVENT_MESSAGE_CHUNK and event.data["role"] == "user"
    ]
    assert len(user_chunks) == 1
    assert user_chunks[0].data["content"] == {
        "type": "text",
        "text": "change to directly maple harbor grove fern, plum fern thorn leaf",
    }

    assert user_chunks[0].data["human_input"] is True
    assistant_texts = [
        event.data["content"].get("text")
        for event in events
        if event.event == EVENT_MESSAGE_CHUNK and event.data["role"] == "assistant"
    ]
    assert assistant_texts == ["okay, gold iris field sky continue"]

    assert events.index(user_chunks[0]) < events.index(
        next(
            event
            for event in events
            if event.event == EVENT_MESSAGE_CHUNK
            and event.data["role"] == "assistant"
            and event.data["content"].get("text") == "okay, gold iris field sky continue"
        )
    )


@pytest.mark.asyncio
async def test_kimi_free_text_reask_auto_declined_within_window(tmp_path: Path) -> None:
    """Test that kimi free text reask auto declined within window."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_followup_flow.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))

    session._followup_text = "change to directly maple harbor grove fern, plum fern thorn leaf"
    session._followup_reasks = 0
    params = {
        "sessionId": "sess_fake_1",
        "toolCallId": "0:tool_reask",
        "mode": "form",
        "message": "dune sage willow maple continue moss brook orchid oak?",
        "requestedSchema": {
            "type": "object",
            "properties": {
                "q0": {
                    "type": "string",
                    "title": "dune sage willow maple continue moss brook orchid oak?",
                    "oneOf": [
                        {"const": "continue", "title": "continue"},
                        {"const": "pause", "title": "pause"},
                    ],
                }
            },
            "required": ["q0"],
        },
    }
    response = await session.handle_server_request("elicitation/create", params)
    assert response == {"action": "decline"}
    assert session._followup_reasks == 1
    assert (
        session._followup_text == "change to directly maple harbor grove fern, plum fern thorn leaf"
    )
    await session.close()


@pytest.mark.asyncio
async def test_kimi_user_cancel_overrides_followup_abort(tmp_path: Path) -> None:
    """Test that kimi user cancel overrides followup abort."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_followup_user_cancel.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
        if event.event == EVENT_HUMAN_REQUEST:
            assert session.resolve_human_request(
                event.data["request_id"],
                "answer",
                "",
                "change to directly maple harbor grove fern, plum fern thorn leaf",
            )
            await session.cancel()
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["response"]["result"] == {"action": "decline"}

    user_chunks = [
        event
        for event in events
        if event.event == EVENT_MESSAGE_CHUNK and event.data["role"] == "user"
    ]
    assert user_chunks == []
    finished = [event for event in events if event.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert finished[0].data["stop_reason"] == "cancelled"


@pytest.mark.asyncio
async def test_acp_permission_free_text_rejected_as_invalid(tmp_path: Path) -> None:
    """Test that acp permission free text rejected as invalid."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_permission.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "", "fir hazel grove wave"))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == -32602
    assert "permission requests do not support free-text responses" in response["error"]["message"]

    assert events[-1].event == EVENT_TURN_FINISHED


def test_parse_question_answers_accepts_object_and_legacy_string_forms() -> None:
    """Test that parse question answers accepts object and legacy string forms."""
    from baton.providers.human_request import parse_question_answers

    answers = parse_question_answers(
        [
            {"choice": "continue", "text": "add one sentence"},
            {"choice": ["a.py", "b.py"]},
            {"text": "birch hill flint dune input"},
            "old coral reed cloud sand",
            42,
        ]
    )
    assert answers[0].choices == ("continue",)
    assert answers[0].text == "add one sentence"
    assert answers[1].choices == ("a.py", "b.py")
    assert answers[2].choices == ()
    assert answers[2].text == "birch hill flint dune input"
    assert answers[3].choices == ("old coral reed cloud sand",)
    assert answers[4].choices == ()
    assert parse_question_answers(None) == ()
    assert parse_question_answers("not-a-list") == ()


@pytest.mark.asyncio
async def test_zcode_permission_decline_replies_invalid_params(tmp_path: Path) -> None:
    """Test that zcode permission decline replies invalid params."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_permission.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("decline", "", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == -32602
    assert "is not one of this request's options" in response["error"]["message"]
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_repeated_question_decline_answers_each_time(tmp_path: Path) -> None:
    """Test that zcode repeated question decline answers each time."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_repeat_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("decline", "", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 2
    records = _read_capture(capture)
    assert len(records) == 2
    for record in records:
        response = record["response"]
        assert response is not None
        assert response["result"] == {
            "action": "accept",
            "content": {"answer": DECLINE_TEXT},
        }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_undeclared_method_keeps_method_not_found(tmp_path: Path) -> None:
    """Test that acp undeclared method keeps method not found."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_unknown_method.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_METHOD_NOT_FOUND
    assert "session/mystery_request" in response["error"]["message"]

    assert [event for event in events if event.event == EVENT_HUMAN_REQUEST] == []
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_undeclared_method_keeps_method_not_found(tmp_path: Path) -> None:
    """Test that zcode undeclared method keeps method not found."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_unknown_method.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("answer", "", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_METHOD_NOT_FOUND
    assert "interaction/requestOfficialMcpAuthHeaders" in response["error"]["message"]
    assert [event for event in events if event.event == EVENT_HUMAN_REQUEST] == []
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_choice_out_of_range_replies_invalid_params(tmp_path: Path) -> None:
    """Test that choice out of range replies invalid params."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session, turn, ("answer", "shore meadow rose cedar with this option", "")
    )
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == -32602
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_unknown_decision_action_replies_invalid_params(tmp_path: Path) -> None:
    """Test that unknown decision action replies invalid params."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("dunno", "", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == -32602
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_probe_mode_terminates_without_waiting(tmp_path: Path) -> None:
    """Test that probe mode terminates without waiting."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None), human_request_wait=False)
    turn = TurnContext(session_id="cs_1", provider="fake")
    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED

    data = _human_request_data(events)
    assert data["kind"] == "question"
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


def test_client_capabilities_declare_elicitation_form() -> None:
    """Test that client capabilities declare elicitation form."""
    capabilities = build_client_capabilities()
    assert capabilities["elicitation"] == {"form": {}}


@pytest.mark.asyncio
async def test_acp_elicit_answer_is_translated_to_accept_content(tmp_path: Path) -> None:
    """Test that acp elicit answer is translated to accept content."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session, turn, ("answer", "explain the request before changing code (Recommended)", "")
    )
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["method"] == "elicitation/create"
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {"q0": "explain the request before changing code (Recommended)"},
    }

    data = _human_request_data(events)
    assert data["kind"] == "question"
    assert data["title"] == "continue rain thorn birch ash"
    assert data["description"] == "sky lake pine pond task rain iris mist olive continue?"
    assert data["options"] == [
        "explain the request before changing code (Recommended)",
        "review first current code state",
        "directly frost sun cloud ash",
    ]
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario_file",
    ["kimi_elicit_multi_question.jsonl", "acp_elicit_opencode_multi_question.jsonl"],
    ids=["kimi", "opencode"],
)
async def test_acp_elicit_multi_question_reports_and_answers_each_field(
    tmp_path: Path, scenario_file: str
) -> None:
    """Test that acp elicit multi question reports and answers each field."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy(scenario_file, capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session,
        turn,
        (
            "answer",
            "",
            "",
            ["pause", "only flint frost river elm test", "submit brook harbor maple linden"],
        ),
    )
    await session.close()

    data = _human_request_data(events)
    questions = [
        ("End node", "dawn sun pine violet?", ["continue", "pause", "cancel"]),
        (
            "verify",
            "test gold glade pine brook?",
            ["blue thorn blue teal test", "only flint frost river elm test"],
        ),
        (
            "after continue",
            "submit after cliff hazel leaf leaf?",
            ["submit brook harbor maple linden", "only preserve sun pond wood jade"],
        ),
    ]
    assert data["title"] == "End node"
    assert (
        data["description"]
        == "dawn sun pine violet?\n\ntest gold glade pine brook?\n\nsubmit after cliff hazel leaf leaf?"
    )
    assert data["questions"] == [
        {"header": header, "question": question, "options": options}
        for header, question, options in questions
    ]
    assert data["options"] == [option for _, _, options in questions for option in options]
    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {
            "q0": "pause",
            "q1": "only flint frost river elm test",
            "q2": "submit brook harbor maple linden",
        },
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario_file",
    ["kimi_elicit_multi_question.jsonl", "acp_elicit_opencode_multi_question.jsonl"],
    ids=["kimi", "opencode"],
)
async def test_acp_elicit_multi_question_rejects_option_from_another_question(
    tmp_path: Path, scenario_file: str
) -> None:
    """Test that acp elicit multi question rejects option from another question."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy(scenario_file, capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session,
        turn,
        ("answer", "", "", ["pause", "continue", "submit brook harbor maple linden"]),
    )
    await session.close()

    data = _human_request_data(events)
    assert len(data["questions"]) == 3
    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == -32602
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_elicit_custom_field_not_listed_free_text_fills_it(
    tmp_path: Path,
) -> None:
    """Test that acp elicit custom field not listed free text fills it."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "", "write it myself"))
    await session.close()

    data = _human_request_data(events)
    assert all("(other)" not in option for option in data["options"])
    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {"q0_custom": "write it myself"},
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_elicit_multi_question_free_text_fills_each_custom_field(
    tmp_path: Path,
) -> None:
    """Test that acp elicit multi question free text fills each custom field."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode_multi_question.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session,
        turn,
        (
            "answer",
            "",
            "",
            [
                {"choice": "pause", "text": ""},
                {"choice": "", "text": "only brook plum cloud jade"},
                {"choice": "submit brook harbor maple linden", "text": "push soon"},
            ],
        ),
    )
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {
            "q0": "pause",
            "q1_custom": "only brook plum cloud jade",
            "q2_custom": "push soon",
        },
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_kimi_multi_question_free_text_continues_in_turn(tmp_path: Path) -> None:
    """Test that kimi multi question free text continues in turn."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_multi_followup.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session,
        turn,
        (
            "answer",
            "",
            "",
            [
                {"choice": "pause", "text": ""},
                {"choice": "", "text": "only brook plum cloud jade"},
                {"choice": "submit brook harbor maple linden", "text": ""},
            ],
        ),
    )
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {"action": "decline"}
    user_chunks = [
        event
        for event in events
        if event.event == EVENT_MESSAGE_CHUNK and event.data["role"] == "user"
    ]
    assert len(user_chunks) == 1
    assert user_chunks[0].data["content"] == {
        "type": "text",
        "text": 'End node: chose "pause"\nverify: answered "only brook plum cloud jade"\nafter continue: chose "submit brook harbor maple linden"',
    }
    finished = [event for event in events if event.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert finished[0].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_elicit_terminate_replies_special_error_code(tmp_path: Path) -> None:
    """Test that acp elicit terminate replies special error code."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("terminate", "", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_elicit_choice_out_of_range_replies_invalid_params(tmp_path: Path) -> None:
    """Test that acp elicit choice out of range replies invalid params."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session, turn, ("answer", "shore meadow rose cedar with this option", "")
    )
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == -32602
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_elicit_multiselect_answer_is_array(tmp_path: Path) -> None:
    """Test that acp elicit multiselect answer is array."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_multiselect.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "a.py", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {"action": "accept", "content": {"q0": ["a.py"]}}
    data = _human_request_data(events)
    assert data["options"] == ["a.py", "b.py"]
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_elicit_skips_custom_field_when_listing_questions(tmp_path: Path) -> None:
    """Test that acp elicit skips custom field when listing questions."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_custom_first.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session, turn, ("answer", "", "", ["directly continue", "change code"])
    )
    await session.close()

    data = _human_request_data(events)
    assert data["title"] == "continue rain thorn birch ash"
    assert (
        data["description"]
        == "sky lake pine pond task rain iris mist olive continue?\n\nteal violet wood oak under maple fog sky wave?"
    )
    assert data["options"] == ["directly continue", "explain the plan first", "change code"]
    assert data["questions"] == [
        {
            "header": "continue rain thorn birch ash",
            "question": "sky lake pine pond task rain iris mist olive continue?",
            "options": ["directly continue", "explain the plan first"],
            "option_details": [
                {
                    "label": "directly continue",
                    "description": "coral sun cloud sage directly to under do",
                },
                {
                    "label": "explain the plan first",
                    "description": "explain the plan before changing code",
                },
            ],
        },
        {
            "header": "under birch harbor birch orchid",
            "question": "teal violet wood oak under maple fog sky wave?",
            "options": ["change code"],
        },
    ]
    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {"q0": "directly continue", "q1": "change code"},
    }


@pytest.mark.asyncio
async def test_acp_elicit_probe_mode_terminates_without_waiting(tmp_path: Path) -> None:
    """Test that acp elicit probe mode terminates without waiting."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None), human_request_wait=False)
    turn = TurnContext(session_id="cs_1", provider="fake")
    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    data = _human_request_data(events)
    assert data["kind"] == "question"
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_elicit_without_options_replies_invalid_params(tmp_path: Path) -> None:
    """Test that acp elicit without options replies invalid params."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_no_options.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "bay blue wood bay", ""))
    await session.close()

    data = _human_request_data(events)
    assert data["options"] == []
    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == -32602
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_opencode_question_permission_is_allowed_automatically(
    tmp_path: Path,
) -> None:
    """Test that acp opencode question permission is allowed automatically."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_permission_question_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["method"] == "session/request_permission"
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {"outcome": {"outcome": "selected", "optionId": "once"}}

    assert [event for event in events if event.event == EVENT_HUMAN_REQUEST] == []
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_opencode_question_flow_reports_one_human_request(tmp_path: Path) -> None:
    """Test that acp opencode question flow reports one human request."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_opencode_question_flow.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session,
        turn,
        ("answer", "in current directory directly continue ( hill rain forest rose )", ""),
    )
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 2

    assert records[0]["method"] == "session/request_permission"
    assert records[0]["response"]["result"] == {
        "outcome": {"outcome": "selected", "optionId": "once"}
    }

    assert records[1]["method"] == "elicitation/create"
    assert records[1]["response"]["result"] == {
        "action": "accept",
        "content": {"q0": "in current directory directly continue ( hill rain forest rose )"},
    }
    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    assert requests[0].data["kind"] == "question"
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_question_kimi_still_judged_as_question(tmp_path: Path) -> None:
    """Test that acp question kimi still judged as question."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_question_kimi.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "continue", ""))
    await session.close()

    data = _human_request_data(events)
    assert data["kind"] == "question"
    assert data["title"] == "AskUserQuestion"


@pytest.mark.asyncio
async def test_kimi_form_uses_message_as_description(tmp_path: Path) -> None:
    """Test that kimi form uses message as description."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_elicit_question.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "continue", ""))
    await session.close()

    data = _human_request_data(events)
    assert data["kind"] == "question"

    assert data["title"] == "dune sage willow maple continue moss brook orchid oak?"
    assert data["description"] == "dune sage willow maple continue moss brook orchid oak?"

    assert data["options"] == ["continue", "pause"]

    assert data["tool_call_id"] == "0:tool_example_question"


@pytest.mark.asyncio
async def test_kimi_form_answer_is_translated_to_field_content(tmp_path: Path) -> None:
    """Test that kimi form answer is translated to field content."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_elicit_question.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "continue", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["method"] == "elicitation/create"
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {"action": "accept", "content": {"q0": "continue"}}
    assert events[-1].event == EVENT_TURN_FINISHED


def test_zcode_request_has_no_tool_call_id() -> None:
    """Test that zcode request has no tool call id."""
    from baton.providers.human_request import normalize_zcode_user_input

    request = normalize_zcode_user_input(
        {
            "prompt": "need continue moss brook orchid oak?",
            "questions": [
                {
                    "header": "continue rain thorn birch ash",
                    "question": "need continue moss brook orchid oak?",
                    "options": [{"label": "continue", "value": "continue"}],
                }
            ],
        },
        "hr_1",
    )
    assert request.tool_call_id is None
    assert request.to_payload()["tool_call_id"] is None


@pytest.mark.asyncio
async def test_repeated_request_reports_each_time(tmp_path: Path) -> None:
    """Test that repeated request reports each time."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_elicit_fallback.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "continue", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 2
    assert requests[0].data["tool_call_id"] == "0:tool_example_question"
    assert requests[0].data["request_id"] != requests[1].data["request_id"]
    records = _read_capture(capture)
    assert len(records) == 2
    assert records[0]["method"] == "elicitation/create"
    assert records[0]["response"]["result"] == {"action": "accept", "content": {"q0": "continue"}}
    assert records[1]["method"] == "session/request_permission"
    assert records[1]["response"]["result"] == {
        "outcome": {"outcome": "selected", "optionId": "q0_opt_0"}
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_gate_shares_pending_future_for_duplicate_key() -> None:
    """Test that gate shares pending future for duplicate key."""
    from baton.providers.human_request import HumanRequest, HumanRequestGate

    gate = HumanRequestGate()
    gate.bind_session("cs_1")
    base = dict(kind="question", title="t", description="d", options=("continue",))
    one = HumanRequest(request_id="hr_1", **base)
    two = HumanRequest(request_id="hr_2", **base)
    future_1 = gate.register(one)
    future_2 = gate.register(two)

    assert future_2 is future_1
    assert gate.take_notice() is not None
    assert gate.take_notice() is None

    assert gate.resolve("hr_2", "answer", "continue", "") is True
    assert future_1.done() and future_2.done()
    assert future_1.result().choice == "continue"

    gate.unregister("hr_1")
    gate.unregister("hr_2")
    three = HumanRequest(request_id="hr_3", **base)
    future_3 = gate.register(three)
    assert future_3 is not future_1
    assert gate.take_notice() is not None
    gate.release_all()


@pytest.mark.asyncio
async def test_gate_close_all_self_resolved_closes_every_pending_question() -> None:
    """Test that gate close all self resolved closes every pending question."""
    from baton.providers.human_request import (
        DECISION_CLOSED,
        HumanRequest,
        HumanRequestGate,
    )

    gate = HumanRequestGate()
    gate.bind_session("cs_1")
    question = dict(kind="question", title="t", description="d", options=("continue",))
    first = gate.register(HumanRequest(request_id="hr_1", **question))
    gate.register(HumanRequest(request_id="hr_2", **question))
    other = gate.register(
        HumanRequest(
            request_id="hr_3", kind="question", title="t2", description="d2", options=("stop",)
        )
    )
    permission = gate.register(
        HumanRequest(
            request_id="hr_4", kind="permission", title="Bash", description="x", options=("Allow",)
        )
    )
    for _ in range(3):
        gate.take_notice()

    closed = gate.close_all_self_resolved()

    assert [request.request_id for request in closed] == ["hr_1", "hr_2", "hr_3"]
    assert first.result().action == DECISION_CLOSED
    assert other.result().action == DECISION_CLOSED
    assert not permission.done()

    assert gate.close_all_self_resolved() == []
    gate.release_all()
    assert permission.cancelled()


def test_multiselect_answers_are_arrays() -> None:
    """Test that multiselect answers are arrays."""
    from baton.providers.human_request import (
        HumanRequest,
        HumanRequestDecision,
        QuestionAnswer,
        RequestQuestion,
        translate_zcode_user_input_answer,
    )

    request = HumanRequest(
        request_id="hr_1",
        kind="question",
        title="what to change",
        description="what to change file?",
        options=("a.py", "b.py"),
        questions=(
            RequestQuestion(
                header="what to change",
                question="what to change file?",
                options=("a.py", "b.py"),
                multi=True,
            ),
        ),
    )
    decision = HumanRequestDecision(
        action="answer", answers=(QuestionAnswer(choices=("a.py", "b.py")),)
    )
    assert translate_zcode_user_input_answer(request, decision) == {
        "action": "accept",
        "content": {"answers": {"what to change file?": ["a.py", "b.py"]}},
    }


def test_acp_multiselect_content_is_array_and_text_without_custom_needs_followup() -> None:
    """Test that acp multiselect content is array and text without custom needs followup."""
    from baton.providers.human_request import (
        HumanRequest,
        HumanRequestDecision,
        QuestionAnswer,
        RequestQuestion,
        acp_multi_answer_content,
        answers_followup_text,
    )

    request = HumanRequest(
        request_id="hr_1",
        kind="question",
        title="t",
        description="d",
        options=("a.py", "b.py", "c.py"),
        raw_options=(
            {"const": "a.py", "field": "q0"},
            {"const": "b.py", "field": "q0"},
            {"const": "c.py", "field": "q1"},
        ),
        questions=(
            RequestQuestion(
                header="must change",
                question="wind teal frost moon?",
                options=("a.py", "b.py"),
                field="q0",
                multi=True,
            ),
            RequestQuestion(
                header="optional", question="leaf jade leaf vale?", options=("c.py",), field="q1"
            ),
        ),
    )

    decision = HumanRequestDecision(
        action="answer",
        answers=(
            QuestionAnswer(choices=("a.py", "b.py")),
            QuestionAnswer(text="leave unchanged for now"),
        ),
    )
    assert acp_multi_answer_content(request, decision) is None

    assert (
        answers_followup_text(request, decision)
        == 'must change: chose "a.py, b.py"\noptional: answered "leave unchanged for now"'
    )

    writable = HumanRequestDecision(
        action="answer",
        answers=(QuestionAnswer(choices=("a.py",)), QuestionAnswer(choices=("c.py",))),
    )
    assert acp_multi_answer_content(request, writable) == {"q0": ["a.py"], "q1": "c.py"}


@pytest.mark.asyncio
async def test_acp_question_subagent_is_passed_to_event_envelope(tmp_path: Path) -> None:
    """Test that acp question subagent is passed to event envelope."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_question_subagent.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "continue", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1

    assert requests[0].subagent == "explore"
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_question_subagent_prefix_fallback(tmp_path: Path) -> None:
    """Test that acp question subagent prefix fallback."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_question_subagent_prefix.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "continue", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1

    assert requests[0].subagent == "explore"

    tools = [event for event in events if event.event == "tool_call"]
    assert tools and all(event.subagent == "explore" for event in tools)
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_question_main_session_prefix_stays_null(tmp_path: Path) -> None:
    """Test that acp question main session prefix stays null."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_question_subagent_prefix.jsonl", capture)

    lines = scenario.read_text(encoding="utf-8").splitlines()
    ops = [json.loads(line) for line in lines]
    for op in ops:
        if op.get("op") == "server_request":
            op["params"]["toolCallId"] = "call_main_1"
    scenario.write_text(
        "\n".join(json.dumps(op, ensure_ascii=False) for op in ops) + "\n",
        encoding="utf-8",
    )
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "continue", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    assert requests[0].subagent is None


@pytest.mark.asyncio
async def test_acp_question_without_subagent_signal_keeps_null(tmp_path: Path) -> None:
    """Test that acp question without subagent signal keeps null."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_question_subagent.jsonl", capture)

    lines = scenario.read_text(encoding="utf-8").splitlines()
    ops = [json.loads(line) for line in lines]
    for op in ops:
        if op.get("op") == "server_request":
            op["params"].pop("_meta", None)
    scenario.write_text(
        "\n".join(json.dumps(op, ensure_ascii=False) for op in ops) + "\n",
        encoding="utf-8",
    )
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "continue", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    assert requests[0].subagent is None


def _entry(name: str, scenario: Path) -> ProviderEntry:
    """Entry."""
    return ProviderEntry(
        name=name,
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(scenario)],
    )


async def _run_once(server: Any, entry: ProviderEntry, session_id: str, workdir: str) -> int:
    CATALOG[entry.name] = entry
    return await asyncio.wait_for(
        app_module.run_main(entry.name, session_id, workdir, server.http_url),
        timeout=RUN_TIMEOUT,
    )


def _events_of(server: Any, event_name: str) -> list[dict]:
    return [event for event in server.events if event.get("event") == event_name]


@pytest.mark.asyncio
async def test_e2e_human_request_round_trip(tmp_path: Path, monkeypatch) -> None:
    """Test that e2e human request round trip."""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)
    server = MockServer(human_request_decisions=[{"action": "answer", "choice": "continue"}])
    await server.start()
    try:
        code = await _run_once(server, _entry("fake_hr", scenario), "cs_1", str(tmp_path))
        assert code == 0

        requests = _events_of(server, "human_request")
        assert len(requests) == 1
        assert requests[0]["data"]["kind"] == "question"
        assert requests[0]["data"]["options"] == ["continue", "pause"]

        assert len(server.human_request_commands) == 1
        command = server.human_request_commands[0]
        assert command["cmd"] == "human_request_resolve"
        assert command["request_id"] == requests[0]["data"]["request_id"]
        assert command["action"] == "answer"
        assert command["choice"] == "continue"

        records = _read_capture(capture)
        assert len(records) == 1
        assert records[0]["response"]["result"] == {
            "outcome": {"outcome": "selected", "optionId": "q0_opt_0"}
        }

        assert server.event_types().count("turn_finished") == 1
        assert server.event_types()[-1] == "turn_finished"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_e2e_human_request_terminate(tmp_path: Path, monkeypatch) -> None:
    """Test that e2e human request terminate."""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_permission.jsonl", capture)
    server = MockServer(human_request_decisions=[{"action": "terminate"}])
    await server.start()
    try:
        code = await _run_once(server, _entry("fake_hr2", scenario), "cs_1", str(tmp_path))
        assert code == 0
        requests = _events_of(server, "human_request")
        assert len(requests) == 1
        assert requests[0]["data"]["kind"] == "permission"
        records = _read_capture(capture)
        assert len(records) == 1
        assert records[0]["response"]["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_e2e_repeated_question_reports_each_time(tmp_path: Path, monkeypatch) -> None:
    """Test that e2e repeated question reports each time."""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_elicit_fallback.jsonl", capture)
    server = MockServer(
        human_request_decisions=[
            {"action": "answer", "choice": "continue"},
            {"action": "answer", "choice": "continue"},
        ]
    )
    await server.start()
    try:
        code = await _run_once(server, _entry("fake_kimi_hr", scenario), "cs_1", str(tmp_path))
        assert code == 0

        requests = _events_of(server, "human_request")
        assert len(requests) == 2
        assert requests[0]["data"]["tool_call_id"] == "0:tool_example_question"
        assert requests[0]["data"]["request_id"] != requests[1]["data"]["request_id"]

        assert len(server.human_request_commands) == 2
        assert server.human_request_commands[0]["choice"] == "continue"

        records = _read_capture(capture)
        assert len(records) == 2
        assert records[0]["response"]["result"] == {
            "action": "accept",
            "content": {"q0": "continue"},
        }
        assert records[1]["response"]["result"] == {
            "outcome": {"outcome": "selected", "optionId": "q0_opt_0"}
        }
        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_e2e_human_request_survives_disconnect(tmp_path: Path, monkeypatch) -> None:
    """Test that e2e human request survives disconnect."""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    monkeypatch.setattr("baton.upstream.ws.MAX_BACKOFF", 0.2)
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)

    server = MockServer(
        drop_after_events=3,
        human_request_decisions=[{"action": "answer", "choice": "continue"}],
        human_request_decide_from_attach=2,
    )
    await server.start()
    try:
        code = await _run_once(server, _entry("fake_hr3", scenario), "cs_1", str(tmp_path))
        assert code == 0

        assert server.attach_count >= 2

        ids = [event["event_id"] for event in server.events]
        assert len(ids) == len(set(ids))
        requests = _events_of(server, "human_request")
        assert len(requests) == 1

        assert len(server.human_request_commands) == 1
        assert server.human_request_commands[0]["action"] == "answer"

        records = _read_capture(capture)
        assert len(records) == 1
        assert records[0]["response"]["result"] == {
            "outcome": {"outcome": "selected", "optionId": "q0_opt_0"}
        }

        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_e2e_late_resolve_command_is_rejected(tmp_path: Path, monkeypatch) -> None:
    """Test that e2e late resolve command is rejected."""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)
    server = MockServer(
        command_on_event={
            "human_request": [
                {
                    "cmd": "human_request_resolve",
                    "cmd_id": "cmd_hr_bad",
                    "request_id": "hr_missing",
                    "action": "terminate",
                },
                {
                    "cmd": "human_request_resolve",
                    "cmd_id": "cmd_hr_good",
                    "request_id": "hr_1",
                    "action": "answer",
                    "choice": "continue",
                },
            ]
        }
    )
    await server.start()
    try:
        code = await _run_once(server, _entry("fake_hr4", scenario), "cs_1", str(tmp_path))
        assert code == 0

        errors = _events_of(server, "error")
        bad = [e for e in errors if e["data"]["code"] == "bad_params"]
        assert len(bad) == 1
        assert bad[0]["cmd_id"] == "cmd_hr_bad"

        records = _read_capture(capture)
        assert len(records) == 1
        assert records[0]["response"]["result"] == {
            "outcome": {"outcome": "selected", "optionId": "q0_opt_0"}
        }
        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_turn_runner_rejects_resolve_with_wrong_session(tmp_path: Path) -> None:
    """Test that turn runner rejects resolve with wrong session."""
    from baton.turn import TurnRunner
    from baton.upstream.buffer import EventBuffer
    from baton.upstream.ws import WsChannel

    channel = WsChannel(
        "http://127.0.0.1:1",
        session_id="cs_1",
        provider="fake",
        baton_instance="baton@test/000001",
        buffer=EventBuffer(),
    )
    runner = TurnRunner(
        channel=channel,
        ctx=TurnContext(session_id="cs_1", provider="fake"),
        baton_instance="baton@test/000001",
    )
    errors: list[Any] = []

    async def _capture(event: Any) -> None:
        errors.append(event)

    runner.send_event = _capture  # type: ignore[method-assign]
    runner.handle_command(
        {
            "frame": "command",
            "cmd": "human_request_resolve",
            "cmd_id": "cmd_hr_x",
            "session_id": "cs_other",
            "job_id": "job_1",
            "request_id": "hr_1",
            "action": "terminate",
        }
    )
    await asyncio.sleep(0)
    assert len(errors) == 1
    assert errors[0].event == EVENT_ERROR
    assert errors[0].data["code"] == "session_mismatch"
    assert errors[0].cmd_id == "cmd_hr_x"
    await channel.close()

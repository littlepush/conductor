"""Test reverse request capture module."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import ProviderEntry
from baton.events import EVENT_HUMAN_REQUEST, EVENT_TURN_FINISHED
from baton.providers.acp.session import AcpProvider
from baton.providers.base import Binding, TurnContext
from baton.providers.human_request import (
    ERR_HUMAN_REQUEST_TERMINATED,
    HumanRequest,
)
from baton.providers.zcode.resolve import ZcodeLaunch
from baton.providers.zcode.session import ZcodeProvider

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
FAKE_APP = TESTS_DIR / "fake_agent" / "zcode_app.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
PROMPT = [{"type": "text", "text": "test prompt"}]


def _scenario_with_capture(scenario_file: str, capture: Path) -> Path:
    """Scenario with capture."""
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


async def _run_acp_turn(provider: AcpProvider, workdir: str) -> list[Any]:
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()
    return events


async def _run_zcode_turn(provider: ZcodeProvider, workdir: str) -> list[Any]:
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()
    return events


async def _run_turn_and_terminate(session: Any, turn: TurnContext) -> list[Any]:
    """Run turn and terminate."""
    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
        if event.event == EVENT_HUMAN_REQUEST:
            assert session.resolve_human_request(event.data["request_id"], "terminate", "", "")
    return events


def _read_capture(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _human_request_event(events: list[Any]) -> dict:
    """Human request event."""
    found = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(found) == 1
    return found[0].data


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scenario_file", "method", "option_kinds", "option_names"),
    [
        (
            "acp_permission_kimi.jsonl",
            "session/request_permission",
            ["allow_once", "allow_always", "reject_once"],
            ["Approve once", "Approve for this session", "Reject"],
        ),
        (
            "acp_permission_opencode.jsonl",
            "session/request_permission",
            ["allow_once", "allow_always", "reject_once"],
            ["Allow once", "Always allow", "Reject"],
        ),
    ],
)
async def test_acp_permission_request_capture(
    tmp_path: Path,
    scenario_file: str,
    method: str,
    option_kinds: list[str],
    option_names: list[str],
) -> None:
    """Test that acp permission request capture."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture(scenario_file, capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["method"] == method

    kinds = [option["kind"] for option in records[0]["params"]["options"]]
    assert kinds == option_kinds

    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED

    data = _human_request_event(events)
    assert data["kind"] == "permission"
    assert data["options"] == option_names
    assert data["request_id"].startswith("hr_")

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_question_request_capture(tmp_path: Path) -> None:
    """Test that acp question request capture."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("acp_question_kimi.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["method"] == "session/request_permission"
    params = records[0]["params"]

    assert params["toolCall"]["title"] == "AskUserQuestion"

    assert [option["name"] for option in params["options"]] == [
        "continue",
        "pause",
        "Skip",
    ]
    assert [option["optionId"] for option in params["options"]] == [
        "q0_opt_0",
        "q0_opt_1",
        "q0_skip",
    ]

    text = params["toolCall"]["content"][0]["content"]["text"]
    assert text == "dune sage willow maple continue moss brook orchid oak?"

    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED

    data = _human_request_event(events)
    assert data["kind"] == "question"
    assert data["title"] == "AskUserQuestion"
    assert data["description"] == "dune sage willow maple continue moss brook orchid oak?"
    assert data["options"] == ["continue", "pause"]
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_elicit_request_capture(tmp_path: Path) -> None:
    """Test that acp elicit request capture."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["method"] == "elicitation/create"
    params = records[0]["params"]
    assert params["mode"] == "form"
    assert params["toolCallId"] == "call_example_opencode_elicitation"

    properties = params["requestedSchema"]["properties"]
    assert list(properties) == ["q0", "q0_custom"]
    assert [item["const"] for item in properties["q0"]["oneOf"]] == [
        "explain the request before changing code (Recommended)",
        "review first current code state",
        "directly frost sun cloud ash",
    ]

    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED

    data = _human_request_event(events)
    assert data["kind"] == "question"
    assert data["title"] == "continue rain thorn birch ash"
    assert data["description"] == "sky lake pine pond task rain iris mist olive continue?"
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scenario_file", "method"),
    [
        ("zcode_user_input.jsonl", "interaction/requestUserInput"),
        ("zcode_permission.jsonl", "interaction/requestPermission"),
    ],
)
async def test_zcode_human_request_capture(tmp_path: Path, scenario_file: str, method: str) -> None:
    """Test that zcode human request capture."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture(scenario_file, capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["method"] == method
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_zcode_user_input_normalization(tmp_path: Path) -> None:
    """Test that zcode user input normalization."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("zcode_user_input.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    data = _human_request_event(events)
    assert data["kind"] == "question"
    assert data["title"] == "under birch harbor birch orchid"
    assert data["description"] == "brook birch pond linden continue river frost wave wind?"
    assert data["options"] == ["continue", "stop"]


@pytest.mark.asyncio
async def test_zcode_permission_normalization(tmp_path: Path) -> None:
    """Test that zcode permission normalization."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("zcode_permission.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    data = _human_request_event(events)
    assert data["kind"] == "permission"
    assert data["title"] == "Bash"
    assert data["description"] == "Tool requires approval"
    assert data["options"] == ["Allow once", "Always allow in this project", "Deny"]


@pytest.mark.asyncio
async def test_reverse_request_without_capture_file_still_works(tmp_path: Path) -> None:
    """Test that reverse request without capture file still works."""
    scenario = _scenario_with_capture("acp_permission_kimi.jsonl", tmp_path / "unused.jsonl")
    lines = [
        json.loads(line)
        for line in scenario.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    for op in lines:
        if op.get("op") == "server_request":
            op.pop("capture", None)
            op["timeout"] = 0.1
    scenario.write_text(
        "\n".join(json.dumps(op, ensure_ascii=False) for op in lines) + "\n",
        encoding="utf-8",
    )
    provider = _acp_provider(scenario)
    await provider.start()
    events = await _run_acp_turn(provider, str(tmp_path))
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"

    assert not (tmp_path / "unused.jsonl").exists()
    await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_human_request_not_answered_without_decision(tmp_path: Path) -> None:
    """Test that human request not answered without decision."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("acp_permission_kimi.jsonl", capture)

    lines = [
        json.loads(line)
        for line in scenario.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    for op in lines:
        if op.get("op") == "server_request":
            op["timeout"] = 2
    scenario.write_text(
        "\n".join(json.dumps(op, ensure_ascii=False) for op in lines) + "\n", encoding="utf-8"
    )

    provider = _acp_provider(scenario)
    await provider.start()
    events = await _run_acp_turn(provider, str(tmp_path))

    records = _read_capture(capture)
    assert len(records) == 1

    assert records[0]["response"] is None

    data = _human_request_event(events)
    assert data["kind"] == "permission"

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


def test_human_request_payload_shape() -> None:
    """Test that human request payload shape."""
    request = HumanRequest(
        request_id="hr_1",
        kind="question",
        title="title",
        description="body",
        options=("continue", "stop"),
        raw_options=({"label": "continue"}, {"label": "stop"}),
    )
    payload = request.to_payload()
    assert payload == {
        "request_id": "hr_1",
        "kind": "question",
        "title": "title",
        "description": "body",
        "options": ["continue", "stop"],
        "tool_call_id": None,
    }

    assert request.find_option("stop") == {"label": "stop"}
    assert request.find_option("shore meadow rose cedar with this option") is None

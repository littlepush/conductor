"""Test decline mode switch module."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import ProviderEntry
from baton.cli import build_parser
from baton.events import (
    EVENT_HUMAN_REQUEST,
    EVENT_NOTICE,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
)
from baton.providers.acp.session import AcpProvider
from baton.providers.base import Binding, TurnContext
from baton.providers.human_request import (
    ACP_MODE_SWITCH_TOOL_TITLE,
    ERR_HUMAN_REQUEST_TERMINATED,
    ZCODE_MODE_SWITCH_PROMPT,
    is_acp_mode_switch_permission,
    is_zcode_mode_switch_request,
)
from baton.providers.zcode.resolve import ZcodeLaunch
from baton.providers.zcode.session import ZcodeProvider

TESTS_DIR = Path(__file__).parent
FAKE_APP = TESTS_DIR / "fake_agent" / "zcode_app.py"
ACP_AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
PROMPT = [{"type": "text", "text": "test prompt"}]


def test_identify_hits_exit_plan_mode_prompt() -> None:
    """Test that identify hits exit plan mode prompt."""
    assert is_zcode_mode_switch_request({"prompt": ZCODE_MODE_SWITCH_PROMPT}) is True


def test_identify_misses_ask_user_question() -> None:
    """Test that identify misses ask user question."""
    assert (
        is_zcode_mode_switch_request({"prompt": "Tool AskUserQuestion requires user interaction"})
        is False
    )


def test_identify_misses_empty_or_missing_prompt() -> None:
    """Test that identify misses empty or missing prompt."""
    assert is_zcode_mode_switch_request({}) is False
    assert is_zcode_mode_switch_request({"prompt": ""}) is False
    assert is_zcode_mode_switch_request({"prompt": None}) is False


def test_identify_misses_other_text() -> None:
    """Test that identify misses other text."""
    assert (
        is_zcode_mode_switch_request({"prompt": "Tool ExitPlanMode requires user interaction "})
        is False
    )
    assert is_zcode_mode_switch_request({"prompt": "Review this implementation plan."}) is False


def _run_args(argv: list[str]) -> Any:
    return build_parser().parse_args(argv)


def test_cli_run_decline_mode_switch_default_true() -> None:
    """Test that cli run decline mode switch default true."""
    args = _run_args(["run", "--provider", "zcode", "--session", "cs_1", "--workdir", "."])
    assert args.decline_mode_switch is True


def test_cli_run_decline_mode_switch_false_restores_manual_approval() -> None:
    """Test that cli run decline mode switch false restores manual approval."""
    args = _run_args(
        [
            "run",
            "--provider",
            "zcode",
            "--session",
            "cs_1",
            "--workdir",
            ".",
            "--decline-mode-switch=false",
        ]
    )
    assert args.decline_mode_switch is False


def test_cli_probe_decline_mode_switch_default_true() -> None:
    """Test that cli probe decline mode switch default true."""
    args = _run_args(
        ["probe", "--provider", "zcode", "--session", "cs_1", "--workdir", ".", "--prompt", "hi"]
    )
    assert args.decline_mode_switch is True


def test_cli_rejects_non_boolean_value() -> None:
    """Test that cli rejects non boolean value."""
    with pytest.raises(SystemExit):
        _run_args(
            [
                "run",
                "--provider",
                "zcode",
                "--session",
                "cs_1",
                "--workdir",
                ".",
                "--decline-mode-switch=maybe",
            ]
        )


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


def _zcode_provider(scenario: Path, *, decline_mode_switch: bool = True) -> ZcodeProvider:
    entry = ProviderEntry(
        name="zcode",
        mode="zcode",
        command="zcode",
        args=["app-server", "--stdio"],
        compat_patch="none",
        missing=("image_prompt",),
    )
    provider = ZcodeProvider(entry, decline_mode_switch=decline_mode_switch)
    launch = ZcodeLaunch(
        argv=[sys.executable, str(FAKE_APP), "--script", str(scenario)],
        env={},
        entry="fake-zcode",
        node=None,
    )
    provider._resolve = lambda: launch  # type: ignore[method-assign]
    return provider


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


@pytest.mark.asyncio
async def test_mode_switch_auto_declined_by_default(tmp_path: Path) -> None:
    """Test that mode switch auto declined by default."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("zcode_mode_switch.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    assert [event for event in events if event.event == EVENT_HUMAN_REQUEST] == []

    notices = [event for event in events if event.event == EVENT_NOTICE]
    assert len(notices) == 1
    assert notices[0].data["severity"] == "info"
    assert "mode-switch" in str(notices[0].data["title"])

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["response"]["result"] == {"action": "decline"}

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_mode_switch_flag_off_suspends_as_before(tmp_path: Path) -> None:
    """Test that mode switch flag off suspends as before."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("zcode_mode_switch.jsonl", capture)
    provider = _zcode_provider(scenario, decline_mode_switch=False)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    requested = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requested) == 1
    assert requested[0].data["kind"] == "question"
    assert requested[0].data["title"] == ""

    records = _read_capture(capture)
    assert records[0]["response"]["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_mode_switch_tool_frame_not_reported(tmp_path: Path) -> None:
    """Test that mode switch tool frame not reported."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("zcode_mode_switch_tool_frame.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    assert [event for event in events if event.event == EVENT_TOOL_CALL] == []

    finished = [event for event in events if event.event == EVENT_TURN_FINISHED]
    assert finished[-1].data["open_tool_calls"] == []

    assert [event for event in events if event.event == EVENT_NOTICE]
    records = _read_capture(capture)
    assert records[0]["response"]["result"] == {"action": "decline"}
    assert finished[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_ask_user_question_not_intercepted(tmp_path: Path) -> None:
    """Test that ask user question not intercepted."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("zcode_user_input.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    requested = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requested) == 1

    assert requested[0].data["title"] == "under birch harbor birch orchid"
    assert [event for event in events if event.event == EVENT_NOTICE] == []
    records = _read_capture(capture)
    assert records[0]["response"]["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED


def test_identify_acp_hits_exit_plan_mode_title() -> None:
    """Test that identify acp hits exit plan mode title."""
    assert (
        is_acp_mode_switch_permission({"toolCall": {"title": ACP_MODE_SWITCH_TOOL_TITLE}}) is True
    )


def test_identify_acp_misses_question_and_permission_titles() -> None:
    """Test that identify acp misses question and permission titles."""
    assert is_acp_mode_switch_permission({"toolCall": {"title": "AskUserQuestion"}}) is False
    assert is_acp_mode_switch_permission({"toolCall": {"title": "Bash"}}) is False


def test_identify_acp_misses_empty_or_missing_tool_call() -> None:
    """Test that identify acp misses empty or missing tool call."""
    assert is_acp_mode_switch_permission({}) is False
    assert is_acp_mode_switch_permission({"toolCall": {}}) is False
    assert is_acp_mode_switch_permission({"toolCall": {"title": None}}) is False


def _acp_provider(scenario: Path, *, decline_mode_switch: bool = True) -> AcpProvider:
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(ACP_AGENT), "--script", str(scenario)],
    )
    return AcpProvider(entry, decline_mode_switch=decline_mode_switch)


@pytest.mark.asyncio
async def test_acp_mode_switch_auto_declined_by_default(tmp_path: Path) -> None:
    """Test that acp mode switch auto declined by default."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("acp_mode_switch_kimi.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    assert [event for event in events if event.event == EVENT_HUMAN_REQUEST] == []

    notices = [event for event in events if event.event == EVENT_NOTICE]
    assert len(notices) == 1
    assert notices[0].data["severity"] == "info"
    assert "mode-switch" in str(notices[0].data["title"])

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["response"]["result"] == {"outcome": {"outcome": "cancelled"}}

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_mode_switch_flag_off_suspends_as_before(tmp_path: Path) -> None:
    """Test that acp mode switch flag off suspends as before."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("acp_mode_switch_kimi.jsonl", capture)
    provider = _acp_provider(scenario, decline_mode_switch=False)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    requested = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requested) == 1
    assert requested[0].data["kind"] == "permission"
    assert requested[0].data["title"] == "ExitPlanMode"
    assert [event for event in events if event.event == EVENT_NOTICE] == []

    records = _read_capture(capture)
    assert records[0]["response"]["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_mode_switch_tool_frame_not_reported(tmp_path: Path) -> None:
    """Test that acp mode switch tool frame not reported."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("acp_mode_switch_tool_frame.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    assert [event for event in events if event.event == EVENT_TOOL_CALL] == []
    finished = [event for event in events if event.event == EVENT_TURN_FINISHED]
    assert finished[-1].data["open_tool_calls"] == []
    assert [event for event in events if event.event == EVENT_NOTICE]
    records = _read_capture(capture)
    assert records[0]["response"]["result"] == {"outcome": {"outcome": "cancelled"}}
    assert finished[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_permission_not_intercepted(tmp_path: Path) -> None:
    """Test that acp permission not intercepted."""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("acp_permission_kimi.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    requested = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requested) == 1
    assert requested[0].data["kind"] == "permission"
    assert requested[0].data["title"] == "Bash"
    assert [event for event in events if event.event == EVENT_NOTICE] == []
    records = _read_capture(capture)
    assert records[0]["response"]["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED

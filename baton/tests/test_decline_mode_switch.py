"""模式切换审批自动拒绝（--decline-mode-switch）的行为测试：zcode 与 ACP。

设计依据：《baton 自动拒绝 zcode 模式切换审批请求设计（2026-11-09）》与
Issue #220 的 ACP 扩展——agent 调用 ExitPlanMode（plan 模式切到执行模式前的
计划审批）时发的反向请求在挂起前被直接以该 provider 的拒绝形态应答（zcode：
{"action": "decline"}；ACP：{"outcome": {"outcome": "cancelled"}}），不挂起、
不上报人工请求；真实提问与普通授权类不受影响；flag 关闭时恢复现状（挂起
上报，等人工决定）。
"""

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
PROMPT = [{"type": "text", "text": "测试 prompt"}]


# ---- 识别纯函数 ----


def test_identify_hits_exit_plan_mode_prompt() -> None:
    """prompt 精确等于固定文案：命中。"""
    assert is_zcode_mode_switch_request({"prompt": ZCODE_MODE_SWITCH_PROMPT}) is True


def test_identify_misses_ask_user_question() -> None:
    """AskUserQuestion 的固定文案不同：不命中（真实提问保留人工应答）。"""
    assert (
        is_zcode_mode_switch_request({"prompt": "Tool AskUserQuestion requires user interaction"})
        is False
    )


def test_identify_misses_empty_or_missing_prompt() -> None:
    """prompt 缺失 / 为空 / 非字符串：不命中。"""
    assert is_zcode_mode_switch_request({}) is False
    assert is_zcode_mode_switch_request({"prompt": ""}) is False
    assert is_zcode_mode_switch_request({"prompt": None}) is False


def test_identify_misses_other_text() -> None:
    """其余任何 prompt 文案（含同格式其他工具名）：不命中。"""
    assert (
        is_zcode_mode_switch_request({"prompt": "Tool ExitPlanMode requires user interaction "})
        is False
    )
    assert is_zcode_mode_switch_request({"prompt": "Review this implementation plan."}) is False


# ---- CLI 参数 ----


def _run_args(argv: list[str]) -> Any:
    return build_parser().parse_args(argv)


def test_cli_run_decline_mode_switch_default_true() -> None:
    """run 不传参数：默认开启（拒绝生效）。"""
    args = _run_args(["run", "--provider", "zcode", "--session", "cs_1", "--workdir", "."])
    assert args.decline_mode_switch is True


def test_cli_run_decline_mode_switch_false_restores_manual_approval() -> None:
    """run 显式传 false：恢复人工审批。"""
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
    """probe 与 run 同缺省。"""
    args = _run_args(
        ["probe", "--provider", "zcode", "--session", "cs_1", "--workdir", ".", "--prompt", "hi"]
    )
    assert args.decline_mode_switch is True


def test_cli_rejects_non_boolean_value() -> None:
    """非布尔取值：argparse 用法错误（SystemExit）。"""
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


# ---- 假 agent 全链路 ----


def _scenario_with_capture(scenario_file: str, capture: Path) -> Path:
    """把场景文件复制一份，补上抓包文件路径（写到临时目录）。"""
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
    """跑一个 turn：收到 human_request 事件后立刻按「终止」决定收尾。"""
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
    """默认开启：ExitPlanMode 反向请求被直接拒绝，不挂起、不上报人工请求。

    轨迹断言：拒绝形态原样送达 agent（抓包 result）、notice 事件上行、
    turn 以 end_turn 正常收尾（final response 路径不受影响）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("zcode_mode_switch.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    # 不上报人工请求：事件流里没有 human_request
    assert [event for event in events if event.event == EVENT_HUMAN_REQUEST] == []
    # notice 事件上行：severity=info，说明自动拒绝
    notices = [event for event in events if event.event == EVENT_NOTICE]
    assert len(notices) == 1
    assert notices[0].data["severity"] == "info"
    assert "mode-switch" in str(notices[0].data["title"])
    # agent 收到的应答是拒绝形态（不是专用错误码，不是选项应答）
    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["response"]["result"] == {"action": "decline"}
    # turn 正常收尾：final response 路径不受影响
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_mode_switch_flag_off_suspends_as_before(tmp_path: Path) -> None:
    """flag 关闭：恢复现状（挂起上报，等人工决定）。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("zcode_mode_switch.jsonl", capture)
    provider = _zcode_provider(scenario, decline_mode_switch=False)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    # 上报人工请求（现状行为）。标题不再取协议提示语（Issue #102 的标题
    # 清理：ExitPlanMode 的 prompt 是 "Tool … requires user interaction"
    # 格式，被过滤后取第一问 header，此场景 header 为空）
    requested = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requested) == 1
    assert requested[0].data["kind"] == "question"
    assert requested[0].data["title"] == ""
    # 人工决定是终止：agent 收到专用错误码
    records = _read_capture(capture)
    assert records[0]["response"]["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_mode_switch_tool_frame_not_reported(tmp_path: Path) -> None:
    """ExitPlanMode 的工具帧不上报（Issue #237）。

    真实顺序复刻（现场 cs_01m7dvmn9aa73dr868vd3sqy6d）：tool.updated scheduled
    帧先于审批请求到达。帧被整体抑制——事件流里没有该调用的 tool_call 事件，
    turn_finished.open_tool_calls 不收录；自动拒绝照常生效。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("zcode_mode_switch_tool_frame.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    # 工具帧整体抑制：没有 tool_call 事件
    assert [event for event in events if event.event == EVENT_TOOL_CALL] == []
    # open_tool_calls 不收录该调用（此前它会以「永远 pending」留在里面）
    finished = [event for event in events if event.event == EVENT_TURN_FINISHED]
    assert finished[-1].data["open_tool_calls"] == []
    # 拒绝与收尾照常
    assert [event for event in events if event.event == EVENT_NOTICE]
    records = _read_capture(capture)
    assert records[0]["response"]["result"] == {"action": "decline"}
    assert finished[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_ask_user_question_not_intercepted(tmp_path: Path) -> None:
    """默认开启下 AskUserQuestion 的真实提问不拦截：照常挂起上报。"""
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
    # 标题不再取协议提示语（Issue #102）：改用第一问 header
    assert requested[0].data["title"] == "下一步"
    assert [event for event in events if event.event == EVENT_NOTICE] == []
    records = _read_capture(capture)
    assert records[0]["response"]["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED


# ---- ACP（kimi 真机形态，Issue #220）----


def test_identify_acp_hits_exit_plan_mode_title() -> None:
    """toolCall.title 精确等于 ExitPlanMode：命中。"""
    assert (
        is_acp_mode_switch_permission({"toolCall": {"title": ACP_MODE_SWITCH_TOOL_TITLE}}) is True
    )


def test_identify_acp_misses_question_and_permission_titles() -> None:
    """提问类（AskUserQuestion）与普通授权类（工具名）：不命中。"""
    assert is_acp_mode_switch_permission({"toolCall": {"title": "AskUserQuestion"}}) is False
    assert is_acp_mode_switch_permission({"toolCall": {"title": "Bash"}}) is False


def test_identify_acp_misses_empty_or_missing_tool_call() -> None:
    """toolCall 缺失 / title 为空：不命中（elicitation/create 形态也不带 toolCall）。"""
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
    """ACP 默认开启：ExitPlanMode 授权请求被直接取消，不挂起、不上报人工请求。

    轨迹断言：取消形态原样送达 agent（抓包 result）、notice 事件上行、
    turn 以 end_turn 正常收尾。载荷取自真机现场（kimi 2.4.x，Issue #220）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("acp_mode_switch_kimi.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    # 不上报人工请求：事件流里没有 human_request
    assert [event for event in events if event.event == EVENT_HUMAN_REQUEST] == []
    # notice 事件上行：severity=info，说明自动拒绝
    notices = [event for event in events if event.event == EVENT_NOTICE]
    assert len(notices) == 1
    assert notices[0].data["severity"] == "info"
    assert "mode-switch" in str(notices[0].data["title"])
    # agent 收到的应答是 ACP 规范的取消形态（不是专用错误码，不是选项应答）
    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["response"]["result"] == {"outcome": {"outcome": "cancelled"}}
    # turn 正常收尾：final response 路径不受影响
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_mode_switch_flag_off_suspends_as_before(tmp_path: Path) -> None:
    """ACP flag 关闭：恢复现状（挂起上报，等人工决定）。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("acp_mode_switch_kimi.jsonl", capture)
    provider = _acp_provider(scenario, decline_mode_switch=False)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_turn_and_terminate(session, turn)
    await session.close()

    # 上报人工请求（现状行为）：授权类，标题取 toolCall.title
    requested = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requested) == 1
    assert requested[0].data["kind"] == "permission"
    assert requested[0].data["title"] == "ExitPlanMode"
    assert [event for event in events if event.event == EVENT_NOTICE] == []
    # 人工决定是终止：agent 收到专用错误码
    records = _read_capture(capture)
    assert records[0]["response"]["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_mode_switch_tool_frame_not_reported(tmp_path: Path) -> None:
    """ACP 的 ExitPlanMode 工具帧不上报（Issue #237）。

    真实顺序复刻（现场 cs_01m7d8erpw4kke8snh9qg17bvx）：session/update 的
    tool_call 帧先于授权请求到达（kimi 真机形态：帧里没有 rawInput）。帧被
    整体抑制，取消应答照常生效。
    """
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
    """默认开启下普通授权类（工具审批，如 Bash）不拦截：照常挂起上报。"""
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

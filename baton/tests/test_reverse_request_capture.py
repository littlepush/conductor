"""反向请求载荷抓包与归一基线（P0 实测结论固化，P1 起改为挂起上报）。

fake agent 按真机抓到的载荷发起反向请求，断言 baton 的处理与归一结果：

- ACP（opencode / kimi）：`session/request_permission` → 挂起并上报
  `human_request` 事件，等 server 的决定命令；测试里按「终止」决定收尾，
  agent 收到专用错误码 -32001；
- zcode：`interaction/requestUserInput`（提问类）与 `interaction/requestPermission`
  （授权类）→ 同样挂起上报；
- 抓包文件里如实记下「方法 + 载荷 + 应答」，供协议文档的方法清单与归一映射对照。

P1 之前这里的断言是「回方法不存在（-32601）」——P1 起声明为人工请求的方法改为
挂起上报，断言随之更新（协议文档 §7.1 的方法集合与归一映射不变）。
"""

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
PROMPT = [{"type": "text", "text": "测试 prompt"}]


def _scenario_with_capture(scenario_file: str, capture: Path) -> Path:
    """把固定载荷的场景文件复制一份，补上抓包文件路径（写到临时目录）。"""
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
    """跑一个 turn：收到 human_request 事件后立刻按「终止」决定。

    agent 随后收到专用错误码 -32001（协议文档 §7.1.4），本轮正常收尾。
    """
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
    """从事件流里取出唯一一条 human_request 事件的 data。"""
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
    """ACP 授权类反向请求：载荷如实记进抓包文件，挂起上报后按终止决定收尾。"""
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
    # 载荷原样透传：选项 kind 是 ACP 规范的那一套
    kinds = [option["kind"] for option in records[0]["params"]["options"]]
    assert kinds == option_kinds
    # 决定是终止：agent 收到专用错误码
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    # 归一上报：授权类 + 选项文字
    data = _human_request_event(events)
    assert data["kind"] == "permission"
    assert data["options"] == option_names
    assert data["request_id"].startswith("hr_")
    # 反向请求不影响 turn 收尾
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_question_request_capture(tmp_path: Path) -> None:
    """ACP 提问类反向请求：kimi 的提问与授权走同一个方法，靠 toolCall.title 区分。

    真机实测（kimi 2.1.1）：提问时 title 是 "AskUserQuestion"，选项 optionId 形如
    q0_opt_0 / q0_skip，name 是问题选项文字，问题正文在 toolCall.content 里。
    """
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
    # 区分提问类与授权类的依据
    assert params["toolCall"]["title"] == "AskUserQuestion"
    # 选项文字与回选用的 optionId
    assert [option["name"] for option in params["options"]] == ["继续", "暂停", "Skip"]
    assert [option["optionId"] for option in params["options"]] == [
        "q0_opt_0",
        "q0_opt_1",
        "q0_skip",
    ]
    # 问题正文在 toolCall.content 的嵌套文本里
    text = params["toolCall"]["content"][0]["content"]["text"]
    assert text == "这次要继续吗？"
    # 决定是终止：agent 收到专用错误码
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    # 归一上报：提问类 + 标题取 toolCall.title + 正文取 content 里的文本；
    # kimi 的 "Skip"（reject_once）不进选项列表（Issue #102：拒绝语义由
    # DECLINE 按钮承载）
    data = _human_request_event(events)
    assert data["kind"] == "question"
    assert data["title"] == "AskUserQuestion"
    assert data["description"] == "这次要继续吗？"
    assert data["options"] == ["继续", "暂停"]
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_elicit_request_capture(tmp_path: Path) -> None:
    """ACP 表单形态的提问：载荷如实记进抓包文件，挂起上报后按终止决定收尾。

    真机实测（opencode v2.0.22 / v2.1.2）：提问走 elicitation/create（form 模式），
    载荷里带 requestedSchema——问题与可选值都在里面，字段名形如 q0。
    """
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
    # 问题与可选值都在 requestedSchema 里
    properties = params["requestedSchema"]["properties"]
    assert list(properties) == ["q0", "q0_custom"]
    assert [item["const"] for item in properties["q0"]["oneOf"]] == [
        "先说清楚需求再动手 (Recommended)",
        "先看当前代码状态",
        "直接给我一个方案",
    ]
    # 决定是终止：agent 收到专用错误码
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_HUMAN_REQUEST_TERMINATED
    # 归一上报：提问类 + 标题取字段 title + 正文取字段 description
    data = _human_request_event(events)
    assert data["kind"] == "question"
    assert data["title"] == "继续方式"
    assert data["description"] == "这次任务你想用哪种方式继续？"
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
    """zcode 反向请求：提问类与授权类都挂起上报，按终止决定收尾。"""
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
    """zcode 提问类的归一：标题取第一问 header、正文取问题、选项按问题顺序铺平。

    协议提示语（"Tool … requires user interaction"）不再当标题（Issue #102）。
    """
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
    assert data["title"] == "下一步"
    assert data["description"] == "本次要继续做哪一项？"
    assert data["options"] == ["继续", "停止"]


@pytest.mark.asyncio
async def test_zcode_permission_normalization(tmp_path: Path) -> None:
    """zcode 授权类的归一：标题取工具名、正文取原因、选项取选项名。

    该方法的真机载荷取自 zcode 源码（协议文档 §7.1.1 标注为「源码推断」）。
    """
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
    """场景文件没写 capture 文件时：反向请求照常往返，也不产生抓包文件。"""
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
    # 场景文件没写 capture 文件，不应产生任何抓包文件
    assert not (tmp_path / "unused.jsonl").exists()
    await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_human_request_not_answered_without_decision(tmp_path: Path) -> None:
    """没有决定命令时：baton 挂起不答复 agent，agent 自己的等待超时后自行收尾。

    这是「不悬挂」的表现：baton 不主动回错误，agent 等满自己的超时后继续。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture("acp_permission_kimi.jsonl", capture)
    # 显式写小等待超时（秒）：假 agent 等应答的默认超时是 10 秒，
    # 这里刻意让它早点放弃，验证 baton 挂起期间确实没有答复。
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
    # agent 等满自己的超时：没有收到任何应答
    assert records[0]["response"] is None
    # 人工请求照样上报了
    data = _human_request_event(events)
    assert data["kind"] == "permission"
    # turn 正常收尾（不悬挂）
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


def test_human_request_payload_shape() -> None:
    """归一后的载荷形态：六个字段，选项是文字列表（协议文档 §4.2）。

    六个字段 = request_id / kind / title / description / options / tool_call_id。
    tool_call_id 是底层请求标识（ACP 带值；zcode 无此概念，取 null）。
    """
    request = HumanRequest(
        request_id="hr_1",
        kind="question",
        title="标题",
        description="正文",
        options=("继续", "停止"),
        raw_options=({"label": "继续"}, {"label": "停止"}),
    )
    payload = request.to_payload()
    assert payload == {
        "request_id": "hr_1",
        "kind": "question",
        "title": "标题",
        "description": "正文",
        "options": ["继续", "停止"],
        "tool_call_id": None,
    }
    # 按选项文字回找 provider 原始条目
    assert request.find_option("停止") == {"label": "停止"}
    assert request.find_option("没有这个选项") is None

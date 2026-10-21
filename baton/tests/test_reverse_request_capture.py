"""反向请求抓包基线测试（P0 实测结论固化）。

fake agent 按真机抓到的载荷发起反向请求，断言 baton 当前的应答与 turn 收尾：

- ACP（opencode / kimi）：`session/request_permission` → 当前回「方法不存在」
  （-32601），turn 不受影响照常收尾；
- zcode：`interaction/requestUserInput`（提问类）与 `interaction/requestPermission`
  （授权类）→ 同样回「方法不存在」；
- 抓包文件里如实记下「方法 + 载荷 + 应答」，供协议文档的方法清单与归一映射对照。

这些断言是 P0 的现状基线：P1 起，声明为人工请求的方法改为挂起上报，
届时本文件对应断言随之更新。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import ProviderEntry
from baton.events import EVENT_TURN_FINISHED
from baton.providers.acp.rpc import ERR_METHOD_NOT_FOUND
from baton.providers.acp.session import AcpProvider
from baton.providers.base import Binding, TurnContext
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


def _read_capture(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scenario_file", "method", "option_kinds"),
    [
        (
            "acp_permission_kimi.jsonl",
            "session/request_permission",
            ["allow_once", "allow_always", "reject_once"],
        ),
        (
            "acp_permission_opencode.jsonl",
            "session/request_permission",
            ["allow_once", "allow_always", "reject_once"],
        ),
    ],
)
async def test_acp_permission_request_capture(
    tmp_path: Path, scenario_file: str, method: str, option_kinds: list[str]
) -> None:
    """ACP 反向请求：载荷如实记进抓包文件，应答为「方法不存在」，turn 照常收尾。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture(scenario_file, capture)
    provider = _acp_provider(scenario)
    await provider.start()
    events = await _run_acp_turn(provider, str(tmp_path))

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["method"] == method
    # 载荷原样透传：选项 kind 是 ACP 规范的那一套
    kinds = [option["kind"] for option in records[0]["params"]["options"]]
    assert kinds == option_kinds
    # 当前实现：未声明的人工请求方法回「方法不存在」
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_METHOD_NOT_FOUND
    assert method in response["error"]["message"]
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
    events = await _run_acp_turn(provider, str(tmp_path))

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
    # 当前实现：回「方法不存在」，turn 照常收尾
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_METHOD_NOT_FOUND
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
    """zcode 反向请求：提问类与授权类都如实记进抓包文件，应答为「方法不存在」。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_with_capture(scenario_file, capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    events = await _run_zcode_turn(provider, str(tmp_path))

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["method"] == method
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == ERR_METHOD_NOT_FOUND
    assert method in response["error"]["message"]
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_reverse_request_without_capture_file_still_works(tmp_path: Path) -> None:
    """场景文件没写 capture 文件时：反向请求照常往返，也不产生抓包文件。"""
    scenario = SCENARIOS / "acp_permission_kimi.jsonl"
    provider = _acp_provider(scenario)
    await provider.start()
    events = await _run_acp_turn(provider, str(tmp_path))
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    # 场景文件没写 capture 文件，不应产生任何抓包文件
    assert list(tmp_path.glob("*.jsonl")) == []
    await asyncio.sleep(0)

"""P1 验证：人工请求的挂起上报、决定命令的执行、声明外方法的现状应答、断线恢复。

对应计划文档 §8 的 P1 行：
- fake_agent 演练：挂起并上报 / resolve terminate 应答 / resolve answer 透传 /
  provider 声明外方法维持现状应答；
- 断线重连时挂起请求的恢复行为；
- 指标：事件与命令往返全部有测试覆盖；agent 不悬挂。

另含表单形态的提问请求（ACP elicitation/create）与 opencode 提问授权请求的
自动放行——对应《opencode 提问不可达》问题报告的实现四步。
"""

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
PROMPT = [{"type": "text", "text": "测试 prompt"}]
RUN_TIMEOUT = 60


# ---- 工具 ----


def _scenario_copy(scenario_file: str, capture: Path) -> Path:
    """把场景文件复制到临时目录，补上抓包文件路径（绝对路径）。

    抓包文件记下「方法 + 载荷 + 应答」——断言 agent 实际收到什么靠它。
    """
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
    """从事件流里取出唯一一条 human_request 事件的 data。"""
    found = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(found) == 1, f"应当恰好一条 human_request 事件，实际 {len(found)} 条"
    return found[0].data


async def _run_with_decision(
    session: Any,
    turn: TurnContext,
    decision: tuple[str, str, str] | tuple[str, str, str, list[Any]],
) -> list[Any]:
    """跑一个 turn：收到 human_request 事件后按给定决定回复 server 的决定命令。

    decision 是 (action, choice, text) 三元组，或多问题时追加第 4 个元素
    answers（逐问答案列表，条目为 {choice, text} 对象或旧字符串形态）。
    """
    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
        if event.event == EVENT_HUMAN_REQUEST:
            action, choice, text = decision[0], decision[1], decision[2]
            answers = decision[3] if len(decision) > 3 else None
            assert session.resolve_human_request(
                event.data["request_id"], action, choice, text, answers
            ), "决定命令应当找到对应的挂起请求"
    return events


# ---- 挂起上报与决定执行（会话级）----


@pytest.mark.asyncio
async def test_acp_answer_is_translated_to_selected_option(tmp_path: Path) -> None:
    """ACP 提问类：决定是回答时，baton 把选项翻译成 provider 的应答格式。

    ACP 的应答格式是「选中某个选项」（协议文档 §7.1.3）：optionId 由选项文字回查。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "继续", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    # 选项文字回查成 optionId（q0_opt_0 是「继续」那一项）
    assert response["result"] == {"outcome": {"outcome": "selected", "optionId": "q0_opt_0"}}
    # 上报的是提问类；kimi 的 "Skip"（reject_once）不再混进选项（Issue #102：
    # 拒绝语义由 DECLINE 按钮承载）
    data = _human_request_data(events)
    assert data["kind"] == "question"
    assert data["options"] == ["继续", "暂停"]
    # turn 正常收尾
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_terminate_replies_special_error_code(tmp_path: Path) -> None:
    """ACP 授权类：决定是终止时，baton 以专用错误码 -32001 应答 agent。"""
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
    # 上报的是授权类
    data = _human_request_data(events)
    assert data["kind"] == "permission"
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_question_answer_is_translated_to_accept(tmp_path: Path) -> None:
    """zcode 提问类：决定是回答时，baton 回 {action: accept, content: {answer}}。

    该形态支持自由文本：选项文字与补充说明都放进 answer（协议文档 §7.1.3）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_human_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("answer", "继续", "补充一句"))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {"answer": "继续\n补充一句"},
    }
    # Issue #102：协议提示语（"Tool AskUserQuestion requires user interaction"）
    # 不再当标题——改用第一问的 header；选项说明随 questions[] 上报；
    # multiSelect 为 false 时不带该键
    data = _human_request_data(events)
    assert data["title"] == "下一步"
    assert data["description"] == "本次要继续做哪一项？"
    assert data["questions"] == [
        {
            "header": "下一步",
            "question": "本次要继续做哪一项？",
            "options": ["继续", "停止"],
            "option_details": [
                {"label": "继续", "description": "继续当前任务"},
                {"label": "停止", "description": "停止，不再继续"},
            ],
        }
    ]
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_multi_question_reports_grouped_questions(tmp_path: Path) -> None:
    """zcode 一次请求带多个问题：questions 逐组保留（各问自己的选项）。

    旧的单问题字段照常填充（description 拼接、options 铺平）——老消费方
    不认识 questions 时的退化呈现与合并前一致（2026-11-05 实测：cs_01m6nhe07
    两个问题被并成一个、答案被 zcode 整个丢弃）。
    """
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
    assert [q["header"] for q in data["questions"]] == ["卡住的轮次", "视觉基准"]
    assert data["questions"][0]["options"] == ["帮我取消", "我自己在界面点停止"]
    assert data["questions"][1]["options"] == ["渲染结果重制基准", "只记偏差清单"]
    # 旧字段照常（退化消费方的一致呈现）
    assert data["options"] == [
        "帮我取消",
        "我自己在界面点停止",
        "渲染结果重制基准",
        "只记偏差清单",
    ]
    assert data["description"] == "卡住的那一轮怎么处理？\n\n视觉对比基准怎么更新？"


@pytest.mark.asyncio
async def test_zcode_multi_question_answers_translated_to_answers_map(
    tmp_path: Path,
) -> None:
    """zcode 多问题的回答按「问题正文 → 选中选项」映射应答（content.answers）。

    zcode 只在单问题请求认裸的 content.answer——多问题时它会丢弃该字段、
    AskUserQuestion 以 requires user answers 失败（实测），必须走 answers 映射。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_multi_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(
        session, turn, ("answer", "", "", ["帮我取消", "只记偏差清单"])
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
                "卡住的那一轮怎么处理？": "帮我取消",
                "视觉对比基准怎么更新？": "只记偏差清单",
            }
        },
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_multi_question_free_text_answers_each_question(
    tmp_path: Path,
) -> None:
    """zcode 多问题的逐问自由输入：自由文本直接作为该问的答案值。

    逐问 {choice, text}（Issue #102）：选了选项就写选项，没选就写自由文本。
    zcode 不认非选项值时的备用通路（新 turn 重发）由上层承载，不影响本形态。
    """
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
                {"choice": "帮我取消", "text": ""},
                {"choice": "", "text": "按清单记下偏差"},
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
                "卡住的那一轮怎么处理？": "帮我取消",
                "视觉对比基准怎么更新？": "按清单记下偏差",
            }
        },
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_multi_question_decline_answers_each_question(
    tmp_path: Path,
) -> None:
    """zcode 多问题的 decline：逐问都填 DECLINE_TEXT（用推荐答案继续）。"""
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
                "卡住的那一轮怎么处理？": DECLINE_TEXT,
                "视觉对比基准怎么更新？": DECLINE_TEXT,
            }
        },
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_multi_question_answer_count_mismatch_replies_invalid_params(
    tmp_path: Path,
) -> None:
    """逐问答案数量与问题数不一致：-32602 应答（agent 走自己的失败路径）。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_multi_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    await _run_with_decision(session, turn, ("answer", "", "", ["帮我取消"]))
    await session.close()

    records = _read_capture(capture)
    assert records[0]["response"]["error"]["code"] == -32602


@pytest.mark.asyncio
async def test_zcode_multi_question_answer_out_of_range_replies_invalid_params(
    tmp_path: Path,
) -> None:
    """某问的答案不在该问的选项里（哪怕是另一问的选项）：-32602 回绝 agent。

    铺平校验会发现该选项"在 options 里"，逐问校验必须拒绝（决定复用删除后
    与单问题取值超范围同路，都是参数非法）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_multi_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    # 第二问答了第一问的选项
    await _run_with_decision(session, turn, ("answer", "", "", ["帮我取消", "我自己在界面点停止"]))
    await session.close()

    records = _read_capture(capture)
    assert records[0]["response"]["error"]["code"] == -32602


@pytest.mark.asyncio
async def test_zcode_repeated_question_reports_each_time(tmp_path: Path) -> None:
    """zcode 同题重试逐次上报：去重与决定复用已删除（Issue #102）。

    zcode 被拒后退回老路用新的 requestId / toolCallId 再问同一个问题——两次
    都照常上报、各自等决定（_run_with_decision 对每条事件都下发 terminate）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_repeat_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("terminate", "", ""))
    await session.close()

    # 两次请求各上报一条；都拿到 -32001 专用错误码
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
    """zcode 授权类：决定是回答时，baton 回选中选项自带的 response 对象。"""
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


# ---- decline 决定（Issue #102：合成 DECLINE_TEXT 文本应答，用推荐答案继续）----


@pytest.mark.asyncio
async def test_zcode_question_decline_answers_with_recommended_text(
    tmp_path: Path,
) -> None:
    """zcode 提问类：decline 合成成文本应答进 content.answer，agent 继续执行。

    语义是「用户拒绝做选择，请用推荐答案继续」，不是放弃提问（旧形态
    {action: decline} 会让 zcode 把提问整个丢弃）。
    """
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
    """kimi 表单（无 _custom）：decline 走拒绝 + 接续，自动回复文本照常送达。

    与自由文本应答同一条接续通路（§7.1.7）：提问以拒绝形态应答 → baton 主动
    结束当前轮（内部取消，模型不再带着「用户未作答」继续跑，Issue #120）→
    DECLINE_TEXT 作为 role=user 的接续消息 → 同连接第二次 session/prompt →
    单个 turn_finished。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_decline_followup.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("decline", "", ""))
    await session.close()

    # 提问以拒绝形态应答（kimi 工具走「用户放弃」分支），接续文本是 DECLINE_TEXT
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
    # 单个 turn_finished（接续轮合并），turn 正常收尾
    finished = [event for event in events if event.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert finished[0].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_elicitation_decline_fills_custom_field(tmp_path: Path) -> None:
    """opencode 表单（带 _custom）：decline 直达——DECLINE_TEXT 填进自由填写字段。"""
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


# ---- 自由文本应答：直达与接续（协议文档 §7.1.3 / §7.1.7）----


@pytest.mark.asyncio
async def test_acp_elicitation_free_text_fills_custom_field(tmp_path: Path) -> None:
    """opencode 表单（带 _custom 自由填写字段）：空 choice + text 自动填进去。

    直达路径——server 不需要先选中「(other)」选项，baton 直接把 text 填进
    q0_custom 字段，模型看到的就是自由文本。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "", "我的自定义回答"))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {"q0_custom": "我的自定义回答"},
    }
    # 直达不触发接续：turn 正常收尾，无 role=user 的接续消息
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
    """kimi 表单（无 _custom）：空 choice + text 走拒绝 + 内部取消 + 同连接接续。

    一个 turn 内完整消化（协议文档 §7.1.7，Issue #120 修订）：提问以拒绝形态
    应答 → baton 主动结束当前轮（内部取消，首轮以 cancelled 收尾、不再等模型
    自然跑完）→ 上报 role=user 的接续消息 chunk → 同连接第二次 session/prompt
    （接续文本）→ 只上报一个 turn_finished（stop_reason 取末轮）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_followup_flow.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "", "改成直接告诉我结论，不用问了"))
    await session.close()

    # 提问以拒绝形态应答（kimi 工具走「用户放弃」分支）
    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {"action": "decline"}

    # 只有一个 turn_finished：接续轮不另报（stop_reason 取末轮）。首轮被内部
    # 取消、usage 不产出（fake 以 wait_cancel 收尾，无 stop usage），合并结果
    # 只剩末轮的 {inputTokens:50, outputTokens:5}
    finished = [event for event in events if event.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    assert events[-1].data["usage"] == {"input_tokens": 50, "output_tokens": 5}

    # 接续原文以 role=user 的消息 chunk 上报；末轮 assistant 正文照常上报
    # （首轮在取消与内部取消竞态下可能不发正文，场景脚本不再断言它）
    user_chunks = [
        event
        for event in events
        if event.event == EVENT_MESSAGE_CHUNK and event.data["role"] == "user"
    ]
    assert len(user_chunks) == 1
    assert user_chunks[0].data["content"] == {
        "type": "text",
        "text": "改成直接告诉我结论，不用问了",
    }
    # 接续原文带 human_input 标记（server 据此标 origin=human；回显不带）
    assert user_chunks[0].data["human_input"] is True
    assistant_texts = [
        event.data["content"].get("text")
        for event in events
        if event.event == EVENT_MESSAGE_CHUNK and event.data["role"] == "assistant"
    ]
    assert assistant_texts == ["好的，按你的说法继续"]
    # 接续消息在末轮正文之前（时序：接续 user 消息 → 末轮正文）
    assert events.index(user_chunks[0]) < events.index(
        next(
            event
            for event in events
            if event.event == EVENT_MESSAGE_CHUNK
            and event.data["role"] == "assistant"
            and event.data["content"].get("text") == "好的，按你的说法继续"
        )
    )


@pytest.mark.asyncio
async def test_kimi_free_text_reask_auto_declined_within_window(tmp_path: Path) -> None:
    """接续待发窗口里 agent 重问：自动按拒绝形态应答，不问用户。

    内部取消（Issue #120）把接续窗口压缩到「拒绝应答发出 → cancel 通知送达 →
    首轮 cancelled 收尾」的窄缝，端到端演练不可稳定构造；这里直接驱动会话层：
    接续文本已登记（_followup_text 置位）时再来一条同键提问，走重问分支——
    按拒绝形态应答、不重复上报、计数递增。重问不产生第二条 human_request
    事件（用户不被打扰），接续文本照常保留。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_followup_flow.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    # 模拟接续已登记（决定到达、内部取消已发出后的窗口态）
    session._followup_text = "改成直接告诉我结论，不用问了"
    session._followup_reasks = 0
    params = {
        "sessionId": "sess_fake_1",
        "toolCallId": "0:tool_reask",
        "mode": "form",
        "message": "这次要继续吗？",
        "requestedSchema": {
            "type": "object",
            "properties": {
                "q0": {
                    "type": "string",
                    "title": "这次要继续吗？",
                    "oneOf": [
                        {"const": "继续", "title": "继续"},
                        {"const": "暂停", "title": "暂停"},
                    ],
                }
            },
            "required": ["q0"],
        },
    }
    response = await session.handle_server_request("elicitation/create", params)
    assert response == {"action": "decline"}
    assert session._followup_reasks == 1
    assert session._followup_text == "改成直接告诉我结论，不用问了"
    await session.close()


@pytest.mark.asyncio
async def test_kimi_user_cancel_overrides_followup_abort(tmp_path: Path) -> None:
    """用户取消覆盖接续回填的内部取消（Issue #120）：接续文本作废，按取消收尾。

    决定唤醒（挂起 Future 恢复执行）与用户取消的到达顺序不定，两种顺序下都
    必须按用户取消收尾：不补发接续 prompt、不出现 role=user 的接续消息。
    """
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
            # 决定（自由文本 → 接续登记 + 内部取消）与用户取消接连发生：
            # 用户取消必须胜出
            assert session.resolve_human_request(
                event.data["request_id"], "answer", "", "改成直接告诉我结论，不用问了"
            )
            await session.cancel()
    await session.close()

    # 提问已按拒绝形态应答（接续文本登记过）
    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["response"]["result"] == {"action": "decline"}

    # 无接续补发：没有 role=user 的接续消息，turn 按用户取消收尾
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
    """授权类请求不放开自由文本应答：空 choice + text 以 -32602 回绝 agent。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_permission.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "", "就放行吧"))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == -32602
    assert "permission requests do not support free-text responses" in response["error"]["message"]
    # 授权类无接续：turn 正常收尾（工具失败由 agent 自己收场）
    assert events[-1].event == EVENT_TURN_FINISHED


def test_parse_question_answers_accepts_object_and_legacy_string_forms() -> None:
    """answers 的宽容解析：{choice, text} 对象（Issue #102 定稿）与旧字符串形态。

    解析不出的条目保留为空答案（数量不错位，由翻译层按「答案为空」回绝）。
    """
    from baton.providers.human_request import parse_question_answers

    answers = parse_question_answers(
        [
            {"choice": "继续", "text": "补充一句"},
            {"choice": ["a.py", "b.py"]},
            {"text": "纯自由输入"},
            "旧形态整串",
            42,
        ]
    )
    assert answers[0].choices == ("继续",)
    assert answers[0].text == "补充一句"
    assert answers[1].choices == ("a.py", "b.py")
    assert answers[2].choices == ()
    assert answers[2].text == "纯自由输入"
    assert answers[3].choices == ("旧形态整串",)
    assert answers[4].choices == ()
    assert parse_question_answers(None) == ()
    assert parse_question_answers("not-a-list") == ()


@pytest.mark.asyncio
async def test_zcode_permission_decline_replies_invalid_params(tmp_path: Path) -> None:
    """zcode 授权类不支持拒绝：-32602 应答 agent。

    decline 会先合成成文本应答（Issue #102），授权类没有自由文本语义——
    合成后的空选项在授权翻译里取不到选项，同样 -32602 回绝。
    """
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
    """zcode 同一问题连发两次、两次都 decline：各自上报、各自拿到文本应答。

    决定复用已删除（Issue #102）——同题重发照常重新问用户，decline 也逐次
    合成成 DECLINE_TEXT 应答。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("zcode_repeat_question.jsonl", capture)
    provider = _zcode_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = await _run_with_decision(session, turn, ("decline", "", ""))
    await session.close()

    # 两次请求各上报一条（重新问用户），都拿到 DECLINE_TEXT 文本应答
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
    """provider 声明之外的方法：维持现状应答（方法不存在 -32601）。"""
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
    # 没有上报人工请求
    assert [event for event in events if event.event == EVENT_HUMAN_REQUEST] == []
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_zcode_undeclared_method_keeps_method_not_found(tmp_path: Path) -> None:
    """zcode 声明之外的方法：维持现状应答（方法不存在 -32601）。"""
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
    """选项对不上时：baton 以参数非法（-32602）应答 agent，不悬挂。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "没有这个选项", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == -32602
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_unknown_decision_action_replies_invalid_params(tmp_path: Path) -> None:
    """决定动作不是 terminate / answer 时：baton 以参数非法（-32602）应答 agent。"""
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
    """probe 模式（没有 server 可询问）：人工请求照样上报，但不挂起等待。

    直接以终止语义应答（专用错误码 -32001）——agent 不悬挂。
    """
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
    # 人工请求照样上报了
    data = _human_request_data(events)
    assert data["kind"] == "question"
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


# ---- 表单形态的提问请求（ACP elicitation/create）与 opencode 提问授权请求 ----


def test_client_capabilities_declare_elicitation_form() -> None:
    """客户端能力里声明表单形态的提问。

    agent 只有看到客户端声明了 elicitation.form 才会把提问发出来
    （opencode 从 v2.0.22 起；v2.0.18 – v2.0.21 声明了也不发）。
    """
    capabilities = build_client_capabilities()
    assert capabilities["elicitation"] == {"form": {}}


@pytest.mark.asyncio
async def test_acp_elicit_answer_is_translated_to_accept_content(tmp_path: Path) -> None:
    """表单形态的提问：决定是回答时，baton 按字段名把答案填进 content。

    content 的键名就是 requestedSchema 里的字段名（q0），值是选中的选项文字。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session, turn, ("answer", "先说清楚需求再动手 (Recommended)", "")
    )
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["method"] == "elicitation/create"
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {"q0": "先说清楚需求再动手 (Recommended)"},
    }
    # 上报的是提问类：标题取字段的 title，正文取字段的 description；
    # 自由填写字段不再追加成 "(other)" 伪选项（Issue #102）
    data = _human_request_data(events)
    assert data["kind"] == "question"
    assert data["title"] == "继续方式"
    assert data["description"] == "这次任务你想用哪种方式继续？"
    assert data["options"] == [
        "先说清楚需求再动手 (Recommended)",
        "先看当前代码状态",
        "直接给我一个方案",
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
    """kimi 和 opencode 的多问题表单都逐问上报，并把答案写回各自字段。

    自由填写字段不再追加成 "(other)" 伪选项（Issue #102）——两边的选项
    列表完全一致，自由输入走每问输入框（见逐问自由输入的用例）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy(scenario_file, capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session,
        turn,
        ("answer", "", "", ["暂停", "只跑相关测试", "提交并推送"]),
    )
    await session.close()

    data = _human_request_data(events)
    questions = [
        ("End 节点", "结束方式怎么选？", ["继续", "暂停", "取消"]),
        ("验证", "测试范围怎么定？", ["运行全部测试", "只跑相关测试"]),
        ("后续", "提交后做什么？", ["提交并推送", "只保留本地修改"]),
    ]
    assert data["title"] == "End 节点"
    assert data["description"] == "结束方式怎么选？\n\n测试范围怎么定？\n\n提交后做什么？"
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
        "content": {"q0": "暂停", "q1": "只跑相关测试", "q2": "提交并推送"},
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
    """某一问用了其他问题的选项时回绝，不能把答案写到错误的字段。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy(scenario_file, capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(
        session,
        turn,
        ("answer", "", "", ["暂停", "继续", "提交并推送"]),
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
    """自由填写字段不进选项列表（Issue #102）：伪选项 "(other)" 不再出现。

    自由输入由会话层的直达路径填进 q0_custom（模型看到的就是自由文本）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "", "我自己写"))
    await session.close()

    data = _human_request_data(events)
    assert all("(other)" not in option for option in data["options"])
    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {"q0_custom": "我自己写"},
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_elicit_multi_question_free_text_fills_each_custom_field(
    tmp_path: Path,
) -> None:
    """opencode 多问题表单的逐问自由输入：写进各问自己的 _custom 字段。

    逐问 {choice, text}（Issue #102）：有选项走选项，自由输入优先写该问的
    自由填写字段（选项不再重复写——opencode 两个都填时模型看到自由文本）。
    """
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
                {"choice": "暂停", "text": ""},
                {"choice": "", "text": "只跑改过的"},
                {"choice": "提交并推送", "text": "尽快推"},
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
        "content": {"q0": "暂停", "q1_custom": "只跑改过的", "q2_custom": "尽快推"},
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_kimi_multi_question_free_text_continues_in_turn(tmp_path: Path) -> None:
    """kimi 多问题表单（无 _custom）的逐问自由输入：整体转接续送达。

    任一问写不回就整段走接续（§7.1.7，Issue #120 修订）：逐问答案拼成一段
    文本，baton 主动结束当前轮（内部取消），接续文本补发为第二个 prompt，
    单个 turn_finished。
    """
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
                {"choice": "暂停", "text": ""},
                {"choice": "", "text": "只跑改过的"},
                {"choice": "提交并推送", "text": ""},
            ],
        ),
    )
    await session.close()

    # 提问以拒绝形态应答；接续文本逐问拼装（选择 / 回答 各自标注）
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
        "text": 'End 节点: chose "暂停"\n验证: answered "只跑改过的"\n后续: chose "提交并推送"',
    }
    finished = [event for event in events if event.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert finished[0].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_elicit_terminate_replies_special_error_code(tmp_path: Path) -> None:
    """表单形态的提问：决定是终止时，同样以专用错误码 -32001 应答 agent。"""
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
    """选项对不上时：baton 以参数非法（-32602）应答 agent，不悬挂。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_opencode.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "没有这个选项", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["error"]["code"] == -32602
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_elicit_multiselect_answer_is_array(tmp_path: Path) -> None:
    """多选字段（type 为 array）：答案的值是数组，其余是字符串。"""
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
    """自由填写字段排在前面时不算问题，后面的两个真正问题字段都保留。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_custom_first.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "", "", ["直接继续", "改代码"]))
    await session.close()

    data = _human_request_data(events)
    assert data["title"] == "继续方式"
    assert data["description"] == "这次任务你想用哪种方式继续？\n\n接下来做什么？"
    assert data["options"] == ["直接继续", "先说方案", "改代码"]
    assert data["questions"] == [
        {
            "header": "继续方式",
            "question": "这次任务你想用哪种方式继续？",
            "options": ["直接继续", "先说方案"],
            "option_details": [
                {"label": "直接继续", "description": "按现在的理解直接往下做"},
                {"label": "先说方案", "description": "先把方案说一遍再动手"},
            ],
        },
        {"header": "下一步", "question": "接下来做什么？", "options": ["改代码"]},
    ]
    records = _read_capture(capture)
    assert len(records) == 1
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {
        "action": "accept",
        "content": {"q0": "直接继续", "q1": "改代码"},
    }


@pytest.mark.asyncio
async def test_acp_elicit_probe_mode_terminates_without_waiting(tmp_path: Path) -> None:
    """probe 模式（没有 server 可询问）：表单提问照样上报，但不挂起等待。"""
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
    """字段里既没有 oneOf 也没有 enum：选项为空，给出任何选项都被回绝。

    此时客户端无从选择，只能终止本轮（协议文档 §7.1.2 的边界说明）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_elicit_no_options.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "随便写一个", ""))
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
    """opencode 的提问授权请求：直接自动放行，不上报成人工请求。

    那条请求（toolCall.title 是 "question"）只是要放行提问工具，问题本身走
    elicitation/create——自动放行只放这一次，绝不放行「以后都放行」。
    """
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
    # 没有上报人工请求
    assert [event for event in events if event.event == EVENT_HUMAN_REQUEST] == []
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_acp_opencode_question_flow_reports_one_human_request(tmp_path: Path) -> None:
    """opencode 连发两条请求时：只多一条自动放行，提问仍然只有一条。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_opencode_question_flow.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "在当前目录直接继续（推荐）", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 2
    # 第一条：授权请求，自动放行（只放这一次）
    assert records[0]["method"] == "session/request_permission"
    assert records[0]["response"]["result"] == {
        "outcome": {"outcome": "selected", "optionId": "once"}
    }
    # 第二条：真正的提问，挂起上报后按答案应答
    assert records[1]["method"] == "elicitation/create"
    assert records[1]["response"]["result"] == {
        "action": "accept",
        "content": {"q0": "在当前目录直接继续（推荐）"},
    }
    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    assert requests[0].data["kind"] == "question"
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_question_kimi_still_judged_as_question(tmp_path: Path) -> None:
    """kimi 的提问类判断不受影响：title 是 AskUserQuestion 仍是提问类。

    opencode 的提问授权请求（title 是 "question"）被单独处理，不改这条规则。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_question_kimi.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "继续", ""))
    await session.close()

    data = _human_request_data(events)
    assert data["kind"] == "question"
    assert data["title"] == "AskUserQuestion"


# ---- kimi 的表单形态（真实载荷来自 kimi 2.1.1 的抓包）----


@pytest.mark.asyncio
async def test_kimi_form_uses_message_as_description(tmp_path: Path) -> None:
    """kimi 的表单：字段没有 description，正文取 params.message。

    kimi 2.1.1 的表单与 opencode 有三处不同：没有自由填写字段、required 非空、
    字段没有 description（正文在 params.message 里）。载荷取自真机抓包
    （报告 .opencode/bugs/kimi-v211-question-verification.md §4.2）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_elicit_question.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "继续", ""))
    await session.close()

    data = _human_request_data(events)
    assert data["kind"] == "question"
    # 标题取字段的 title，正文回退取 params.message
    assert data["title"] == "这次要继续吗？"
    assert data["description"] == "这次要继续吗？"
    # kimi 没有自由填写字段：选项里没有「(other)」那一项
    assert data["options"] == ["继续", "暂停"]
    # 底层请求标识带上（去重要用）
    assert data["tool_call_id"] == "0:tool_2RBnb16tVBcJCPho6bbz59ue"


@pytest.mark.asyncio
async def test_kimi_form_answer_is_translated_to_field_content(tmp_path: Path) -> None:
    """kimi 的表单：答案按字段名填进 content（q0）。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_elicit_question.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "继续", ""))
    await session.close()

    records = _read_capture(capture)
    assert len(records) == 1
    assert records[0]["method"] == "elicitation/create"
    response = records[0]["response"]
    assert response is not None
    assert response["result"] == {"action": "accept", "content": {"q0": "继续"}}
    assert events[-1].event == EVENT_TURN_FINISHED


def test_zcode_request_has_no_tool_call_id() -> None:
    """zcode 的请求没有底层标识：tool_call_id 取 null，不参与去重。"""
    from baton.providers.human_request import normalize_zcode_user_input

    request = normalize_zcode_user_input(
        {
            "prompt": "要继续吗？",
            "questions": [
                {
                    "header": "继续方式",
                    "question": "要继续吗？",
                    "options": [{"label": "继续", "value": "继续"}],
                }
            ],
        },
        "hr_1",
    )
    assert request.tool_call_id is None
    assert request.to_payload()["tool_call_id"] is None


# ---- 重复请求：不再合并（去重与决定复用已删除，Issue #102）----


@pytest.mark.asyncio
async def test_repeated_request_reports_each_time(tmp_path: Path) -> None:
    """同一个底层请求（toolCallId 相同）重复上报：各报各的，各自等决定。

    实测场景（kimi 2.1.1）：elicitation/create 被拒后 kimi 拿同一个 toolCallId
    退回 session/request_permission 再问一次。去重与决定复用删除后（Issue #102），
    两条都照常上报、各自拿到决定（_run_with_decision 对每条事件都下发 answer）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_elicit_fallback.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "继续", ""))
    await session.close()

    # 两条人工请求各自上报（request_id 不同），agent 那边两条都收到应答
    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 2
    assert requests[0].data["tool_call_id"] == "0:tool_2RBnb16tVBcJCPho6bbz59ue"
    assert requests[0].data["request_id"] != requests[1].data["request_id"]
    records = _read_capture(capture)
    assert len(records) == 2
    assert records[0]["method"] == "elicitation/create"
    assert records[0]["response"]["result"] == {"action": "accept", "content": {"q0": "继续"}}
    assert records[1]["method"] == "session/request_permission"
    assert records[1]["response"]["result"] == {
        "outcome": {"outcome": "selected", "optionId": "q0_opt_0"}
    }
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_gate_shares_pending_future_for_duplicate_key() -> None:
    """gate 对未决期间的同键重发共用同一个挂起：不重复上报、决定一起生效。

    未决去重（Issue #106 恢复）：zcode 对未应答的 requestUserInput 每 10 秒
    重发（实测 2 分钟 17 条、超时放弃）。共用挂起后 server 只看到一次提问，
    决定（或放弃）下来所有底层请求一起得到应答——删除期间曾出现 16 条重发
    永久无响应、turn 卡死（现场 cs_01m70v2btm86z17pats6wwdjhy）。
    """
    from baton.providers.human_request import HumanRequest, HumanRequestGate

    gate = HumanRequestGate()
    gate.bind_session("cs_1")
    base = dict(kind="question", title="t", description="d", options=("继续",))
    one = HumanRequest(request_id="hr_1", **base)
    two = HumanRequest(request_id="hr_2", **base)  # 未决期间重发（同文本键）
    future_1 = gate.register(one)
    future_2 = gate.register(two)

    # 同一个 Future、只有一条上报通知
    assert future_2 is future_1
    assert gate.take_notice() is not None
    assert gate.take_notice() is None

    # 决定命中任意一条 request_id，两条一起被唤醒
    assert gate.resolve("hr_2", "answer", "继续", "") is True
    assert future_1.done() and future_2.done()
    assert future_1.result().choice == "继续"

    # 共享条目全部结束后键被清掉：再来的同键请求是新的一问（决定复用不恢复）
    gate.unregister("hr_1")
    gate.unregister("hr_2")
    three = HumanRequest(request_id="hr_3", **base)
    future_3 = gate.register(three)
    assert future_3 is not future_1
    assert gate.take_notice() is not None
    gate.release_all()


@pytest.mark.asyncio
async def test_gate_close_all_self_resolved_closes_every_pending_question() -> None:
    """agent 放弃提问时关闭全部挂起提问（含共用挂起的全部重发条目）。

    Issue #106 现场：17 条挂起只关了最早 1 条，其余 16 条永久无响应把 turn
    卡死。closed 列表最早在前（上报 closed 事件用首条）；授权类不动。
    """
    from baton.providers.human_request import (
        DECISION_CLOSED,
        HumanRequest,
        HumanRequestGate,
    )

    gate = HumanRequestGate()
    gate.bind_session("cs_1")
    question = dict(kind="question", title="t", description="d", options=("继续",))
    first = gate.register(HumanRequest(request_id="hr_1", **question))
    gate.register(HumanRequest(request_id="hr_2", **question))  # 同键重发，共用 first
    other = gate.register(
        HumanRequest(
            request_id="hr_3", kind="question", title="t2", description="d2", options=("停止",)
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
    # 三条提问全部关闭（共用挂起只唤醒一次），最早在前；授权类保持挂起
    assert [request.request_id for request in closed] == ["hr_1", "hr_2", "hr_3"]
    assert first.result().action == DECISION_CLOSED
    assert other.result().action == DECISION_CLOSED
    assert not permission.done()
    # 挂起表只剩授权类，未决键全部清空
    assert gate.close_all_self_resolved() == []
    gate.release_all()
    assert permission.cancelled()


def test_multiselect_answers_are_arrays() -> None:
    """多选问题的逐问答案：zcode 的 answers 映射值是数组（原生多选形态）。"""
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
        title="改哪些",
        description="改哪些文件？",
        options=("a.py", "b.py"),
        questions=(
            RequestQuestion(
                header="改哪些",
                question="改哪些文件？",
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
        "content": {"answers": {"改哪些文件？": ["a.py", "b.py"]}},
    }


def test_acp_multiselect_content_is_array_and_text_without_custom_needs_followup() -> None:
    """ACP 表单多选字段的值是数组；自由输入没有 _custom 字段时返回 None（接续）。"""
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
                header="必改",
                question="必改哪些？",
                options=("a.py", "b.py"),
                field="q0",
                multi=True,
            ),
            RequestQuestion(header="可选", question="还想改哪个？", options=("c.py",), field="q1"),
        ),
    )
    # 多选 → 数组；另一问纯自由输入且没有 _custom 字段 → None（整体转接续）
    decision = HumanRequestDecision(
        action="answer",
        answers=(
            QuestionAnswer(choices=("a.py", "b.py")),
            QuestionAnswer(text="先不动"),
        ),
    )
    assert acp_multi_answer_content(request, decision) is None
    # 接续文本逐问拼装（选择 / 回答 各自标注）
    assert (
        answers_followup_text(request, decision)
        == '必改: chose "a.py, b.py"\n可选: answered "先不动"'
    )

    # 没有自由输入时全部可写回：多选字段是数组、单选是字符串
    writable = HumanRequestDecision(
        action="answer",
        answers=(QuestionAnswer(choices=("a.py",)), QuestionAnswer(choices=("c.py",))),
    )
    assert acp_multi_answer_content(request, writable) == {"q0": ["a.py"], "q1": "c.py"}


@pytest.mark.asyncio
async def test_acp_question_subagent_is_passed_to_event_envelope(tmp_path: Path) -> None:
    """子代理的人工请求：请求载荷 _meta 里的子代理信号透传进事件 envelope。

    opencode 实测：子代理的 elicitation/create 带
    _meta.opencode/child-session——补丁翻译后 human_request 事件的
    envelope.subagent = title（Issue #51 的子代理归属）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_question_subagent.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "继续", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    # 子代理归属在 envelope 上，不在 data 里（与其他事件的口径一致）
    assert requests[0].subagent == "explore"
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_question_subagent_prefix_fallback(tmp_path: Path) -> None:
    """子代理的提问不带 _meta 时：按 toolCallId 的 session 前缀回退登记表。

    opencode v2.1.2 实测：elicitation/create 不带 _meta，只带子代理 session
    前缀的 toolCallId（"ses_xxx:call_yyy"）；session/update 里的私有信号
    登记过「session id → 名称」后，提问事件的 envelope.subagent 应取到该
    名称，而不是错误地落到主流程（2026-11-04 线上事故的修复）。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_question_subagent_prefix.jsonl", capture)
    provider = _acp_provider(scenario)
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")
    events = await _run_with_decision(session, turn, ("answer", "继续", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    # 回退解析命中登记表：归属是子代理名，不是 None（None 会渲染进主流程）
    assert requests[0].subagent == "explore"
    # 登记来源的那条 tool_call 事件照常归属子代理（既有行为不变）
    tools = [event for event in events if event.event == "tool_call"]
    assert tools and all(event.subagent == "explore" for event in tools)
    assert events[-1].event == EVENT_TURN_FINISHED


@pytest.mark.asyncio
async def test_acp_question_main_session_prefix_stays_null(tmp_path: Path) -> None:
    """主 agent 的提问（toolCallId 无 session 前缀、无 _meta）：回退解析不误报。

    主 agent 的工具调用 id 是裸 id（没有冒号），前缀取不到，登记表查不中，
    envelope.subagent 保持 None——回退只补漏，不发明归属。
    """
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_question_subagent_prefix.jsonl", capture)
    # 主 agent 先登记子代理（同场景），再把提问的 toolCallId 换成裸 id：
    # 即使登记表里有别的子代理，裸 id 也绝不能蹭到归属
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
    events = await _run_with_decision(session, turn, ("answer", "继续", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    assert requests[0].subagent is None


@pytest.mark.asyncio
async def test_acp_question_without_subagent_signal_keeps_null(tmp_path: Path) -> None:
    """请求载荷没有子代理信号：envelope.subagent 如实为 None，不做假归属。"""
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_question_subagent.jsonl", capture)
    # 去掉 _meta：同样的 opencode 补丁，翻译不出归属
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
    events = await _run_with_decision(session, turn, ("answer", "继续", ""))
    await session.close()

    requests = [event for event in events if event.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    assert requests[0].subagent is None


# ---- 全链路（mock server 驱动）----


def _entry(name: str, scenario: Path) -> ProviderEntry:
    """以 fake_agent 构建 catalog 条目（run_main 经 CATALOG 解析）。"""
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
    """全链路：人工请求上报 → server 下发决定 → agent 收到应答 → turn 收尾。"""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)
    server = MockServer(human_request_decisions=[{"action": "answer", "choice": "继续"}])
    await server.start()
    try:
        code = await _run_once(server, _entry("fake_hr", scenario), "cs_1", str(tmp_path))
        assert code == 0
        # 人工请求事件上报了（kimi 的 "Skip" 不进选项，Issue #102）
        requests = _events_of(server, "human_request")
        assert len(requests) == 1
        assert requests[0]["data"]["kind"] == "question"
        assert requests[0]["data"]["options"] == ["继续", "暂停"]
        # server 下发了决定命令
        assert len(server.human_request_commands) == 1
        command = server.human_request_commands[0]
        assert command["cmd"] == "human_request_resolve"
        assert command["request_id"] == requests[0]["data"]["request_id"]
        assert command["action"] == "answer"
        assert command["choice"] == "继续"
        # agent 收到了翻译好的应答
        records = _read_capture(capture)
        assert len(records) == 1
        assert records[0]["response"]["result"] == {
            "outcome": {"outcome": "selected", "optionId": "q0_opt_0"}
        }
        # turn 完整收尾
        assert server.event_types().count("turn_finished") == 1
        assert server.event_types()[-1] == "turn_finished"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_e2e_human_request_terminate(tmp_path: Path, monkeypatch) -> None:
    """全链路：决定是终止时，agent 收到专用错误码，turn 照常收尾。"""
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
    """全链路：同一问题重复上报逐次进行（去重与决定复用已删除，Issue #102）。

    实测场景（kimi 2.1.1）：elicitation/create 之后 kimi 拿同一个 toolCallId
    退回 session/request_permission 再问一次——server 收到两条 human_request
    事件、各下发一条决定命令，agent 两条请求都收到应答。
    """
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("kimi_elicit_fallback.jsonl", capture)
    server = MockServer(
        human_request_decisions=[
            {"action": "answer", "choice": "继续"},
            {"action": "answer", "choice": "继续"},
        ]
    )
    await server.start()
    try:
        code = await _run_once(server, _entry("fake_kimi_hr", scenario), "cs_1", str(tmp_path))
        assert code == 0
        # 两条人工请求各自上报（request_id 不同）
        requests = _events_of(server, "human_request")
        assert len(requests) == 2
        assert requests[0]["data"]["tool_call_id"] == "0:tool_2RBnb16tVBcJCPho6bbz59ue"
        assert requests[0]["data"]["request_id"] != requests[1]["data"]["request_id"]
        # 各下发了一条决定
        assert len(server.human_request_commands) == 2
        assert server.human_request_commands[0]["choice"] == "继续"
        # agent 那边两条请求都收到了应答
        records = _read_capture(capture)
        assert len(records) == 2
        assert records[0]["response"]["result"] == {
            "action": "accept",
            "content": {"q0": "继续"},
        }
        assert records[1]["response"]["result"] == {
            "outcome": {"outcome": "selected", "optionId": "q0_opt_0"}
        }
        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_e2e_human_request_survives_disconnect(tmp_path: Path, monkeypatch) -> None:
    """断线重连时挂起请求的恢复：断线前的上报事件重发后，server 仍能决定。

    时序：连接在收到 human_request 事件后被掐断 → baton 主动重连 → 暂存事件
    整体重发 → server 收到重发的那条事件后下发决定 → agent 收到应答。
    """
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    monkeypatch.setattr("baton.upstream.ws.MAX_BACKOFF", 0.2)
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)
    # 事件顺序：session_started(1) → turn_started(2) → human_request(3)
    server = MockServer(
        drop_after_events=3,
        human_request_decisions=[{"action": "answer", "choice": "继续"}],
        # 第 1 次连接只收事件不下决定；重连后的第 2 次连接才下发
        human_request_decide_from_attach=2,
    )
    await server.start()
    try:
        code = await _run_once(server, _entry("fake_hr3", scenario), "cs_1", str(tmp_path))
        assert code == 0
        # 确实重连过
        assert server.attach_count >= 2
        # 收到的事件 event_id 无重复（重发被去重）
        ids = [event["event_id"] for event in server.events]
        assert len(ids) == len(set(ids))
        requests = _events_of(server, "human_request")
        assert len(requests) == 1
        # 决定在重连之后下发
        assert len(server.human_request_commands) == 1
        assert server.human_request_commands[0]["action"] == "answer"
        # agent 收到了应答
        records = _read_capture(capture)
        assert len(records) == 1
        assert records[0]["response"]["result"] == {
            "outcome": {"outcome": "selected", "optionId": "q0_opt_0"}
        }
        # turn 完整收尾
        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_e2e_late_resolve_command_is_rejected(tmp_path: Path, monkeypatch) -> None:
    """迟到的决定命令：baton 回 bad_params（幂等回绝），turn 不受影响。

    场景：server 先发一条指向不存在请求的决定，再发一条正确的决定。
    """
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    capture = tmp_path / "capture.jsonl"
    scenario = _scenario_copy("acp_human_question.jsonl", capture)
    server = MockServer(
        command_on_event={
            "human_request": [
                {
                    "cmd": "human_request_resolve",
                    "cmd_id": "cmd_hr_bad",
                    "request_id": "hr_不存在",
                    "action": "terminate",
                },
                {
                    "cmd": "human_request_resolve",
                    "cmd_id": "cmd_hr_good",
                    "request_id": "hr_1",
                    "action": "answer",
                    "choice": "继续",
                },
            ]
        }
    )
    await server.start()
    try:
        code = await _run_once(server, _entry("fake_hr4", scenario), "cs_1", str(tmp_path))
        assert code == 0
        # 找不到对应请求的决定被回绝
        errors = _events_of(server, "error")
        bad = [e for e in errors if e["data"]["code"] == "bad_params"]
        assert len(bad) == 1
        assert bad[0]["cmd_id"] == "cmd_hr_bad"
        # 正确的决定仍然生效，turn 完整收尾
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
    """决定命令的 session 与连接不符：回 session_mismatch，不执行。"""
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

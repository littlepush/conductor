"""codex 会话交互集成测试：经真实子进程 + stdio 方言全链路（fake codex app）。

覆盖：new / resume 建会话、prompt 事件流顺序与 usage 键形、cancel
（turn/interrupt → interrupted）、提问挂起与应答翻译（itemId 标识键）、
提问被 agent 自行结束的防护（item 终态关联）、turn/start 降级梯子、
进程崩溃、--agent 拒绝、metadata 采集解析（model/list 分页 + skills）。
"""

import json
import sys
from pathlib import Path

import pytest

from baton.catalog import ProviderEntry, StartupCheckError
from baton.events import (
    EVENT_ERROR,
    EVENT_HUMAN_REQUEST,
    EVENT_HUMAN_REQUEST_CLOSED,
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    EVENT_USAGE,
)
from baton.metadata.codex_rpc import CodexRpcCollector
from baton.providers.base import Binding, TurnContext
from baton.providers.codex.session import CodexProvider
from baton.providers.human_request import (
    DECLINE_TEXT,
    KIND_QUESTION,
    normalize_codex_async_questions,
)

TESTS_DIR = Path(__file__).parent
FAKE_APP = TESTS_DIR / "fake_agent" / "codex_app.py"
SCENARIOS = TESTS_DIR / "fixtures" / "codex_scenarios"
PROMPT = [{"type": "text", "text": "测试 prompt"}]


@pytest.fixture(scope="module")
def codex_shim(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """把 fake app 包成可直接执行的 shim：spawn 形态与真机对齐——
    command 是二进制本体、`app-server` 是子命令参数。此前用
    `sys.executable + 脚本路径` 的形态经不起子命令前的全局选项（baton 注入
    `-c features.…=true` 时会被 python 解释器当成自己的 -c 吃掉），shim 经
    shebang 直接拉起，注入参数原样到达 fake app 的 sys.argv。"""
    shim_dir = tmp_path_factory.mktemp("codex_shim")
    shim = shim_dir / "codex"
    shim.write_text(
        "#!/usr/bin/env python3\n"
        "import runpy\n"
        f"runpy.run_path({str(FAKE_APP)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return shim


def make_provider(scenario: str, shim: Path) -> CodexProvider:
    """以 fake codex app 为后端构建 CodexProvider（command 指向 shim，本身是
    绝对路径——三层解析的本地覆盖层直接命中）。"""
    entry = ProviderEntry(
        name="codex",
        mode="codex",
        command=str(shim),
        args=["app-server", "--script", str(SCENARIOS / scenario)],
        compat_patch="none",
        metadata_collectors=("codex-rpc",),
        auth_probe="codex",
    )
    return CodexProvider(entry)


async def run_turn(
    provider: CodexProvider,
    workdir: str,
    binding: Binding | None,
    blocks: list[dict] | None = None,
) -> tuple[object, list]:
    """open_session + 一个完整 turn，返回 (session, 事件列表)。"""
    session = await provider.open_session(workdir, binding)
    turn = TurnContext(session_id="cs_1", provider="codex")
    events: list = []
    async for event in session.prompt(turn, blocks or PROMPT):
        events.append(event)
    await session.close()
    return session, events


def read_markers(workdir: str) -> list[str]:
    path = Path(workdir) / "codex_markers.txt"
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8").splitlines()


@pytest.fixture
def workdir(tmp_path: Path) -> str:
    """会话 workdir（= fake 子进程的 cwd）；marker 文件都落在这里，用例间隔离。"""
    return str(tmp_path)


@pytest.mark.asyncio
async def test_new_flow_end_to_end(workdir: str, codex_shim: Path) -> None:
    """new 建会话；事件流 turn_started → chunk/tool/usage → turn_finished；
    usage v2 separates cache and reasoning from native input and output."""
    provider = make_provider("codex_basic_turn.jsonl", codex_shim)
    await provider.start()
    session, events = await run_turn(provider, workdir, Binding(None))

    assert session.resumed == "new"
    assert session.agent_session_id == "thread_fake_1"
    assert session.agent_info.agent_name == "codex"
    assert session.agent_info.agent_version == "0.167.0-test"
    assert events[0].event == EVENT_TURN_STARTED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    usage = events[-1].data["usage"]
    assert usage == {
        "usage_schema_version": 2,
        "input_tokens": 46,
        "output_tokens": 8,
        "cache_read_tokens": 50,
        "cache_write_tokens": 4,
        "reasoning_output_tokens": 2,
        "total_tokens": 110,
        "usage_status": "complete",
        "usage_error": None,
        "used": 110,
        "size": 272000,
    }

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assistant_texts = [
        (e.data["role"], e.data["content"]["text"]) for e in chunks if e.data["role"] == "assistant"
    ]
    assert ("assistant", "你好") in assistant_texts
    # completed 只补差额不重发（text 与已流出一致 → 无重复 chunk）
    assert assistant_texts.count(("assistant", "你好")) == 1
    reasoning = [e for e in chunks if e.data["role"] == "reasoning"]
    assert reasoning and reasoning[0].data["content"]["text"] == "想一想"

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    # Bash 工具 + cat 命令：toolmap 按 shell 命令嗅探，cat 归 read_file
    assert tools[0].data["title"] == "Bash"
    final_tool = [t for t in tools if t.data["tool_call_id"] == "c1"][-1]
    assert final_tool.data["status"] == "completed"
    assert final_tool.data["action"] == "read_file"

    usage_events = [e for e in events if e.event == EVENT_USAGE]
    assert usage_events and usage_events[-1].data["used"] == 110


@pytest.mark.asyncio
async def test_resume_flow_binding(workdir: str, codex_shim: Path) -> None:
    """binding 命中走 thread/resume（threadId 方式）。"""
    provider = make_provider("codex_resume_interrupt.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding("thread_prev_1"))
    assert session.resumed == "resume"
    assert session.agent_session_id == "thread_prev_1"
    await session.close()


@pytest.mark.asyncio
async def test_delayed_resume_usage_precedes_current_turn_usage(
    workdir: str, codex_shim: Path
) -> None:
    """Queue order separates a delayed resume snapshot from current-turn usage."""

    provider = make_provider("codex_resume_usage.jsonl", codex_shim)
    await provider.start()
    session, events = await run_turn(provider, workdir, Binding("thread_prev_1"))
    assert session.resumed == "resume"
    usage = events[-1].data["usage"]
    assert usage["usage_status"] == "complete"
    assert usage["total_tokens"] == 130
    assert usage["input_tokens"] == 20
    assert usage["cache_read_tokens"] == 80
    assert usage["output_tokens"] == 20
    assert usage["reasoning_output_tokens"] == 10


@pytest.mark.asyncio
async def test_cancel_via_interrupt(workdir: str, codex_shim: Path) -> None:
    """cancel → turn/interrupt → interrupted → cancelled 终态。"""
    provider = make_provider("codex_resume_interrupt.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding("thread_prev_1"))
    turn = TurnContext(session_id="cs_1", provider="codex")

    async def cancel_soon() -> None:
        import asyncio

        await asyncio.sleep(0.2)
        await session.cancel()

    import asyncio

    task = asyncio.create_task(cancel_soon())
    events = [event async for event in session.prompt(turn, PROMPT)]
    await task
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "cancelled"
    assert "turn/interrupt" in read_markers(workdir)


@pytest.mark.asyncio
async def test_human_request_answer_roundtrip(workdir: str, codex_shim: Path) -> None:
    """提问挂起 → human_request 事件 → 决定应答 → 按 itemId 回答 → agent 继续。"""
    provider = make_provider("codex_question.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="codex")

    async def decide_soon() -> None:
        import asyncio

        for _ in range(100):
            await asyncio.sleep(0.05)
            pending = session._human_gate.pending_questions()  # noqa: SLF001 - 测试钩子
            if pending:
                resolved = session.resolve_human_request(
                    pending[0].request_id, "answer", "内网", "", None
                )
                assert resolved
                return
        pytest.fail("3 秒内没有出现挂起中的提问")

    import asyncio

    task = asyncio.create_task(decide_soon())
    events = [event async for event in session.prompt(turn, PROMPT)]
    await task
    await session.close()

    requests = [e for e in events if e.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    payload = requests[0].data
    assert payload["kind"] == KIND_QUESTION
    assert payload["tool_call_id"] == "qi_1"
    assert payload["options"] == ["内网", "公网"]
    # agent 收到按问题 id 写回的答案后继续（after_events 的 chunk 已流出）
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK and e.data["role"] == "assistant"]
    assert any(e.data["content"]["text"] == "已按答案继续" for e in chunks)
    # fake 侧记录的应答内容：按问题 id 写回
    captured = [line for line in read_markers(workdir) if line.startswith("__captured__question:")]
    assert captured, "fake app 应记录到提问的应答"
    answers = json.loads(captured[0].split(":", 1)[1])
    assert answers == {"answers": {"q0": {"answers": ["内网"]}}}


@pytest.mark.asyncio
async def test_question_self_resolved_by_item_terminal(workdir: str, codex_shim: Path) -> None:
    """提问挂起期间对应 item 到达终态 → 关闭挂起并上报 human_request_closed。"""
    provider = make_provider("codex_question_self_resolved.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    # 提问照常上报（请求先于旁路 item 终态到达）
    requests = [e for e in events if e.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    closed = [e for e in events if e.event == EVENT_HUMAN_REQUEST_CLOSED]
    assert len(closed) == 1
    assert closed[0].data["reason"] == "agent_self_resolved"
    assert closed[0].data["request_id"] == requests[0].data["request_id"]
    # turn 正常收尾（防护应答后 fake 推终态帧）
    assert events[-1].event == EVENT_TURN_FINISHED
    # fake 收到的防护应答是逐问空 answers（DECISION_CLOSED 的干净退出形态）
    captured = [line for line in read_markers(workdir) if line.startswith("__captured__question2:")]
    assert captured
    answers = json.loads(captured[0].split(":", 1)[1])
    assert answers == {"answers": {"q0": {"answers": []}}}


@pytest.mark.asyncio
async def test_turn_start_ladder_degrades_effort(workdir: str, codex_shim: Path) -> None:
    """turn/start 原样被拒 → 去 effort 重试成功：thought_level 降级原因记录。"""
    provider = make_provider("codex_reject_then_ok.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(
        workdir, Binding(None), thought_level="ultra", model="gpt-6.1-sol"
    )
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert session.thought_level_apply_error is not None
    assert "thought_level_apply_failed" in session.thought_level_apply_error
    assert session.model_apply_error is None  # model 随成功那一次生效
    # fake 对被拒的那次不留 marker（reject 短路）；成功的那次不带 effort
    attempts = [line for line in read_markers(workdir) if line.startswith("turn/start:")]
    assert len(attempts) == 1
    assert "effort=None" in attempts[0]
    assert "model=gpt-6.1-sol" in attempts[0]


@pytest.mark.asyncio
async def test_turn_start_strips_provider_prefix_from_model(workdir: str, codex_shim: Path) -> None:
    """目录 id 形态的 --model（openai/gpt-5.6-sol）下发前还原成 codex 原生裸名。

    codex 的 model/list 返回裸 id，目录里的 provider 前缀是采集层拼的；
    带前缀原样下发会被 codex 拒（modelNotFound，GitLab Issue #179）。
    """
    provider = make_provider("codex_basic_turn.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), model="openai/gpt-5.6-sol")
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] != "error"
    attempts = [line for line in read_markers(workdir) if line.startswith("turn/start:")]
    assert len(attempts) == 1
    # 下发的是裸名：目录前缀 openai/ 已拆掉
    assert "model=gpt-5.6-sol" in attempts[0]


def test_native_model_id_variants() -> None:
    """_native_model_id：目录 id 拆裸名、裸名原样放行、多段前缀取最后一段。"""
    from baton.providers.codex.session import _native_model_id

    assert _native_model_id("openai/gpt-5.6-sol") == "gpt-5.6-sol"
    assert _native_model_id("gpt-5.6-sol") == "gpt-5.6-sol"
    # rpartition 语义：provider 段自身含 / 也取最后一段（对齐 zcode 拆法）
    assert _native_model_id("account:plan/gpt-x") == "gpt-x"


@pytest.mark.asyncio
async def test_turn_start_sends_sandbox_policy(workdir: str, codex_shim: Path) -> None:
    """turn/start 带沙箱策略（Issue #187）：dangerFullAccess 全放开。

    受限沙箱（#182 的 workspace-write）实测把 Chrome（子进程继承 seatbelt
    档案启动即死）、swift test（嵌套沙箱被拒）、git worktree（.git 只读）
    全拦下；编排场景与 kimi / zcode / cursor 的无沙箱形态对齐。turn 级
    覆盖还负责把旧版本 binding 恢复的线程抬到全放开。
    """
    provider = make_provider("codex_basic_turn.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert session.sandbox_apply_error is None  # 当前 fake（模拟新版）接受
    attempts = [line for line in read_markers(workdir) if line.startswith("turn/start:")]
    assert len(attempts) == 1
    assert "sandbox=dangerFullAccess" in attempts[0]


@pytest.mark.asyncio
async def test_turn_start_ladder_degrades_sandbox_policy(workdir: str, codex_shim: Path) -> None:
    """sandboxPolicy 被拒（旧版 codex）→ 梯子去掉后成功：降级原因记录。

    梯子顺序：原样 → 去 effort → 去 model → 去 sandboxPolicy——model 与
    effort 优先保住（成功的那次两者都还在）；沙箱回退线程建线程时的值
    （新线程同为全放开），sandbox_apply_error 上报可见，thought_level /
    model 不降级。
    """
    provider = make_provider("codex_reject_sandbox.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(
        workdir, Binding(None), thought_level="ultra", model="gpt-6.1-sol"
    )
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert session.sandbox_apply_error is not None
    assert "sandbox_apply_failed" in session.sandbox_apply_error
    assert session.thought_level_apply_error is None
    assert session.model_apply_error is None
    # 被拒的三次（原样 / 去 effort / 去 model 都还带 sandboxPolicy）不留
    # marker；成功的那次不带 sandboxPolicy 但带 model 与 effort
    attempts = [line for line in read_markers(workdir) if line.startswith("turn/start:")]
    assert len(attempts) == 1
    assert "sandbox=absent" in attempts[0]
    assert "model=gpt-6.1-sol" in attempts[0]
    assert "effort=ultra" in attempts[0]


@pytest.mark.asyncio
async def test_turn_start_all_rejected_errors_out(workdir: str, codex_shim: Path) -> None:
    """全部候选被拒 → error 收尾（合成 turn_finished），不悬挂。"""
    provider = make_provider("codex_reject_turn_start.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and "gpt-bad" in errors[0].data["message"]
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_process_crash_reports_connection_lost(workdir: str, codex_shim: Path) -> None:
    """进程崩溃 → agent_connection_lost error 事件 + error 终态。"""
    provider = make_provider("codex_crash.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and errors[0].data["code"] == "agent_connection_lost"
    assert events[-1].data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_agent_param_rejected(workdir: str, codex_shim: Path) -> None:
    """--agent 显式传值 → 启动自检失败（codex 无 agent 词表）。"""
    provider = make_provider("codex_basic_turn.jsonl", codex_shim)
    await provider.start()
    with pytest.raises(StartupCheckError):
        await provider.open_session(workdir, Binding(None), agent="yolo")
    await provider.stop()


@pytest.mark.asyncio
async def test_spawn_args_force_blocking_question(workdir: str, codex_shim: Path) -> None:
    """spawn 参数恒定注入 -c 强制阻塞式提问（Issue #193）：feature 覆盖
    必须传达到子进程，且排在场景参数（真机形态里的子命令）之前。"""
    provider = make_provider("codex_basic_turn.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    await session.close()
    argv_lines = [m for m in read_markers(workdir) if m.startswith("argv:")]
    assert argv_lines, "fake app 未记录启动参数"
    argv = json.loads(argv_lines[0][len("argv:") :])
    assert "-c" in argv
    flag_index = argv.index("features.default_mode_request_user_input=true")
    assert argv[flag_index - 1] == "-c"
    assert flag_index < argv.index("--script")


# ---- 异步提问接续（Issue #194，协议 §7.1.7 的 codex 版） ----


async def _drive_prompt_with_resolve(
    session: object,
    turn: TurnContext,
    action: str,
    choice: str = "",
    text: str = "",
    answers: list | None = None,
) -> list:
    """跑完整个 prompt，期间出现挂起中的提问即按给定参数下发决定。"""
    import asyncio

    async def decide_soon() -> None:
        for _ in range(200):
            await asyncio.sleep(0.05)
            pending = session._human_gate.pending_questions()  # noqa: SLF001 - 测试钩子
            if pending:
                resolved = session.resolve_human_request(
                    pending[0].request_id, action, choice, text, answers
                )
                assert resolved
                return
        pytest.fail("10 秒内没有出现挂起中的提问")

    task = asyncio.create_task(decide_soon())
    events = [event async for event in session.prompt(turn, PROMPT)]
    await task
    return events


def _chunk_texts(events: list, role: str) -> list[str]:
    return [
        e.data["content"]["text"]
        for e in events
        if e.event == EVENT_MESSAGE_CHUNK
        and e.data["role"] == role
        and isinstance(e.data.get("content"), dict)
    ]


@pytest.mark.asyncio
async def test_async_question_answer_roundtrip(workdir: str, codex_shim: Path) -> None:
    """主路径：检测 → 打断 → human_request → 应答接续（role=user + 同线程
    续发）→ 接续轮回复 → 单一合并 turn_finished（usage 两轮相加）。"""
    provider = make_provider("codex_async_question.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    events = await _drive_prompt_with_resolve(
        session, TurnContext(session_id="cs_1", provider="codex"), "answer", "A"
    )
    await session.close()

    requests = [e for e in events if e.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    payload = requests[0].data
    assert payload["kind"] == KIND_QUESTION
    assert payload["tool_call_id"] == "call_aq1"
    assert payload["questions"][0]["question"] == "选 A 还是 B？"
    assert payload["questions"][0]["options"] == ["A", "B"]
    # 问题不走普通消息（正文与提问卡片不重复呈现）
    assert not any("选 A 还是 B" in t for t in _chunk_texts(events, "assistant"))
    # 打断 + 两轮 + 应答作为第二轮输入
    markers = read_markers(workdir)
    assert "turn/interrupt" in markers
    assert len([m for m in markers if m.startswith("turn/start:")]) == 2
    assert any(m.startswith("turn_input:turn_fake_2:A") for m in markers)
    # 接续原文：恰好一条 role=user 的消息 chunk，内容为答案
    assert _chunk_texts(events, "user") == ["A"]
    finishes = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert len(finishes) == 1
    assert finishes[0].data["stop_reason"] == "end_turn"
    # 接续轮的回复照常流出
    assert "已按回答继续" in "".join(_chunk_texts(events, "assistant"))
    # Usage merge: each native round contributes only its cumulative snapshot delta.
    usage = finishes[0].data["usage"]
    assert usage["input_tokens"] == 150
    assert usage["output_tokens"] == 15
    assert usage["total_tokens"] == 165
    assert usage["usage_schema_version"] == 2
    assert usage["usage_status"] == "complete"


@pytest.mark.asyncio
async def test_async_question_decline_uses_fixed_text(workdir: str, codex_shim: Path) -> None:
    """decline 决定 → DECLINE_TEXT 文本应答走接续（Issue #102 语义）。"""
    provider = make_provider("codex_async_question.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    events = await _drive_prompt_with_resolve(
        session, TurnContext(session_id="cs_1", provider="codex"), "decline"
    )
    await session.close()

    assert _chunk_texts(events, "user") == [DECLINE_TEXT]
    assert any(
        m.startswith(f"turn_input:turn_fake_2:{DECLINE_TEXT}") for m in read_markers(workdir)
    )
    finishes = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert finishes[0].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_async_question_terminates_as_cancelled(workdir: str, codex_shim: Path) -> None:
    """terminate 决定：无反向请求可回 -32001，按取消语义收尾、不续发。"""
    provider = make_provider("codex_async_question.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    events = await _drive_prompt_with_resolve(
        session, TurnContext(session_id="cs_1", provider="codex"), "terminate"
    )
    await session.close()

    assert _chunk_texts(events, "user") == []
    markers = read_markers(workdir)
    assert len([m for m in markers if m.startswith("turn/start:")]) == 1
    assert not any(m.startswith("turn_input:turn_fake_2") for m in markers)
    finishes = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert len(finishes) == 1
    assert finishes[0].data["stop_reason"] == "cancelled"


@pytest.mark.asyncio
async def test_async_question_natural_completion_skips_interrupt(
    workdir: str, codex_shim: Path
) -> None:
    """竞态路径：提问 item 后轮自然收尾（模型没等回答就干完了）→ 检测后
    的 interrupt 可能已在途（对已收尾的轮无害），轮边界照常成立：挂起
    上报、等决定、同线程续发；旧轮的迟到终态帧不污染下一轮。"""
    provider = make_provider("codex_async_question_natural.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    events = await _drive_prompt_with_resolve(
        session, TurnContext(session_id="cs_1", provider="codex"), "answer", "继续"
    )
    await session.close()

    markers = read_markers(workdir)
    assert len([m for m in markers if m.startswith("turn/start:")]) == 2
    assert _chunk_texts(events, "user") == ["继续"]
    finishes = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert len(finishes) == 1
    assert finishes[0].data["stop_reason"] == "end_turn"
    assert "自然收尾后接续" in "".join(_chunk_texts(events, "assistant"))


@pytest.mark.asyncio
async def test_async_question_double_items_merge(workdir: str, codex_shim: Path) -> None:
    """双提问窗口：同一窗口内两个异步提问 item 合并成一次 human_request，
    逐问应答拼成一段接续文本。"""
    provider = make_provider("codex_async_question_double.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    events = await _drive_prompt_with_resolve(
        session,
        TurnContext(session_id="cs_1", provider="codex"),
        "answer",
        answers=[{"choice": "甲"}, {"choice": "不要"}],
    )
    await session.close()

    requests = [e for e in events if e.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    questions = requests[0].data["questions"]
    assert [q["question"] for q in questions] == ["第一问：先做哪个？", "第二问：要不要存档？"]
    assert _chunk_texts(events, "user") == ["第一问：先做哪个？: 甲\n第二问：要不要存档？: 不要"]
    finishes = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert finishes[0].data["stop_reason"] == "end_turn"
    assert "两个问题都收到答案" in "".join(_chunk_texts(events, "assistant"))


def test_normalize_async_questions_edges() -> None:
    """归一边界：空 title 条目跳过、选项过滤空串、无 questions 时兜住形态。"""
    request = normalize_codex_async_questions(
        [
            {
                "item_id": "call_x",
                "questions": [
                    {"title": "", "options": ["有标题才有效"]},
                    {"title": "有效问题", "options": ["甲", "", "乙"]},
                ],
            }
        ],
        "hr_1",
    )
    assert [q.question for q in request.questions] == ["有效问题"]
    assert request.questions[0].options == ("甲", "乙")
    assert request.title == "有效问题"
    assert request.tool_call_id == "call_x"
    empty = normalize_codex_async_questions([], "hr_2")
    assert empty.questions == ()
    assert empty.title == "codex question"


# ---- metadata 采集（CodexRpcCollector 解析纯函数 + fake 端到端） ----


def test_parse_model_entry_with_efforts() -> None:
    """model/list 条目 → ModelEntry（id 加 provider 前缀；efforts 进 variants）。"""
    from baton.metadata.codex_rpc import _parse_model

    entry = _parse_model(
        {
            "id": "gpt-6.1-sol",
            "displayName": "GPT-6.1-Sol",
            "isDefault": True,
            "supportedReasoningEfforts": [
                {"reasoningEffort": "low", "description": "快"},
                {"reasoningEffort": "high", "description": "深"},
            ],
        }
    )
    assert entry is not None
    assert entry.id == "openai/gpt-6.1-sol"
    assert entry.provider_id == "openai"
    assert entry.model_id == "gpt-6.1-sol"
    assert entry.name == "GPT-6.1-Sol"
    assert entry.default is True
    assert entry.variants == ["low", "high"]
    assert _parse_model({"id": ""}) is None
    assert _parse_model("not-a-dict") is None


def test_parse_efforts_only_for_default_model() -> None:
    """thought_levels 只取 isDefault 条目；defaultReasoningEffort 标默认档。"""
    from baton.metadata.codex_rpc import _parse_efforts

    levels = _parse_efforts(
        {
            "isDefault": True,
            "supportedReasoningEfforts": [
                {"reasoningEffort": "low", "description": "快"},
                {"reasoningEffort": "max"},
            ],
            "defaultReasoningEffort": "max",
        }
    )
    assert levels is not None
    assert [(level.value, level.name) for level in levels] == [("low", "快"), ("max", "max")]
    assert [level.default for level in levels] == [False, True]
    assert _parse_efforts({"isDefault": False, "supportedReasoningEfforts": []}) is None


@pytest.mark.asyncio
async def test_collector_end_to_end_with_fake_app(tmp_path: Path) -> None:
    """采集端到端：initialize → model/list（分页两页）→ skills/list。"""
    models_page1 = [
        {
            "id": "gpt-a",
            "displayName": "GPT A",
            "isDefault": True,
            "defaultReasoningEffort": "medium",
            "supportedReasoningEfforts": [
                {"reasoningEffort": "low", "description": ""},
                {"reasoningEffort": "medium", "description": ""},
            ],
        },
    ]
    models_page2 = [{"id": "gpt-b", "displayName": "GPT B", "isDefault": False}]
    script_file = tmp_path / "fake_collect_app.py"
    script_file.write_text(
        _FAKE_COLLECT_SOURCE.format(page1=json.dumps(models_page1), page2=json.dumps(models_page2)),
        encoding="utf-8",
    )
    entry = ProviderEntry(
        name="codex",
        mode="codex",
        command=sys.executable,
        args=[str(script_file)],
        compat_patch="none",
        metadata_collectors=("codex-rpc",),
    )
    collector = CodexRpcCollector(entry, timeout_seconds=15.0)
    result = await collector.collect(str(tmp_path))

    assert result.channel == "codex-rpc"
    assert result.agent_name == "codex"
    assert result.agent_version == "9.9.9-collect"
    assert [model.id for model in result.models] == ["openai/gpt-a", "openai/gpt-b"]
    assert result.models[0].default is True
    assert result.models[0].variants == ["low", "medium"]
    assert [level.value for level in result.thought_levels] == ["low", "medium"]
    assert result.thought_levels[1].default is True
    assert [skill.name for skill in result.skills] == ["demo-skill"]
    assert result.warnings == []


_FAKE_COLLECT_SOURCE = '''#!/usr/bin/env python3
"""最小假采集后端：initialize / model/list 两页 / skills/list。"""
import json, sys

PAGE1 = json.loads({page1!r})
PAGE2 = json.loads({page2!r})

for raw_line in sys.stdin:
    line = raw_line.strip()
    if not line:
        continue
    try:
        message = json.loads(line)
    except json.JSONDecodeError:
        continue
    method = message.get("method")
    request_id = message.get("id")
    if method == "initialize":
        print(json.dumps({{"id": request_id, "result": {{"userAgent": "fake/9.9.9-collect (Fake OS)"}}}}), flush=True)
    elif method == "model/list":
        params = message.get("params") or {{}}
        if params.get("cursor") == "next":
            print(json.dumps({{"id": request_id, "result": {{"data": PAGE2, "nextCursor": None}}}}), flush=True)
        else:
            print(json.dumps({{"id": request_id, "result": {{"data": PAGE1, "nextCursor": "next"}}}}), flush=True)
    elif method == "skills/list":
        result = {{"data": [{{"cwd": ".", "skills": [{{"name": "demo-skill", "description": "演示技能"}}]}}]}}
        print(json.dumps({{"id": request_id, "result": result}}), flush=True)
        break
'''

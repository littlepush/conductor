"""无响应双计时测试（Issue #278）：watch 单元 + CLI 解析 + 四个流式适配器的挂起路径。

适配器集成用例都走真实子进程 + 各自的假 agent：脚本让 agent 在 prompt 后保持
静默，小超时值（0.5 秒）让计时很快到点，断言 error 事件带独立错误码
agent_no_response、message 写明是首 token 还是事件间隔超时、turn 以 error 收尾
（podium 侧按既有 error 判定切换下一个 provider 候选）。
"""

import asyncio
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import ProviderEntry
from baton.cli import build_parser
from baton.events import EVENT_ERROR, EVENT_TURN_FINISHED
from baton.providers.base import Binding, TurnContext
from baton.providers.no_response import (
    NoResponsePolicy,
    NoResponseTimeout,
    NoResponseWatch,
)

TESTS_DIR = Path(__file__).parent
PROMPT = [{"type": "text", "text": "测试 prompt"}]


# ---- watch 单元 ----


def test_disabled_policy_never_expires() -> None:
    """两个值都未配置（None policy）时计时关闭：静默再久也不触发。"""
    watch = NoResponseWatch(None)
    time.sleep(0.05)
    assert watch.expired() is None


def test_first_token_timeout_fires_without_activity() -> None:
    """下发后一直没有任何活动 → 首 token 超时触发。"""
    watch = NoResponseWatch(NoResponsePolicy(first_token_seconds=0.05))
    time.sleep(0.1)
    reason = watch.expired()
    assert reason is not None
    assert "first token timeout" in reason


def test_first_token_window_closes_after_activity() -> None:
    """首事件到达后首 token 窗口关闭：事件间隔未配置时不再触发。"""
    watch = NoResponseWatch(NoResponsePolicy(first_token_seconds=0.05))
    watch.note_activity()
    time.sleep(0.1)
    assert watch.expired() is None


def test_event_gap_timeout_fires_after_silence() -> None:
    """首事件之后进入静默 → 事件间隔超时触发。"""
    watch = NoResponseWatch(NoResponsePolicy(first_token_seconds=60, event_gap_seconds=0.05))
    watch.note_activity()
    time.sleep(0.1)
    reason = watch.expired()
    assert reason is not None
    assert "event gap timeout" in reason


def test_activity_resets_event_gap() -> None:
    """间隔窗口内的连续活动不断续表：不触发。"""
    watch = NoResponseWatch(NoResponsePolicy(event_gap_seconds=0.3))
    for _ in range(3):
        watch.note_activity()
        time.sleep(0.05)
    assert watch.expired() is None


def test_suspend_blocks_expiry_until_decision_arrives() -> None:
    """人工请求挂起期间暂停计时；决定送达（note_activity）恢复并重新计时。"""
    watch = NoResponseWatch(NoResponsePolicy(first_token_seconds=0.05, event_gap_seconds=0.05))
    watch.note_activity()
    watch.suspend()
    time.sleep(0.15)
    # 挂起中不触发（那段时间属于人工，不属于 provider）
    assert watch.expired() is None
    # 决定送达：恢复 + 续表，从现在重新计时
    watch.note_activity()
    assert watch.expired() is None
    time.sleep(0.1)
    assert watch.expired() is not None


def test_policy_enabled_flag() -> None:
    """enabled 只看是否有任一计时值。"""
    assert not NoResponsePolicy().enabled
    assert NoResponsePolicy(first_token_seconds=1).enabled
    assert NoResponsePolicy(event_gap_seconds=1).enabled


def test_seconds_until_expiry_follows_armed_deadline() -> None:
    """下一个到点时刻：首 token 窗口内按启动时间算，首事件后按最近活动算，
    未武装（关闭 / 挂起）时为 None。"""
    watch = NoResponseWatch(NoResponsePolicy(first_token_seconds=10, event_gap_seconds=2))
    remaining = watch.seconds_until_expiry()
    assert remaining is not None and 9 <= remaining <= 10
    watch.note_activity()
    remaining = watch.seconds_until_expiry()
    assert remaining is not None and 1 <= remaining <= 2
    watch.suspend()
    assert watch.seconds_until_expiry() is None
    assert NoResponseWatch(None).seconds_until_expiry() is None
    # 只武装了首 token 时，首事件之后没有任何计时在跑
    only_first = NoResponseWatch(NoResponsePolicy(first_token_seconds=1))
    only_first.note_activity()
    assert only_first.seconds_until_expiry() is None


# ---- CLI 解析 ----


def test_run_args_parse_timeouts() -> None:
    """--first-token-timeout / --event-gap-timeout 解析为正的秒数（等号写法）。"""
    args = build_parser().parse_args(
        [
            "run",
            "--provider",
            "opencode",
            "--session",
            "cs_1",
            "--workdir",
            ".",
            "--first-token-timeout=180",
            "--event-gap-timeout=600",
        ]
    )
    assert args.first_token_timeout == 180.0
    assert args.event_gap_timeout == 600.0


def test_run_args_default_none() -> None:
    """缺省不传 = 两个计时都关闭。"""
    args = build_parser().parse_args(
        ["run", "--provider", "opencode", "--session", "cs_1", "--workdir", "."]
    )
    assert args.first_token_timeout is None
    assert args.event_gap_timeout is None


def test_run_args_reject_non_positive() -> None:
    """零 / 负数 / 非数字都是用法错误。"""
    for bad in ("0", "-5", "abc"):
        with pytest.raises(SystemExit):
            build_parser().parse_args(
                [
                    "run",
                    "--provider",
                    "opencode",
                    "--session",
                    "cs_1",
                    "--workdir",
                    ".",
                    f"--first-token-timeout={bad}",
                ]
            )


# ---- 事件收集辅助 ----


def error_events(events: list[Any]) -> list[Any]:
    return [e for e in events if e.event == EVENT_ERROR]


def finished(events: list[Any]) -> Any:
    assert events[-1].event == EVENT_TURN_FINISHED
    return events[-1]


# ---- ACP（opencode / kimi 走同一适配器）----


@pytest.mark.asyncio
async def test_acp_first_token_timeout() -> None:
    """agent 建立 fine、prompt 后完全静默 → 首 token 超时收尾。"""
    from baton.providers.acp.session import AcpProvider

    agent = TESTS_DIR / "fake_agent" / "agent.py"
    scenarios = TESTS_DIR / "fixtures" / "scenarios"
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(agent), "--script", str(scenarios / "acp_silent_prompt.jsonl")],
    )
    provider = AcpProvider(entry, no_response=NoResponsePolicy(first_token_seconds=0.5))
    await provider.start()
    session = await provider.open_session(str(TESTS_DIR), Binding(None))
    events: list[Any] = []
    async for event in session.prompt(TurnContext(session_id="cs_1", provider="fake"), PROMPT):
        events.append(event)
    await session.close()

    errors = error_events(events)
    assert len(errors) == 1
    assert errors[0].data["code"] == "agent_no_response"
    assert "first token timeout" in errors[0].data["message"]
    assert finished(events).data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_acp_event_gap_timeout() -> None:
    """agent 发了一条 chunk 后挂起 → 事件间隔超时收尾。"""
    from baton.providers.acp.session import AcpProvider

    agent = TESTS_DIR / "fake_agent" / "agent.py"
    scenarios = TESTS_DIR / "fixtures" / "scenarios"
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(agent), "--script", str(scenarios / "hang_until_cancel.jsonl")],
    )
    provider = AcpProvider(
        entry, no_response=NoResponsePolicy(first_token_seconds=30, event_gap_seconds=0.5)
    )
    await provider.start()
    session = await provider.open_session(str(TESTS_DIR), Binding(None))
    events: list[Any] = []
    async for event in session.prompt(TurnContext(session_id="cs_1", provider="fake"), PROMPT):
        events.append(event)
    await session.close()

    errors = error_events(events)
    assert len(errors) == 1
    assert errors[0].data["code"] == "agent_no_response"
    assert "event gap timeout" in errors[0].data["message"]
    assert finished(events).data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_acp_no_policy_keeps_waiting_for_cancel() -> None:
    """未传计时（旧行为）：挂起的 agent 不被计时打断，由 cancel 正常收尾。"""
    from baton.providers.acp.session import AcpProvider

    agent = TESTS_DIR / "fake_agent" / "agent.py"
    scenarios = TESTS_DIR / "fixtures" / "scenarios"
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(agent), "--script", str(scenarios / "hang_until_cancel.jsonl")],
    )
    provider = AcpProvider(entry)
    await provider.start()
    session = await provider.open_session(str(TESTS_DIR), Binding(None))
    events: list[Any] = []

    async def collect() -> None:
        async for event in session.prompt(TurnContext(session_id="cs_1", provider="fake"), PROMPT):
            events.append(event)

    task = asyncio.create_task(collect())
    await asyncio.sleep(0.3)
    assert not task.done()
    await session.cancel()
    await asyncio.wait_for(task, timeout=5)
    await session.close()
    assert finished(events).data["stop_reason"] == "cancelled"


# ---- zcode ----


@pytest.mark.asyncio
async def test_zcode_first_token_timeout(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """session/send 被接受后事件流静默 → 首 token 超时收尾。"""
    from baton.providers.zcode import account as zcode_account
    from baton.providers.zcode.resolve import ZcodeLaunch
    from baton.providers.zcode.session import ZcodeProvider

    monkeypatch.setattr(zcode_account, "read_builtin_table", lambda injected: None)
    fake_app = TESTS_DIR / "fake_agent" / "zcode_app.py"
    scenarios = TESTS_DIR / "fixtures" / "scenarios"
    entry = ProviderEntry(
        name="zcode", mode="zcode", command="zcode", args=["app-server", "--stdio"]
    )
    provider = ZcodeProvider(entry, no_response=NoResponsePolicy(first_token_seconds=0.5))
    provider._resolve = lambda: ZcodeLaunch(  # type: ignore[method-assign]
        argv=[
            sys.executable,
            str(fake_app),
            "--script",
            str(scenarios / "zcode_silent_send.jsonl"),
        ],
        env={},
        entry="fake-zcode",
        node=None,
        cli_version=None,
    )
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    events: list[Any] = []
    async for event in session.prompt(TurnContext(session_id="cs_1", provider="zcode"), PROMPT):
        events.append(event)
    await session.close()

    errors = error_events(events)
    codes = [e.data["code"] for e in errors]
    assert "agent_no_response" in codes
    no_response = errors[codes.index("agent_no_response")]
    assert "first token timeout" in no_response.data["message"]
    assert finished(events).data["stop_reason"] == "error"


# ---- codex ----


@pytest.mark.asyncio
async def test_codex_event_gap_timeout(tmp_path: Any) -> None:
    """turn/start 应答与 turn/started 通知之后通知流静默 → 事件间隔超时收尾。"""
    from baton.providers.codex.session import CodexProvider

    fake_app = TESTS_DIR / "fake_agent" / "codex_app.py"
    scenarios = TESTS_DIR / "fixtures" / "codex_scenarios"
    shim = tmp_path / "codex"
    shim.write_text(
        "#!/usr/bin/env python3\n"
        "import runpy\n"
        f"runpy.run_path({str(fake_app)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    entry = ProviderEntry(
        name="codex",
        mode="codex",
        command=str(shim),
        args=["app-server", "--script", str(scenarios / "codex_silent_turn.jsonl")],
    )
    provider = CodexProvider(
        entry, no_response=NoResponsePolicy(first_token_seconds=30, event_gap_seconds=0.5)
    )
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    events: list[Any] = []
    async for event in session.prompt(TurnContext(session_id="cs_1", provider="codex"), PROMPT):
        events.append(event)
    await session.close()

    errors = error_events(events)
    assert len(errors) == 1
    assert errors[0].data["code"] == "agent_no_response"
    assert "event gap timeout" in errors[0].data["message"]
    assert finished(events).data["stop_reason"] == "error"


# ---- cursor ----


@pytest.mark.asyncio
async def test_cursor_first_token_timeout() -> None:
    """print 进程读入 prompt 后一个事件不发 → 首 token 超时杀进程收尾。"""
    from baton.providers.cursor.session import CursorProvider

    fake_cli = TESTS_DIR / "fixtures" / "cursor" / "fake_cursor_agent.py"
    entry = ProviderEntry(
        name="cursor-test",
        mode="cursor",
        command=sys.executable,
        args=[str(fake_cli), "--scenario", "silent"],
    )
    provider = CursorProvider(entry, no_response=NoResponsePolicy(first_token_seconds=0.5))
    await provider.start()
    session = await provider.open_session(str(TESTS_DIR), Binding(None))
    events: list[Any] = []
    async for event in session.prompt(
        TurnContext(session_id="cs_cursor", provider="cursor-test"), PROMPT
    ):
        events.append(event)
    await session.close()

    errors = error_events(events)
    assert any(e.data["code"] == "agent_no_response" for e in errors)
    assert finished(events).data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_cursor_event_gap_timeout() -> None:
    """print 进程发完中间事件后挂死（hang 场景）→ 事件间隔超时杀进程收尾。"""
    from baton.providers.cursor.session import CursorProvider

    fake_cli = TESTS_DIR / "fixtures" / "cursor" / "fake_cursor_agent.py"
    entry = ProviderEntry(
        name="cursor-test",
        mode="cursor",
        command=sys.executable,
        args=[str(fake_cli), "--scenario", "hang"],
    )
    provider = CursorProvider(
        entry, no_response=NoResponsePolicy(first_token_seconds=30, event_gap_seconds=0.5)
    )
    await provider.start()
    session = await provider.open_session(str(TESTS_DIR), Binding(None))
    events: list[Any] = []
    async for event in session.prompt(
        TurnContext(session_id="cs_cursor", provider="cursor-test"), PROMPT
    ):
        events.append(event)
    await session.close()

    errors = error_events(events)
    matching = [e for e in errors if e.data["code"] == "agent_no_response"]
    assert matching and "event gap timeout" in matching[0].data["message"]
    assert finished(events).data["stop_reason"] == "error"


def test_no_response_timeout_exception_is_not_connection_error() -> None:
    """超时异常不是 ConnectionError：错误码走 agent_no_response 而非 agent_connection_lost。"""
    assert not isinstance(NoResponseTimeout("x"), ConnectionError)

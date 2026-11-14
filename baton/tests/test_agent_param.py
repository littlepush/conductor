"""--agent 参数（评审决策 11）测试：mode 切换能力择优 + 未知 agent 拒绝。

覆盖（设计文档 §10 S1 / §11.2 acp-session 行）：
- modes.availableModes 声明 → session/set_mode 切换（fake_agent 标记文件断言）；
- configOptions category=mode → session/set_config_option 切换；
- 组带 id 时按 configId 下发（opencode v2.1.2 新协议）；
- 老 agent 拒绝 configId（-32602）→ 退回旧参数 {sessionId, category, value}；
- agent 以「已在目标 mode」拒绝重复切换（Issue #211 kimi 实测 -32603
  "Already in plan mode"）→ 两种通道都视为切换成功，turn 正常继续；
- 其它内容的拒绝 → 仍然失败（不容错扩大化）；
- 未知 agent（两种通道各一）→ StartupCheckError（run_main 退出码 2）；
- provider 无 mode 能力 + 带 --agent → StartupCheckError；
- 不传 --agent → 不发任何 mode 切换请求；
- exec 模式带 --agent → 配置非法（退出码 2）；
- run_main 全链路：带 agent 完整 turn 跑通，且切换发生在 session_started 之前
  （标记文件在 open_session 内落笔，session_started 由 establish 之后的流程上报）。
"""

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry, StartupCheckError
from baton.providers.acp.rpc import RpcError
from baton.providers.acp.session import AcpProvider
from baton.providers.base import Binding
from baton.providers.exec_mode.runner import ExecProvider
from mock_server import MockServer

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)
PROMPT = [{"type": "text", "text": "测试 prompt"}]
RUN_TIMEOUT = 60


def make_provider(scenario: str) -> AcpProvider:
    """以 fake_agent 构建 AcpProvider（走完整传输栈）。"""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
    )
    return AcpProvider(entry)


def make_exec_entry() -> ProviderEntry:
    """构建 exec 条目（样例 CLI）。"""
    return ProviderEntry(
        name="exec-sample",
        mode="exec",
        command=sys.executable,
        args=[str(TESTS_DIR / "fixtures" / "exec" / "sample_cli.py")],
        timeout_seconds=10.0,
    )


def marker_text(workdir: Path) -> str:
    """读取 fake_agent 的 mode 切换标记文件（无则空串）。"""
    path = workdir / "mode_marker.txt"
    return path.read_text(encoding="utf-8") if path.exists() else ""


async def run_prompt(
    provider: AcpProvider, workdir: Path, agent: str | None, binding: Binding | None = None
) -> list[Any]:
    """open_session + 一个完整 turn，返回事件列表（open_session 失败原样抛出）。"""
    session = await provider.open_session(workdir.as_posix(), binding or Binding(None), agent=agent)
    from baton.providers.base import TurnContext

    events: list[Any] = []
    turn = TurnContext(session_id="cs_1", provider="fake")
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()
    return events


# ---- open_session 层：能力择优切换 ----


@pytest.mark.asyncio
async def test_set_mode_via_available_modes(tmp_path) -> None:
    """modes.availableModes 命中 → session/set_mode（标记文件留痕）。"""
    provider = make_provider("modes_set_mode.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "plan")
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == "set_mode:plan\n"


@pytest.mark.asyncio
async def test_set_config_option_via_config_options(tmp_path) -> None:
    """无 modes、configOptions 含 category=mode → session/set_config_option。"""
    provider = make_provider("config_options_mode.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "build")
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == "set_config_option:mode:build\n"


@pytest.mark.asyncio
async def test_set_config_option_uses_config_id(tmp_path) -> None:
    """组声明 id 时按 configId 下发（opencode v2.1.2 新协议；缺 configId 的
    旧参数被 fake agent 以 -32602 拒绝，切换仍成功即为用到了 configId）。"""
    provider = make_provider("config_options_mode_configid.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "build")
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == "set_config_option:mode:build\n"


@pytest.mark.asyncio
async def test_set_config_option_falls_back_to_legacy_params(tmp_path) -> None:
    """老 agent 拒绝 configId（-32602）→ 退回旧参数 {sessionId, category, value} 再试。"""
    provider = make_provider("config_options_mode_legacy_reject.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "build")
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == "set_config_option:mode:build\n"


@pytest.mark.asyncio
async def test_set_mode_already_in_rejection_accepted(tmp_path) -> None:
    """Issue #211: a resumed session already in plan mode rejects the re-sent
    session/set_mode with -32603 "Already in plan mode" — that counts as
    success and the turn still runs. The fake agent answers rejects before
    writing the mode marker, so an empty marker proves the request was really
    sent and rejected (not silently skipped)."""
    provider = make_provider("modes_set_mode_already_in.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "plan", binding=Binding("sess_fake_1"))
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == ""


@pytest.mark.asyncio
async def test_set_config_option_already_in_rejection_accepted(tmp_path) -> None:
    """Issue #211 on the configOptions channel: the same "already in that mode"
    rejection against session/set_config_option also counts as success."""
    provider = make_provider("config_options_mode_already_in.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "build")
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == ""


@pytest.mark.asyncio
async def test_set_mode_other_rejection_still_fails(tmp_path) -> None:
    """A rejection that does not say "already in <mode>" keeps failing session
    establishment — the tolerance must not swallow unrelated errors."""
    provider = make_provider("modes_set_mode_reject_other.jsonl")
    await provider.start()
    with pytest.raises(RpcError, match="switch failed"):
        await provider.open_session(tmp_path.as_posix(), Binding(None), agent="plan")


@pytest.mark.asyncio
async def test_unknown_agent_in_modes_rejected(tmp_path) -> None:
    """modes 存在但 id 未命中 → StartupCheckError（exit 2 语义）。"""
    provider = make_provider("modes_set_mode.jsonl")
    await provider.start()
    with pytest.raises(StartupCheckError, match="not in the list of available modes"):
        await provider.open_session(tmp_path.as_posix(), Binding(None), agent="nope")


@pytest.mark.asyncio
async def test_unknown_agent_in_config_options_rejected(tmp_path) -> None:
    """configOptions mode 选项存在但 id 未命中 → StartupCheckError。"""
    provider = make_provider("config_options_mode.jsonl")
    await provider.start()
    with pytest.raises(StartupCheckError, match="not in the list of available modes"):
        await provider.open_session(tmp_path.as_posix(), Binding(None), agent="nope")


@pytest.mark.asyncio
async def test_no_mode_capability_rejected(tmp_path) -> None:
    """provider 既无 modes 也无 configOptions mode + 带 --agent → StartupCheckError。"""
    provider = make_provider("no_mode_capability.jsonl")
    await provider.start()
    with pytest.raises(StartupCheckError, match="declares no mode capability"):
        await provider.open_session(tmp_path.as_posix(), Binding(None), agent="plan")


@pytest.mark.asyncio
async def test_without_agent_no_mode_requests(tmp_path) -> None:
    """不传 --agent → 不做任何 mode 操作（标记文件不存在）。"""
    provider = make_provider("modes_set_mode.jsonl")
    await provider.start()
    await run_prompt(provider, tmp_path, None)
    assert marker_text(tmp_path) == ""


@pytest.mark.asyncio
async def test_exec_mode_with_agent_rejected(tmp_path) -> None:
    """exec 模式带 --agent → 配置非法（StartupCheckError）。"""
    provider = ExecProvider(make_exec_entry())
    await provider.start()
    with pytest.raises(StartupCheckError, match="exec mode"):
        await provider.open_session(tmp_path.as_posix(), None, agent="plan")


# ---- run_main 层：全链路退出码 ----


@pytest.mark.asyncio
async def test_run_main_with_agent_full_turn(tmp_path, monkeypatch) -> None:
    """带 agent 的 run_main：完整 turn exit 0，切换发生在 session_started 之前。"""
    server = MockServer()
    await server.start()
    try:
        entry = ProviderEntry(
            name="fake_agent_param",
            mode="acp",
            command=sys.executable,
            args=[str(AGENT), "--script", str(SCENARIOS / "modes_set_mode.jsonl")],
        )
        monkeypatch.setitem(CATALOG, entry.name, entry)
        marker = tmp_path / "mode_marker.txt"
        code = await asyncio.wait_for(
            app_module.run_main(
                entry.name, "cs_1", str(tmp_path), server.http_url, agent_cli="plan"
            ),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        # 标记在 open_session 内落笔（早于 establish 上报 session_started）
        assert marker.read_text(encoding="utf-8") == "set_mode:plan\n"
        assert server.event_types()[0] == "session_started"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_run_main_unknown_agent_exit2(tmp_path, monkeypatch) -> None:
    """未知 agent → 启动自检失败退出码 2，不上报任何事件。"""
    server = MockServer()
    await server.start()
    try:
        entry = ProviderEntry(
            name="fake_agent_param2",
            mode="acp",
            command=sys.executable,
            args=[str(AGENT), "--script", str(SCENARIOS / "modes_set_mode.jsonl")],
        )
        monkeypatch.setitem(CATALOG, entry.name, entry)
        code = await asyncio.wait_for(
            app_module.run_main(
                entry.name, "cs_1", str(tmp_path), server.http_url, agent_cli="nope"
            ),
            timeout=RUN_TIMEOUT,
        )
        assert code == 2
        assert not server.events
    finally:
        await server.stop()

"""thought_level（推理力度档位）应用测试（设计文档 W1 / §8 用例 ①–⑤、⑦）。

覆盖：
- effort 场景（configId=effort）+ thought_level="low" → set_config_option:effort:low；
- 值不在可用值域 → thought_level_apply_error 记录（message 含可用值域），turn 正常完成；
- 无 thought_level 选项 → 同上降级；
- exec 模式带 thought_level → 降级不抛异常；
- 省略参数 → 无 set_config_option 调用、无降级记录；
- agent 应答 RpcError → 降级记录，turn 正常完成；
- configId 动态检索：configId 用非 effort 值（thinking）时仍按检索结果下发（防硬编码）。
"""

import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import ProviderEntry
from baton.providers.acp.session import AcpProvider
from baton.providers.base import Binding, TurnContext
from baton.providers.exec_mode.runner import ExecProvider

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
PROMPT = [{"type": "text", "text": "测试 prompt"}]


def make_provider(scenario: str) -> AcpProvider:
    """以 fake_agent 构建 AcpProvider（走完整传输栈）。"""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
    )
    return AcpProvider(entry)


def make_exec_provider() -> ExecProvider:
    """构建 exec 条目（样例 CLI）。"""
    return ExecProvider(
        ProviderEntry(
            name="exec-sample",
            mode="exec",
            command=sys.executable,
            args=[str(TESTS_DIR / "fixtures" / "exec" / "sample_cli.py")],
            timeout_seconds=10.0,
        )
    )


def marker_text(workdir: Path) -> str:
    """读取 fake_agent 的 mode 切换标记文件（无则空串）。"""
    path = workdir / "mode_marker.txt"
    return path.read_text(encoding="utf-8") if path.exists() else ""


async def run_turn(
    provider: AcpProvider, workdir: Path, thought_level: str | None
) -> tuple[Any, list[Any]]:
    """open_session（可选档位）+ 一个完整 turn，返回 (session, 事件列表)。"""
    session = await provider.open_session(
        workdir.as_posix(), Binding(None), thought_level=thought_level
    )
    events: list[Any] = []
    turn = TurnContext(session_id="cs_1", provider="fake")
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()
    return session, events


# ---- 用例①：命中选项，set_config_option 按 configId 下发 ----


@pytest.mark.asyncio
async def test_apply_effort_low(tmp_path) -> None:
    """effort 选项存在 + low 在值域 → set_config_option:effort:low，无降级。"""
    provider = make_provider("thought_level_effort.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "low")
    assert marker_text(tmp_path) == "set_config_option:effort:low\n"
    assert session.thought_level_apply_error is None
    assert events[-1].data["stop_reason"] == "end_turn"


# ---- 用例②：值不在 options 列表 → 降级记录（含可用值域） ----


@pytest.mark.asyncio
async def test_value_not_in_options_degrades(tmp_path) -> None:
    """非法档位 → 记录降级原因（message 含可用值域），不抛异常，turn 正常完成。"""
    provider = make_provider("thought_level_effort.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "ultra-turbo")
    assert session.thought_level_apply_error is not None
    assert "thought_level_apply_failed" in session.thought_level_apply_error
    for available in ("low", "high", "default"):
        assert available in session.thought_level_apply_error
    assert marker_text(tmp_path) == ""
    assert events[-1].data["stop_reason"] == "end_turn"


# ---- 用例③：无 thought_level 选项 → 降级记录 ----


@pytest.mark.asyncio
async def test_no_thought_level_option_degrades(tmp_path) -> None:
    """configOptions 无 thought_level 类别 → 记录降级原因，不抛异常。"""
    provider = make_provider("thought_level_none.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "low")
    assert session.thought_level_apply_error is not None
    assert "未声明 thought_level 选项" in session.thought_level_apply_error
    assert marker_text(tmp_path) == ""
    assert events[-1].data["stop_reason"] == "end_turn"


# ---- 用例③补充：agent 应答 RpcError → 降级记录 ----


@pytest.mark.asyncio
async def test_rpc_error_degrades(tmp_path) -> None:
    """agent 拒绝 set_config_option（RpcError）→ 记录降级原因，turn 正常完成。"""
    provider = make_provider("thought_level_reject.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "low")
    assert session.thought_level_apply_error is not None
    assert "thought_level_apply_failed" in session.thought_level_apply_error
    assert "-32602" in session.thought_level_apply_error
    assert events[-1].data["stop_reason"] == "end_turn"


# ---- 用例④：exec 模式带参 → 降级不抛异常 ----


@pytest.mark.asyncio
async def test_exec_mode_degrades(tmp_path) -> None:
    """exec 模式（无 ACP 会话）带 thought_level → 降级记录，不抛异常。"""
    provider = make_exec_provider()
    await provider.start()
    session = await provider.open_session(tmp_path.as_posix(), None, thought_level="low")
    assert session.thought_level_apply_error is not None
    assert "exec 模式" in session.thought_level_apply_error


# ---- 用例⑤：省略参数 → 无调用、无降级记录 ----


@pytest.mark.asyncio
async def test_omitted_no_calls(tmp_path) -> None:
    """省略 thought_level → 不发任何 set_config_option、无降级记录。"""
    provider = make_provider("thought_level_effort.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, tmp_path, None)
    assert marker_text(tmp_path) == ""
    assert session.thought_level_apply_error is None


# ---- 用例⑦：configId 动态检索（防硬编码 effort） ----


@pytest.mark.asyncio
async def test_config_id_retrieved_dynamically(tmp_path) -> None:
    """configId 为非 effort 值（thinking）→ 仍按检索到的 configId 下发。"""
    provider = make_provider("thought_level_thinking.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, tmp_path, "balanced")
    assert marker_text(tmp_path) == "set_config_option:thinking:balanced\n"
    assert session.thought_level_apply_error is None

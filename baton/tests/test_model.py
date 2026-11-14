"""model（模型指定）注入测试（Issue #21；降级口径与 thought_level 完全同构）。

覆盖：
- ACP 通道：命中 model 选项 → set_config_option 按 configId 下发；值不在可用
  清单 / 无 model 选项 / agent 应答 RpcError → model_apply_error 记录，turn 正常完成；
- exec 通道：带 model → 降级记录，不抛异常；
- 省略参数 → 无 set_config_option 调用、无降级记录；
- run 链路：降级 error 事件先于 session_started 上行；
- probe 链路：降级打 [error] 行（binding 行后、[turn] 开始前），成功时 marker 记录；
- zcode 通道（test_zcode_session.py）：显式 --model 走 setModel 降级梯子、
  形态非法 / 全部候选被拒 → model_apply_error 记录。
"""

import asyncio
import io
import sys
from pathlib import Path
from typing import Any

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry
from baton.providers.acp.session import AcpProvider
from baton.providers.base import Binding, TurnContext
from baton.providers.exec_mode.runner import ExecProvider
from mock_server import MockServer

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
    provider: AcpProvider, workdir: Path, model: str | None
) -> tuple[Any, list[Any]]:
    """open_session（可选模型）+ 一个完整 turn，返回 (session, 事件列表)。"""
    session = await provider.open_session(workdir.as_posix(), Binding(None), model=model)
    events: list[Any] = []
    turn = TurnContext(session_id="cs_1", provider="fake")
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()
    return session, events


# ---- ACP 通道：命中选项，set_config_option 按 configId 下发 ----


@pytest.mark.asyncio
async def test_apply_model_hit(tmp_path) -> None:
    """model 选项存在 + 值在清单内 → set_config_option:model:<id>，无降级。"""
    provider = make_provider("model_select.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "acme/big-one")
    assert marker_text(tmp_path) == "set_config_option:model:acme/big-one\n"
    assert session.model_apply_error is None
    assert events[-1].data["stop_reason"] == "end_turn"


# ---- ACP 通道：值不在 options 列表 → 降级记录（含可用清单） ----


@pytest.mark.asyncio
async def test_value_not_in_options_degrades(tmp_path) -> None:
    """非法模型 id → 记录降级原因（message 含可用清单），不抛异常，turn 正常完成。"""
    provider = make_provider("model_select.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "acme/nope")
    assert session.model_apply_error is not None
    assert "model_apply_failed" in session.model_apply_error
    for available in ("acme/small", "acme/big-one"):
        assert available in session.model_apply_error
    assert marker_text(tmp_path) == ""
    assert events[-1].data["stop_reason"] == "end_turn"


# ---- ACP 通道：无 model 选项 → 降级记录 ----


@pytest.mark.asyncio
async def test_no_model_option_degrades(tmp_path) -> None:
    """configOptions 无 model 类别 → 记录降级原因，不抛异常。"""
    provider = make_provider("thought_level_effort.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "acme/big-one")
    assert session.model_apply_error is not None
    assert "declares no model option" in session.model_apply_error
    assert marker_text(tmp_path) == ""
    assert events[-1].data["stop_reason"] == "end_turn"


# ---- ACP 通道：agent 应答 RpcError → 降级记录 ----


@pytest.mark.asyncio
async def test_rpc_error_degrades(tmp_path) -> None:
    """agent 拒绝 set_config_option（RpcError）→ 记录降级原因，turn 正常完成。"""
    provider = make_provider("model_reject.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "acme/big-one")
    assert session.model_apply_error is not None
    assert "model_apply_failed" in session.model_apply_error
    assert "-32602" in session.model_apply_error
    assert events[-1].data["stop_reason"] == "end_turn"


# ---- exec 通道：带参 → 降级不抛异常 ----


@pytest.mark.asyncio
async def test_exec_mode_degrades(tmp_path) -> None:
    """exec 模式（无 ACP 会话）带 model → 降级记录，不抛异常。"""
    provider = make_exec_provider()
    await provider.start()
    session = await provider.open_session(tmp_path.as_posix(), None, model="acme/big-one")
    assert session.model_apply_error is not None
    assert "exec mode has no ACP session" in session.model_apply_error


# ---- 省略参数 → 无调用、无降级记录 ----


@pytest.mark.asyncio
async def test_omitted_no_calls(tmp_path) -> None:
    """省略 model → 不发任何 set_config_option、无降级记录。"""
    provider = make_provider("model_select.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, tmp_path, None)
    assert marker_text(tmp_path) == ""
    assert session.model_apply_error is None


# ---- run / probe 接线 ----


def install_catalog_provider(monkeypatch, name: str, scenario: str) -> None:
    """把 fake_agent 场景注册进 CATALOG（run_main / probe_main 的 resolve 入口）。"""
    monkeypatch.setitem(
        CATALOG,
        name,
        ProviderEntry(
            name=name,
            mode="acp",
            command=sys.executable,
            args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        ),
    )


@pytest.mark.asyncio
async def test_run_error_event_precedes_session_started(tmp_path, monkeypatch) -> None:
    """非法模型 → run_main 仍 exit 0，事件流 error 在 session_started 之前。"""
    install_catalog_provider(monkeypatch, "fake_model_run", "model_select.jsonl")
    server = MockServer()
    await server.start()
    try:
        code = await asyncio.wait_for(
            app_module.run_main(
                "fake_model_run",
                "cs_1",
                str(tmp_path),
                server.http_url,
                model_cli="acme/nope",
            ),
            timeout=60,
        )
        assert code == 0
        types = server.event_types()
        assert types[0] == "error"
        assert "session_started" in types
        assert types.index("error") < types.index("session_started")
        error = next(e for e in server.events if e["event"] == "error")
        assert error["data"]["code"] == "model_apply_failed"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_run_valid_model_no_error_event(tmp_path, monkeypatch) -> None:
    """合法模型 → 无 error 事件，首个事件即 session_started。"""
    install_catalog_provider(monkeypatch, "fake_model_run_ok", "model_select.jsonl")
    server = MockServer()
    await server.start()
    try:
        code = await asyncio.wait_for(
            app_module.run_main(
                "fake_model_run_ok",
                "cs_1",
                str(tmp_path),
                server.http_url,
                model_cli="acme/big-one",
            ),
            timeout=60,
        )
        assert code == 0
        assert "error" not in server.event_types()
        assert server.event_types()[0] == "session_started"
        assert marker_text(tmp_path) == "set_config_option:model:acme/big-one\n"
    finally:
        await server.stop()


def _run_probe(monkeypatch, tmp_path, name: str, **kwargs) -> tuple[int, str]:
    """跑一次 probe_main，返回 (退出码, console 输出)。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path / "home"))
    install_catalog_provider(monkeypatch, name, kwargs.pop("scenario"))
    buffer = io.StringIO()
    code = asyncio.run(
        app_module.probe_main(
            name,
            "cs_model",
            str(tmp_path / "work"),
            "你好",
            fresh=True,
            out=buffer,
            **kwargs,
        )
    )
    return code, buffer.getvalue()


def test_probe_model_degrades_to_error_line(monkeypatch, tmp_path) -> None:
    """probe --model 非法值 → console 输出 [error] 行（binding 行后、turn 前）。"""
    (tmp_path / "work").mkdir()
    code, out = _run_probe(
        monkeypatch,
        tmp_path,
        "fake_model_probe_bad",
        scenario="model_select.jsonl",
        model="acme/nope",
    )
    assert code == 0
    assert "[error] model_apply_failed:" in out
    assert "acme/small, acme/big-one" in out  # 可用清单为逗号拼接的自然语言形态
    assert out.index("[session]") < out.index("[error]") < out.index("[turn] start")
    assert marker_text(tmp_path / "work") == ""


def test_probe_model_success_records_marker(monkeypatch, tmp_path) -> None:
    """probe --model 合法值 → marker 记录 set_config_option，无 error 行。"""
    (tmp_path / "work").mkdir()
    code, out = _run_probe(
        monkeypatch,
        tmp_path,
        "fake_model_probe_ok",
        scenario="model_select.jsonl",
        model="acme/big-one",
    )
    assert code == 0
    assert "[error]" not in out
    assert marker_text(tmp_path / "work") == "set_config_option:model:acme/big-one\n"

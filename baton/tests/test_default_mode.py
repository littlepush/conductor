"""catalog default_mode 机制测试（kimi 方案设计 D2 / WBS T2 用例 ①–⑧）。

覆盖：
- 无 --agent 且条目带 default_mode → 建会话后按能力择优切换（marker 断言）；
- 词表走 configOptions 路径同样生效；
- 显式 --agent 优先于 default_mode，两者不叠加；
- new 会话词表不含该值 / 无 mode 能力 → StartupCheckError（退出码 2 语义）；
- resume 会话同失败 → 不抛异常，default_mode_apply_error 非空，app 层产出 error 事件；
- 无 default_mode 且无 --agent → 零 mode 请求（既有行为，防回归）；
- 无新字段的条目行为与现状一致（防回归）；
- resume 中 _switch_mode 抛 ConnectionError → 上抛不降级；RpcError 降级捕获。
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
from mock_server import MockServer

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
PROMPT = [{"type": "text", "text": "测试 prompt"}]
RUN_TIMEOUT = 60


def make_provider(scenario: str, **entry_kwargs: Any) -> AcpProvider:
    """以 fake_agent 构建 AcpProvider（可携带 default_mode 等机制字段）。"""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        **entry_kwargs,
    )
    return AcpProvider(entry)


def marker_text(workdir: Path) -> str:
    """读取 fake_agent 的 mode 切换标记文件（无则空串）。"""
    path = workdir / "mode_marker.txt"
    return path.read_text(encoding="utf-8") if path.exists() else ""


async def open_and_run(
    provider: AcpProvider, workdir: Path, binding: Binding | None = None, agent: str | None = None
) -> tuple[Any, list[Any]]:
    """open_session + 一个完整 turn，返回 (session, 事件列表)。"""
    session = await provider.open_session(workdir.as_posix(), binding or Binding(None), agent=agent)
    from baton.providers.base import TurnContext

    events: list[Any] = []
    turn = TurnContext(session_id="cs_1", provider="fake")
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()
    return session, events


# ---- 用例①：无 --agent 且条目带 default_mode → set_mode 被调用 ----


@pytest.mark.asyncio
async def test_default_mode_applied_without_agent(tmp_path) -> None:
    """modes 词表命中 → session/set_mode 切到默认模式（marker 留痕，无降级）。"""
    provider = make_provider("modes_set_mode.jsonl", default_mode="plan")
    await provider.start()
    session, events = await open_and_run(provider, tmp_path)
    assert marker_text(tmp_path) == "set_mode:plan\n"
    assert session.default_mode_apply_error is None
    assert events[-1].data["stop_reason"] == "end_turn"


# ---- 用例②：词表走 configOptions 路径同样生效 ----


@pytest.mark.asyncio
async def test_default_mode_via_config_options(tmp_path) -> None:
    """无 modes、configOptions 含 category=mode → session/set_config_option。"""
    provider = make_provider("config_options_mode.jsonl", default_mode="build")
    await provider.start()
    session, _ = await open_and_run(provider, tmp_path)
    assert marker_text(tmp_path) == "set_config_option:mode:build\n"
    assert session.default_mode_apply_error is None


# ---- 用例③：显式 --agent 优先于 default_mode（不叠加）----


@pytest.mark.asyncio
async def test_agent_overrides_default_mode(tmp_path) -> None:
    """--agent 与 default_mode 同时存在 → 只按 --agent 切换一次。"""
    provider = make_provider("modes_set_mode.jsonl", default_mode="build")
    await provider.start()
    await open_and_run(provider, tmp_path, agent="plan")
    assert marker_text(tmp_path) == "set_mode:plan\n"


# ---- 用例④：new 会话词表不含 / 无 mode 能力 → StartupCheckError ----


@pytest.mark.asyncio
async def test_new_session_unknown_mode_raises(tmp_path) -> None:
    """new 会话 + default_mode 不在词表 → StartupCheckError（退出码 2 语义）。"""
    provider = make_provider("modes_set_mode.jsonl", default_mode="yolo")
    await provider.start()
    with pytest.raises(StartupCheckError, match="not in the list of available modes"):
        await provider.open_session(tmp_path.as_posix(), Binding(None))


@pytest.mark.asyncio
async def test_new_session_no_mode_capability_raises(tmp_path) -> None:
    """new 会话 + provider 无 mode 能力 → StartupCheckError。"""
    provider = make_provider("no_mode_capability.jsonl", default_mode="plan")
    await provider.start()
    with pytest.raises(StartupCheckError, match="declares no mode capability"):
        await provider.open_session(tmp_path.as_posix(), Binding(None))


# ---- 用例⑤：resume 会话失败 → 降级不抛异常 + error 事件 ----


@pytest.mark.asyncio
async def test_resume_failure_degrades(tmp_path) -> None:
    """resume 会话 default_mode 切换失败 → 不抛异常，降级原因非空，turn 正常完成。"""
    provider = make_provider("modes_set_mode.jsonl", default_mode="yolo")
    await provider.start()
    # fake_agent 缺省声明 resume 能力 → 带 binding 即走 session/resume
    session, events = await open_and_run(provider, tmp_path, binding=Binding("sess_prev"))
    assert session.default_mode_apply_error is not None
    assert "default_mode_apply_failed" in session.default_mode_apply_error
    assert marker_text(tmp_path) == ""
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_resume_failure_run_emits_error_event(tmp_path, monkeypatch) -> None:
    """resume 失败 → run 链路 error 事件先于 session_started 上行，turn 照常完成。"""
    server = MockServer()
    await server.start()
    try:
        base_args = [str(AGENT), "--script", str(SCENARIOS / "modes_set_mode.jsonl")]
        # 第一轮：default_mode 合法 → new 成功并写回 binding
        monkeypatch.setitem(
            CATALOG,
            "fake_dm_run",
            ProviderEntry(
                name="fake_dm_run",
                mode="acp",
                command=sys.executable,
                args=base_args,
                default_mode="plan",
            ),
        )
        code = await asyncio.wait_for(
            app_module.run_main("fake_dm_run", "cs_dm", str(tmp_path), server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        assert server.bindings[("cs_dm", "fake_dm_run")] == "sess_fake_1"
        server.reset_events()
        # 第二轮：同一 binding → resume；default_mode 改为词表外的值 → 降级
        monkeypatch.setitem(
            CATALOG,
            "fake_dm_run",
            ProviderEntry(
                name="fake_dm_run",
                mode="acp",
                command=sys.executable,
                args=base_args,
                default_mode="yolo",
            ),
        )
        code = await asyncio.wait_for(
            app_module.run_main("fake_dm_run", "cs_dm", str(tmp_path), server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        types = server.event_types()
        assert "error" in types
        assert types.index("error") < types.index("session_started")
        assert types[-1] == "turn_finished"
    finally:
        await server.stop()


def test_resume_failure_probe_prints_error_line(monkeypatch, tmp_path) -> None:
    """probe 链路：预置 debug 缓存使命中 resume → console 输出 [error] 降级行。"""
    import io
    import json

    home = tmp_path / "home"
    debug_dir = home / "baton" / "debug"
    debug_dir.mkdir(parents=True)
    (debug_dir / "cs_dm_probe.json").write_text(
        json.dumps({"fake_dm_probe": "sess_prev"}), encoding="utf-8"
    )
    monkeypatch.setenv("BATON_HOME", str(home))
    monkeypatch.setitem(
        CATALOG,
        "fake_dm_probe",
        ProviderEntry(
            name="fake_dm_probe",
            mode="acp",
            command=sys.executable,
            args=[str(AGENT), "--script", str(SCENARIOS / "modes_set_mode.jsonl")],
            default_mode="yolo",
        ),
    )
    workdir = tmp_path / "work"
    workdir.mkdir()
    buffer = io.StringIO()
    code = asyncio.run(
        app_module.probe_main(
            "fake_dm_probe", "cs_dm_probe", str(workdir.as_posix()), "你好", fresh=False, out=buffer
        )
    )
    assert code == 0
    out = buffer.getvalue()
    assert "[error] default_mode_apply_failed:" in out
    assert out.index("[session]") < out.index("[error]") < out.index("[turn] start")
    assert marker_text(workdir) == ""


# ---- 用例⑥：无 default_mode 且无 --agent → 零 mode 请求（防回归）----


@pytest.mark.asyncio
async def test_no_default_mode_no_mode_requests(tmp_path) -> None:
    """条目未声明 default_mode、未传 --agent → 不发任何 mode 请求。"""
    provider = make_provider("modes_set_mode.jsonl")
    await provider.start()
    session, _ = await open_and_run(provider, tmp_path)
    assert marker_text(tmp_path) == ""
    assert session.default_mode_apply_error is None


# ---- 用例⑦：无新字段的条目行为与现状完全一致（防回归）----


def test_entries_without_new_fields_unchanged() -> None:
    """既有条目（opencode / zcode）不带新字段 → 值为 None，保真度标定不变。"""
    from baton.catalog import fidelity_of, resolve
    from baton.events import FIDELITY_FULL, FIDELITY_PARTIAL

    for name in ("opencode", "zcode"):
        entry = resolve(name)
        assert entry.default_mode is None
        assert entry.auth_probe is None
    assert fidelity_of(resolve("opencode")) == FIDELITY_FULL
    bare = ProviderEntry(name="x", mode="acp", command="x", missing=("usage",))
    assert bare.default_mode is None and bare.auth_probe is None
    assert fidelity_of(bare) == FIDELITY_PARTIAL


# ---- 用例⑧：resume 中 ConnectionError 上抛不降级 ----


@pytest.mark.asyncio
async def test_connection_error_not_swallowed(tmp_path) -> None:
    """resume 中 _switch_mode 抛 ConnectionError → 原样上抛（传输层死亡路径）。"""
    provider = make_provider("modes_set_mode.jsonl", default_mode="plan")
    await provider.start()
    session = await provider.open_session(
        tmp_path.as_posix(), Binding("sess_prev")
    )  # resume 成功建立（plan 在词表内）
    try:

        async def raise_connection_error(mode_id: str) -> None:
            raise ConnectionError("transport dead")

        session._switch_mode = raise_connection_error  # type: ignore[method-assign]
        with pytest.raises(ConnectionError):
            await session.apply_default_mode()
        assert session.default_mode_apply_error is None
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_rpc_error_swallowed_on_resume(tmp_path) -> None:
    """resume 中 _switch_mode 抛 RpcError → 降级捕获写入降级原因，不上抛。"""
    provider = make_provider("modes_set_mode.jsonl", default_mode="plan")
    await provider.start()
    session = await provider.open_session(tmp_path.as_posix(), Binding("sess_prev"))
    try:

        async def raise_rpc_error(mode_id: str) -> None:
            raise RpcError(-32000, "rejected")

        session._switch_mode = raise_rpc_error  # type: ignore[method-assign]
        await session.apply_default_mode()
        assert session.default_mode_apply_error is not None
        assert "-32000" in session.default_mode_apply_error
    finally:
        await session.close()

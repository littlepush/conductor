"""probe 编排测试：启动序列、binding 解析行、debug 缓存写回、退出码。

用注入的 fake provider 隔离 agent 子进程，专注编排逻辑本身；
与真实 agent 的全链路在 test_acp_session.py，真机冒烟另行执行。
"""

from pathlib import Path

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry, StartupCheckError
from baton.events import (
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    make_event,
)
from baton.providers.base import Binding, TurnContext
from baton.providers.registry import InstallProbe


class FakeSession:
    """最小 AgentSession 假实现：按脚本吐事件。"""

    def __init__(self, agent_session_id: str, resumed: str, stop_reason: str = "end_turn") -> None:
        self.agent_session_id = agent_session_id
        self.resumed = resumed
        self.baton_instance = "baton@test/01"
        self._stop_reason = stop_reason
        self.prompt_count = 0
        from baton.providers.acp.handshake import AgentInfo

        self.agent_info = AgentInfo(
            protocol_version=1,
            agent_name="fake",
            agent_version="0.0.1",
            load_session=True,
            can_resume=True,
            prompt_capabilities=["image"],
        )

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        self.prompt_count += 1
        yield make_event(
            EVENT_TURN_STARTED,
            {"prompt_summary": "测试", "block_count": len(blocks)},
            turn.session_id,
            turn.provider,
            "baton@test/01",
            self.agent_session_id,
        )
        yield make_event(
            EVENT_MESSAGE_CHUNK,
            {
                "message_id": "m1",
                "role": "assistant",
                "block_index": 0,
                "content": {"type": "text", "text": "你好"},
                "synthetic_message_id": False,
            },
            turn.session_id,
            turn.provider,
            "baton@test/01",
            self.agent_session_id,
        )
        yield make_event(
            EVENT_TOOL_CALL,
            {
                "tool_call_id": "t1",
                "title": "读取",
                "name": "Read",
                "kind": "read",
                "action": "read_file",
                "targets": [],
                "status": "completed",
                "background": None,
                "content": None,
                "locations": None,
                "raw": {},
            },
            turn.session_id,
            turn.provider,
            "baton@test/01",
            self.agent_session_id,
        )
        yield make_event(
            EVENT_TURN_FINISHED,
            {
                "stop_reason": self._stop_reason,
                "usage": None,
                "duration_ms": 5,
                "open_tool_calls": [],
            },
            turn.session_id,
            turn.provider,
            "baton@test/01",
            self.agent_session_id,
        )

    async def cancel(self) -> None:
        return None

    async def close(self) -> None:
        return None


class FakeProvider:
    """最小 Provider 假实现：按预设恢复策略建会话。"""

    name = "fake"
    mode = "acp"

    def __init__(self, session: FakeSession) -> None:
        self._session = session

    async def start(self) -> None:
        return None

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> FakeSession:
        self.seen_binding = binding
        if binding is None or binding.agent_session_id is None:
            self._session.resumed = "new"
        else:
            self._session.resumed = "resume"
        return self._session

    async def stop(self) -> None:
        return None


def install_fake(monkeypatch, session: FakeSession) -> FakeProvider:
    provider = FakeProvider(session)
    monkeypatch.setattr(
        app_module, "build_provider", lambda entry, *, decline_mode_switch=True: provider
    )
    # 测试环境 PATH 不含真实 opencode 的安装路径，安装校验注入为已安装
    monkeypatch.setattr(
        app_module, "probe_install", lambda entry: InstallProbe(ok=True, detail="/fake/path")
    )
    return provider


def test_probe_first_run_new_then_second_run_resume(monkeypatch, tmp_path: Path) -> None:
    """多 turn 复用验证：第一次 new；同 session 第二次 resume 且 agent session id 相同。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    session = FakeSession("sess_fake_1", resumed="new")
    install_fake(monkeypatch, session)

    out1 = _run_probe(monkeypatch, fresh=True)
    assert "[session] cs_t1: no binding found -> new (agent session: sess_fake_1)" in out1
    assert out1.index("[session]") < out1.index("[turn] start")  # binding 行固定第一行

    # 同一 --session 第二次：缓存命中 → resume，agent session id 与上轮相同
    out2 = _run_probe(monkeypatch, fresh=False)
    assert (
        "[session] cs_t1: debug cache hit -> resume (agent session: sess_fake_1, same as the previous turn)"
        in out2
    )


def test_probe_fresh_resets_cache(monkeypatch, tmp_path: Path) -> None:
    """--fresh 清缓存 → 回到 new。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    session = FakeSession("sess_x", resumed="new")
    install_fake(monkeypatch, session)

    _run_probe(monkeypatch, fresh=False)
    out = _run_probe(monkeypatch, fresh=True)
    assert "no binding found -> new" in out


def test_probe_error_turn_exit_code(monkeypatch, tmp_path: Path) -> None:
    """turn 以 error 收尾 → 退出码 4，且不写缓存。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    session = FakeSession("sess_err", resumed="new", stop_reason="error")
    install_fake(monkeypatch, session)
    import asyncio

    exit_code = asyncio.run(
        app_module.probe_main("opencode", "cs_e", str(tmp_path), "hi", fresh=False)
    )
    assert exit_code == 4
    from baton.debugcache import DebugCache

    assert DebugCache().load("cs_e") == {}


def test_probe_catalog_miss_exit_code(monkeypatch, tmp_path: Path) -> None:
    """catalog 未命中 → 退出码 2。"""
    import asyncio

    assert (
        asyncio.run(app_module.probe_main("no-such", "cs", str(tmp_path), "hi", fresh=False)) == 2
    )


def test_probe_install_miss_exit_code(monkeypatch, tmp_path: Path) -> None:
    """未安装 → 退出码 2（退出码契约：自检失败）。"""
    import asyncio

    monkeypatch.setitem(
        CATALOG,
        "ghost",
        ProviderEntry(name="ghost", mode="acp", command="baton-definitely-missing-cmd"),
    )
    with pytest.raises(StartupCheckError):
        app_module.prepare_entry("ghost")
    assert asyncio.run(app_module.probe_main("ghost", "cs", str(tmp_path), "hi", fresh=False)) == 2


def test_probe_agent_unreachable_exit_code(monkeypatch, tmp_path: Path) -> None:
    """agent 会话建立失败（起不来 / 握手失败）→ 人类可读 + 退出码 4，无裸 traceback。"""
    import asyncio

    class UnreachableProvider(FakeProvider):
        async def open_session(
            self,
            workdir: str,
            binding: Binding | None,
            agent: str | None = None,
            thought_level: str | None = None,
            model: str | None = None,
            *,
            human_request_wait: bool = True,
        ) -> FakeSession:
            raise ConnectionError("agent 子进程退出（exit=1）")

    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    monkeypatch.setattr(
        app_module,
        "build_provider",
        lambda entry, *, decline_mode_switch=True: UnreachableProvider(FakeSession("s", "new")),
    )
    monkeypatch.setattr(
        app_module, "probe_install", lambda entry: InstallProbe(ok=True, detail="/fake/path")
    )

    import io

    buffer = io.StringIO()
    exit_code = asyncio.run(
        app_module.probe_main("opencode", "cs_u", str(tmp_path), "hi", fresh=False, out=buffer)
    )
    assert exit_code == 4
    assert "agent session setup failed" in buffer.getvalue()
    # 失败同时写 error 级文件日志（baton.log 里的失败原因原文），带失败所处阶段名（Issue #57）
    log_text = (tmp_path / "baton" / "logs" / "baton.log").read_text(encoding="utf-8")
    assert "ERROR baton.app agent session setup failed (phase: unknown phase)" in log_text


def _run_probe(monkeypatch, fresh: bool) -> str:
    """跑一次 probe_main，返回 console 输出文本。"""
    import asyncio
    import io

    buffer = io.StringIO()
    exit_code = asyncio.run(
        app_module.probe_main(
            "opencode", "cs_t1", str(Path(__file__).parent), "你好", fresh=fresh, out=buffer
        )
    )
    assert exit_code == 0
    return buffer.getvalue()


def test_prepare_entry_replaces_command_with_resolved_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """启动自检通过后：条目里的 command 换成解析出的绝对路径。

    PATH 里没有该命令时，靠 BATON_PROVIDER_BIN_<名字> 找到可执行文件就能起
    （设计决定 D-7 的第二层）——run / probe / metadata 三条路径都走这里。
    """
    from baton.catalog import provider_bin_env_name

    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv(provider_bin_env_name("demo"), str(binary))
    monkeypatch.setattr(app_module, "load_provider_overrides", lambda: {}, raising=False)
    entry = ProviderEntry(name="demo", mode="acp", command="demo-bin")
    monkeypatch.setitem(CATALOG, "demo", entry)

    prepared = app_module.prepare_entry("demo")

    assert prepared.command == str(binary)


def test_prepare_entry_reports_four_layers_when_binary_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """可执行文件四层都找不到：报错带各层的尝试结果与修复办法。"""
    from baton.catalog import provider_bin_env_name

    monkeypatch.delenv(provider_bin_env_name("demo"), raising=False)
    monkeypatch.setattr(app_module, "load_provider_overrides", lambda: {}, raising=False)
    entry = ProviderEntry(name="demo", mode="acp", command="demo-bin-missing")
    monkeypatch.setitem(CATALOG, "demo", entry)

    with pytest.raises(StartupCheckError) as excinfo:
        app_module.prepare_entry("demo")

    message = str(excinfo.value)
    assert excinfo.value.exit_code == 2
    assert "demo-bin-missing" in message
    assert "tried the four layers in order" in message
    assert "how to fix" in message
    assert "builtin candidate" in message

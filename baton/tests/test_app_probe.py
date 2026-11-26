"""Test app probe module."""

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
    """Fake Session."""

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
            {"prompt_summary": "test", "block_count": len(blocks)},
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
                "content": {"type": "text", "text": "hello"},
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
                "title": "read",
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
    """Fake Provider."""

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

    monkeypatch.setattr(
        app_module, "probe_install", lambda entry: InstallProbe(ok=True, detail="/fake/path")
    )
    return provider


def test_probe_first_run_new_then_second_run_resume(monkeypatch, tmp_path: Path) -> None:
    """Test that probe first run new then second run resume."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    session = FakeSession("sess_fake_1", resumed="new")
    install_fake(monkeypatch, session)

    out1 = _run_probe(monkeypatch, fresh=True)
    assert "[session] cs_t1: no binding found -> new (agent session: sess_fake_1)" in out1
    assert out1.index("[session]") < out1.index("[turn] start")

    out2 = _run_probe(monkeypatch, fresh=False)
    assert (
        "[session] cs_t1: debug cache hit -> resume (agent session: sess_fake_1, same as the previous turn)"
        in out2
    )


def test_probe_fresh_resets_cache(monkeypatch, tmp_path: Path) -> None:
    """Test that probe fresh resets cache."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    session = FakeSession("sess_x", resumed="new")
    install_fake(monkeypatch, session)

    _run_probe(monkeypatch, fresh=False)
    out = _run_probe(monkeypatch, fresh=True)
    assert "no binding found -> new" in out


def test_probe_error_turn_exit_code(monkeypatch, tmp_path: Path) -> None:
    """Test that probe error turn exit code."""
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
    """Test that probe catalog miss exit code."""
    import asyncio

    assert (
        asyncio.run(app_module.probe_main("no-such", "cs", str(tmp_path), "hi", fresh=False)) == 2
    )


def test_probe_install_miss_exit_code(monkeypatch, tmp_path: Path) -> None:
    """Test that probe install miss exit code."""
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
    """Test that probe agent unreachable exit code."""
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
            raise ConnectionError("agent sun wind willow moon (exit=1)")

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

    log_text = (tmp_path / "baton" / "logs" / "baton.log").read_text(encoding="utf-8")
    assert "ERROR baton.app agent session setup failed (phase: unknown phase)" in log_text


def _run_probe(monkeypatch, fresh: bool) -> str:
    """Run probe."""
    import asyncio
    import io

    buffer = io.StringIO()
    exit_code = asyncio.run(
        app_module.probe_main(
            "opencode",
            "cs_t1",
            str(Path(__file__).parent),
            "hello",
            fresh=fresh,
            out=buffer,
        )
    )
    assert exit_code == 0
    return buffer.getvalue()


def test_prepare_entry_replaces_command_with_resolved_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that prepare entry replaces command with resolved path."""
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
    """Test that prepare entry reports four layers when binary missing."""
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

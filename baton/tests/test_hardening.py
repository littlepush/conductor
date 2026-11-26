"""Test hardening module."""

import argparse
import asyncio
import contextlib
import logging
import os
import signal
import sys
from pathlib import Path
from typing import Any

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, SOURCE_PATH, BinaryResolution, ProviderEntry
from baton.providers.acp.session import AcpProvider
from baton.providers.base import Binding, TurnContext, kill_child_sync
from baton.providers.exec_mode.runner import ExecProvider
from baton.providers.registry import InstallProbe
from baton.turn import set_pdeathsig, watch_parent_die
from mock_server import MockServer

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)
RUN_TIMEOUT = 30


def make_entry(name: str, scenario: str, **overrides: Any) -> ProviderEntry:
    """Make entry."""
    fields: dict[str, Any] = {
        "name": name,
        "mode": "acp",
        "command": sys.executable,
        "args": [str(AGENT), "--script", str(SCENARIOS / scenario)],
    }
    fields.update(overrides)
    return ProviderEntry(**fields)


def events_of(server: MockServer, event_name: str) -> list[dict]:
    return [e for e in server.events if e.get("event") == event_name]


@pytest.mark.asyncio
async def test_drill_agent_crash(monkeypatch) -> None:
    """Test that drill agent crash."""
    server = MockServer()
    await server.start()
    try:
        entry = make_entry("fake_crash", "crash_flow.jsonl")
        monkeypatch.setitem(CATALOG, entry.name, entry)
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_drill1", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 4
        errors = events_of(server, "error")
        assert any("exit" in e["data"]["message"] or "exit" in e["data"]["message"] for e in errors)
        finished = events_of(server, "turn_finished")
        assert len(finished) == 1
        assert finished[0]["data"]["stop_reason"] == "error"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_drill_baton_killed_then_new_turn_resumes(monkeypatch) -> None:
    """Test that drill baton killed then new turn resumes."""
    monkeypatch.setattr("baton.upstream.ws.CLOSE_TIMEOUT", 0.1)
    server = MockServer(hang_after_events=2, shutdown_timeout=0.1)
    await server.start()
    try:
        entry = make_entry("fake_a", "new_flow.jsonl")
        monkeypatch.setitem(CATALOG, entry.name, entry)

        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_drill2", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        assert server.event_types().count("turn_finished") == 0
        assert server.bindings[("cs_drill2", "fake_a")] == "sess_fake_1"

        server.reset_events()
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_drill2", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        started = events_of(server, "session_started")
        assert started[0]["data"]["resumed"] == "resume"
        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_drill_buffer_overflow_aborts_turn(monkeypatch) -> None:
    """Test that drill buffer overflow aborts turn."""
    monkeypatch.setattr("baton.upstream.buffer.DEFAULT_BUFFER_CAP", 3)
    server = MockServer()
    await server.start()
    try:
        entry = make_entry("fake_a", "new_flow.jsonl")
        monkeypatch.setitem(CATALOG, entry.name, entry)
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_drill4", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 4
        errors = events_of(server, "error")
        assert any(e["data"]["code"] == "buffer_overflow" for e in errors)

        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_drill_long_turn_survives_with_acks(monkeypatch) -> None:
    """Test that drill long turn survives with acks."""
    monkeypatch.setattr("baton.upstream.buffer.DEFAULT_BUFFER_CAP", 8)
    server = MockServer(ack_after_persist=True)
    await server.start()
    try:
        entry = make_entry("fake_noisy", "acp_noisy_flow.jsonl")
        monkeypatch.setitem(CATALOG, entry.name, entry)
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_drill5", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        assert len(server.events) > 8
        assert server.event_types().count("turn_finished") == 1
        assert len(server.ack_commands) > 0
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_watch_parent_die_triggers_on_ppid_change() -> None:
    """Test that watch parent die triggers on ppid change."""
    fired = asyncio.Event()
    calls: list[int] = []
    ppid_sequence = iter([100, 100, 1])

    def fake_get_ppid() -> int:
        return next(ppid_sequence)

    async def run():
        await watch_parent_die(
            lambda: (calls.append(1), fired.set()),
            interval=0.01,
            initial_ppid=100,
            get_ppid=fake_get_ppid,
        )

    await asyncio.wait_for(run(), timeout=5)
    assert fired.is_set() and len(calls) == 1


@pytest.mark.asyncio
async def test_watch_parent_die_quiet_while_alive() -> None:
    """Test that watch parent die quiet while alive."""
    fired = asyncio.Event()

    async def run():
        await watch_parent_die(fired.set, interval=0.01, initial_ppid=4242, get_ppid=lambda: 4242)

    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(run(), timeout=0.15)
    assert not fired.is_set()


def test_set_pdeathsig_best_effort() -> None:
    """Test that set pdeathsig best effort."""
    result = set_pdeathsig()
    assert isinstance(result, bool)


@pytest.mark.asyncio
async def test_drill_parent_death_process_level(monkeypatch, tmp_path: Path) -> None:
    """Test that drill parent death process level."""
    server = MockServer()
    await server.start()
    try:
        monkeypatch.setenv("BATON_HOME", str(tmp_path))

        fake_home = tmp_path / "baton-home"
        config_dir = fake_home / ".config" / "baton"
        config_dir.mkdir(parents=True)
        fake_bin = tmp_path / "fake-opencode"
        scenario = SCENARIOS / "hang_until_cancel.jsonl"
        fake_bin.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{AGENT}" --script "{scenario}"\n',
            encoding="utf-8",
        )
        fake_bin.chmod(0o755)
        (config_dir / "baton.toml").write_text(
            f'[providers.opencode]\ncommand = "{fake_bin}"\n', encoding="utf-8"
        )

        intermediate_code = (
            "import subprocess, sys, time\n"
            f"p = subprocess.Popen([{sys.executable!r}, '-m', 'baton', 'run',"
            f" '--provider', 'opencode', '--session', 'cs_drill6',"
            f" '--workdir', {WORKDIR!r}, '--server-url', {server.http_url!r}])\n"
            "print(p.pid, flush=True)\n"
            "time.sleep(120)\n"
        )

        subprocess_env = {
            **os.environ,
            "HOME": str(fake_home),
            "BATON_HOME": str(tmp_path),
        }
        intermediate = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            intermediate_code,
            cwd=TESTS_DIR.parent.parent,
            stdout=asyncio.subprocess.PIPE,
            env=subprocess_env,
        )
        assert intermediate.stdout is not None
        raw_pid = await asyncio.wait_for(intermediate.stdout.readline(), timeout=30)
        baton_pid = int(raw_pid.split()[0])

        try:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 20
            while not events_of(server, "turn_started"):
                assert loop.time() < deadline, "wait turn_started timeout when"
                await asyncio.sleep(0.05)

            intermediate.kill()
            await intermediate.wait()

            deadline = loop.time() + 10
            while True:
                try:
                    os.kill(baton_pid, 0)
                except ProcessLookupError:
                    break
                assert loop.time() < deadline, "baton moss rose sage olive"
                await asyncio.sleep(0.1)
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.kill(baton_pid, signal.SIGKILL)
            with contextlib.suppress(ProcessLookupError):
                intermediate.kill()
            with contextlib.suppress(asyncio.CancelledError, ProcessLookupError):
                await intermediate.wait()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_drill_sigterm_graceful_cancel(monkeypatch) -> None:
    """Test that drill sigterm graceful cancel."""
    server = MockServer(cancel_on_event="message_chunk")
    await server.start()
    try:
        entry = make_entry("fake_sig", "hang_until_cancel.jsonl")
        monkeypatch.setitem(CATALOG, entry.name, entry)

        task = asyncio.create_task(
            app_module.run_main(entry.name, "cs_drill5", WORKDIR, server.http_url)
        )
        await asyncio.sleep(0.5)
        os.kill(os.getpid(), signal.SIGTERM)
        code = await asyncio.wait_for(task, timeout=RUN_TIMEOUT)
        assert code == 0
        assert server.event_types()[-1] == "turn_finished"
        assert server.events[-1]["data"]["stop_reason"] == "cancelled"
    finally:
        await server.stop()


# ---- doctor ----


def test_doctor_all_green(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Test that doctor all green."""
    import asyncio
    import threading

    from mock_server import MockServer

    server = MockServer()
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()

    asyncio.run_coroutine_threadsafe(server.start(), loop).result(10)
    try:
        monkeypatch.setenv("BATON_HOME", str(tmp_path))
        monkeypatch.setenv("BATON_SERVER_URL", server.http_url)
        monkeypatch.setattr(
            app_module, "probe_install", lambda entry: InstallProbe(ok=True, detail="/fake/path")
        )
        args = argparse.Namespace(server_url=server.http_url)
        code = app_module.doctor_entry(args)
        output = capsys.readouterr().out
        assert code == 0, f"code={code} output={output!r}"
    finally:
        asyncio.run_coroutine_threadsafe(server.stop(), loop).result(10)
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=5)


def test_doctor_reports_failures(
    monkeypatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Test that doctor reports failures."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    monkeypatch.setenv("BATON_SERVER_URL", "http://127.0.0.1:1")
    args = argparse.Namespace(server_url=None)
    code = app_module.doctor_entry(args)
    output = capsys.readouterr().out
    assert code == 1
    assert "FAIL" in output


def test_doctor_server_unconfigured_is_skip(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Test that doctor server unconfigured is skip."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    monkeypatch.delenv("BATON_SERVER_URL", raising=False)
    args = argparse.Namespace(server_url=None)
    code = app_module.doctor_entry(args)
    output = capsys.readouterr().out
    assert code == 0
    assert "SKIP" in output


def test_doctor_shows_binary_resolution(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Test that doctor shows binary resolution."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    monkeypatch.delenv("BATON_SERVER_URL", raising=False)
    resolution = BinaryResolution(path="/opt/homebrew/bin/opencode", source=SOURCE_PATH)
    monkeypatch.setattr(
        app_module,
        "probe_install",
        lambda entry: InstallProbe(ok=True, detail="/opt/homebrew/bin/opencode", binary=resolution),
    )
    args = argparse.Namespace(server_url=None)
    code = app_module.doctor_entry(args)
    output = capsys.readouterr().out
    assert code == 0
    assert f"{SOURCE_PATH} -> /opt/homebrew/bin/opencode" in output


def test_doctor_shows_repair_hint_when_binary_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Test that doctor shows repair hint when binary missing."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    monkeypatch.delenv("BATON_SERVER_URL", raising=False)
    resolution = BinaryResolution(
        attempts=(
            "moss olive fog wood: fir pine fog field configuration",
            "environment variable BATON_PROVIDER_BIN_DEMO: fir pine fog field settings",
            "PATH lake elm ash cedar:PATH rose spring hazel sand demo-bin",
        )
    )
    monkeypatch.setattr(
        app_module,
        "probe_install",
        lambda entry: InstallProbe(
            ok=False, detail="ocean pond leaf cliff `demo-bin`", binary=resolution
        ),
    )
    args = argparse.Namespace(server_url=None)
    code = app_module.doctor_entry(args)
    output = capsys.readouterr().out
    assert code == 0
    assert "executable not found" in output
    assert "how to fix" in output

    assert "builtin candidate" in output
    assert "custom" in output


def test_logging_rotation_file_created(monkeypatch, tmp_path: Path) -> None:
    """Test that logging rotation file created."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    from baton import logging_setup

    path = logging_setup.configure_logging()
    assert path == tmp_path / "baton" / "logs" / "baton.log"
    logging.getLogger("baton.test").info("oak marsh spring birch write test")
    for handler in logging.getLogger("baton").handlers:
        handler.flush()
    assert path.exists()
    assert "oak marsh spring birch write test" in path.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_acp_session_kill_child_terminates_agent(tmp_path: Path) -> None:
    """Test that acp session kill child terminates agent."""
    pidfile = tmp_path / "agent.pid"
    entry = ProviderEntry(
        name="fake_a",
        mode="acp",
        command=sys.executable,
        args=[
            str(AGENT),
            "--script",
            str(SCENARIOS / "hang_until_cancel.jsonl"),
            "--pidfile",
            str(pidfile),
        ],
    )
    provider = AcpProvider(entry)
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))

    deadline = asyncio.get_running_loop().time() + 5
    while not pidfile.exists():
        assert asyncio.get_running_loop().time() < deadline, "wait agent write pidfile timeout when"
        await asyncio.sleep(0.02)
    agent_pid = int(pidfile.read_text())

    session.kill_child()
    deadline = asyncio.get_running_loop().time() + 5
    while True:
        try:
            os.kill(agent_pid, 0)
        except ProcessLookupError:
            break
        assert asyncio.get_running_loop().time() < deadline, "agent cliff violet elm vale"
        await asyncio.sleep(0.05)
    await session.close()


@pytest.mark.asyncio
async def test_exec_session_kill_child_terminates_process() -> None:
    """Test that exec session kill child terminates process."""
    sample = TESTS_DIR / "fixtures" / "exec" / "sample_cli.py"
    entry = ProviderEntry(
        name="exec-kill",
        mode="exec",
        command=sys.executable,
        args=[str(sample), "--sleep", "30"],
        timeout_seconds=30.0,
    )
    provider = ExecProvider(entry)
    await provider.start()
    session = await provider.open_session(WORKDIR, None)

    async def consume() -> None:
        async for _ in session.prompt(
            TurnContext(session_id="cs", provider="exec-kill"),
            [{"type": "text", "text": "x"}],
        ):
            pass

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.2)
    proc = session._proc  # noqa: SLF001
    assert proc is not None and proc.returncode is None
    session.kill_child()
    await asyncio.wait_for(task, timeout=5)
    assert proc.returncode is not None


def test_kill_child_sync_dispatch() -> None:
    """Test that kill child sync dispatch."""

    class Fake:
        def __init__(self) -> None:
            self.called = 0

        def kill_child(self) -> None:
            self.called += 1

    fake = Fake()
    kill_child_sync(fake)
    assert fake.called == 1
    kill_child_sync(object())

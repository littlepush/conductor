"""Test new session flag module."""

import asyncio
import sys
from pathlib import Path

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry
from baton.cli import build_parser
from mock_server import MockServer

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)
RUN_TIMEOUT = 60


def make_entry(name: str) -> ProviderEntry:
    """Make entry."""
    return ProviderEntry(
        name=name,
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / "new_flow.jsonl")],
    )


def parse_run(argv: list[str]):
    """Parse run."""
    return build_parser().parse_args(
        ["run", "--provider", "fake", "--session", "cs_1", "--workdir", "/tmp", *argv]
    )


def test_new_session_default_absent() -> None:
    """Test that new session default absent."""
    args = parse_run([])
    assert args.new_session is False


def test_new_session_flag_on() -> None:
    """Test that new session flag on."""
    args = parse_run(["--new-session=true"])
    assert args.new_session is True


def test_new_session_flag_explicit_false() -> None:
    """Test that new session flag explicit false."""
    args = parse_run(["--new-session=false"])
    assert args.new_session is False


def test_new_session_flag_invalid_value_rejected() -> None:
    """Test that new session flag invalid value rejected."""
    with pytest.raises(SystemExit):
        parse_run(["--new-session=yes-please"])


@pytest.mark.asyncio
async def test_new_session_ignores_binding_and_starts_fresh(monkeypatch) -> None:
    """Test that new session ignores binding and starts fresh."""
    server = MockServer()
    await server.start()
    try:
        entry = make_entry("fake_a")

        monkeypatch.setitem(CATALOG, entry.name, entry)
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_1", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        assert server.bindings[("cs_1", "fake_a")] == "sess_fake_1"

        server.reset_events()
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_1", WORKDIR, server.http_url, new_session=True),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        started = [e for e in server.events if e.get("event") == "session_started"]
        assert started[-1]["data"]["resumed"] == "new"

        assert server.bindings[("cs_1", "fake_a")] == "sess_fake_1"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_normal_run_still_resumes_stored_binding(monkeypatch) -> None:
    """Test that normal run still resumes stored binding."""
    server = MockServer()
    await server.start()
    try:
        entry = make_entry("fake_a")
        monkeypatch.setitem(CATALOG, entry.name, entry)
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_1", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        server.reset_events()
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_1", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        started = [e for e in server.events if e.get("event") == "session_started"]
        assert started[-1]["data"]["resumed"] == "resume"
    finally:
        await server.stop()

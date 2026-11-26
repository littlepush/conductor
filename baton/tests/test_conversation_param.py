"""Test conversation param module."""

import asyncio
import sys
from pathlib import Path

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry
from baton.cli import build_parser
from baton.upstream.http import BindingClient, binding_path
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


def test_conversation_default_absent() -> None:
    """Test that conversation default absent."""
    args = parse_run([])
    assert args.conversation is None


def test_conversation_explicit_value_and_main() -> None:
    """Test that conversation explicit value and main."""
    assert parse_run(["--conversation", "step_archer"]).conversation == "step_archer"
    assert parse_run(["--conversation", "main"]).conversation == "main"


@pytest.mark.parametrize(
    "argv",
    [
        ["--conversation", "step_archer", "--conversation", "step_cody"],
        ["--conversation", "Step"],
        ["--conversation", "1step"],
        ["--conversation", ""],
        ["--conversation", "a" * 33],
        ["--conversation", "a-b"],
    ],
)
def test_conversation_rejected(argv: list[str]) -> None:
    """Test that conversation rejected."""
    with pytest.raises(SystemExit) as exc_info:
        parse_run(argv)
    assert exc_info.value.code == 2


def test_binding_path_main_is_legacy() -> None:
    """Test that binding path main is legacy."""
    assert binding_path("cs_1", "fake") == "/sessions/cs_1/providers/fake/binding"
    assert binding_path("cs_1", "fake", "main") == "/sessions/cs_1/providers/fake/binding"


def test_binding_path_slot_form() -> None:
    """Test that binding path slot form."""
    assert (
        binding_path("cs_1", "fake", "step_archer")
        == "/sessions/cs_1/providers/fake/conversations/step_archer/binding"
    )


@pytest.mark.asyncio
async def test_binding_client_slot_roundtrip() -> None:
    """Test that binding client slot roundtrip."""
    server = MockServer()
    await server.start()
    try:
        client = BindingClient(server.http_url)
        assert await client.get("cs_1", "fake", "step_archer") is None
        assert await client.put("cs_1", "fake", "sess_a", "step_archer") is True
        assert await client.get("cs_1", "fake", "step_archer") == "sess_a"

        assert await client.get("cs_1", "fake") is None
        assert await client.get("cs_1", "fake", "step_cody") is None
        assert server.slot_bindings[("cs_1", "fake", "step_archer")] == "sess_a"
        assert server.bindings == {}
    finally:
        await server.stop()


async def run_once(
    server: MockServer, entry: ProviderEntry, session_id: str, monkeypatch, conversation=None
) -> int:
    """Run once."""
    monkeypatch.setitem(CATALOG, entry.name, entry)
    return await asyncio.wait_for(
        app_module.run_main(
            entry.name, session_id, WORKDIR, server.http_url, conversation_cli=conversation
        ),
        timeout=RUN_TIMEOUT,
    )


@pytest.mark.asyncio
async def test_run_main_with_conversation_uses_slot_binding(monkeypatch) -> None:
    """Test that run main with conversation uses slot binding."""
    server = MockServer()
    await server.start()
    try:
        entry = make_entry("fake_a")
        code = await run_once(server, entry, "cs_1", monkeypatch, "step_archer")
        assert code == 0

        assert server.slot_bindings[("cs_1", "fake_a", "step_archer")] == "sess_fake_1"
        assert server.bindings == {}

        code = await run_once(server, entry, "cs_1", monkeypatch, "step_archer")
        assert code == 0
        started = [e for e in server.events if e.get("event") == "session_started"]
        assert started[-1]["data"]["resumed"] == "resume"

        server.reset_events()
        code = await run_once(server, entry, "cs_1", monkeypatch, "step_cody")
        assert code == 0
        started = [e for e in server.events if e.get("event") == "session_started"]
        assert started[-1]["data"]["resumed"] == "new"
        assert server.slot_bindings[("cs_1", "fake_a", "step_cody")] == "sess_fake_1"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_run_main_without_conversation_uses_legacy_path(monkeypatch) -> None:
    """Test that run main without conversation uses legacy path."""
    server = MockServer()
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a"), "cs_1", monkeypatch)
        assert code == 0
        assert server.bindings[("cs_1", "fake_a")] == "sess_fake_1"
        assert server.slot_bindings == {}
    finally:
        await server.stop()

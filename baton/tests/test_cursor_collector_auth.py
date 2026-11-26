"""Test cursor collector auth module."""

import asyncio
import sys
from pathlib import Path

import pytest

from baton.catalog import ProviderEntry
from baton.metadata.acp_collector import AcpMetadataCollector
from baton.metadata.collector import MetadataCollectError

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"


def _entry(scenario: str, auth_method: str | None) -> ProviderEntry:
    return ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        auth_method=auth_method,
    )


def test_declared_auth_method_sends_authenticate(tmp_path: Path) -> None:
    """Test that declared auth method sends authenticate."""
    (SCENARIOS / "auth_ok.jsonl").write_text(
        '{"op":"auth", "method_id":"cursor_login"}\n'
        '{"op":"config_options", "options":[{"id":"mode", "name":"Mode", '
        '"category":"mode", "type":"select", "currentValue":"agent", '
        '"options":[{"value":"agent", "name":"Agent"}]}]}\n',
        encoding="utf-8",
    )
    try:
        collector = AcpMetadataCollector(_entry("auth_ok.jsonl", "cursor_login"))
        result = asyncio.run(collector.collect(str(tmp_path)))
        assert [a.id for a in result.agents] == ["agent"]
    finally:
        (SCENARIOS / "auth_ok.jsonl").unlink()


def test_undeclared_auth_method_never_authenticates(tmp_path: Path) -> None:
    """Test that undeclared auth method never authenticates."""
    (SCENARIOS / "auth_none.jsonl").write_text(
        '{"op":"config_options", "options":[{"id":"mode", "name":"Mode", '
        '"category":"mode", "type":"select", "currentValue":"agent", '
        '"options":[{"value":"agent", "name":"Agent"}]}]}\n',
        encoding="utf-8",
    )
    try:
        collector = AcpMetadataCollector(_entry("auth_none.jsonl", None))
        result = asyncio.run(collector.collect(str(tmp_path)))
        assert [a.id for a in result.agents] == ["agent"]
    finally:
        (SCENARIOS / "auth_none.jsonl").unlink()


def test_declared_auth_rejected_fails_collection(tmp_path: Path) -> None:
    """Test that declared auth rejected fails collection."""
    (SCENARIOS / "auth_reject.jsonl").write_text(
        '{"op":"config_options", "options":[]}\n', encoding="utf-8"
    )
    try:
        collector = AcpMetadataCollector(_entry("auth_reject.jsonl", "cursor_login"))
        with pytest.raises(MetadataCollectError, match="authenticate"):
            asyncio.run(collector.collect(str(tmp_path)))
    finally:
        (SCENARIOS / "auth_reject.jsonl").unlink()


def test_cursor_entry_declares_acp_collect_args() -> None:
    """Test that cursor entry declares acp collect args."""
    from baton.catalog import CATALOG

    assert CATALOG["cursor"].metadata_acp_args == ("acp",)
    assert CATALOG["opencode"].metadata_acp_args is None
    assert CATALOG["kimi"].metadata_acp_args is None

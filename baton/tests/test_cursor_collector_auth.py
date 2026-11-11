"""ACP 主通道的声明式 authenticate 注入测试（cursor 接入引入的机制）。

三条行为契约：
1. 条目声明 auth_method → initialize 之后、session/new 之前发 authenticate；
2. 条目未声明（opencode / kimi 形态）→ 不发 authenticate，既有行为零扰动；
3. 声明了但 agent 拒绝（未登录 / 方法不存在）→ 采集失败（主通道错误语义）。
"""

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
    """声明 auth_method → authenticate 成功后照常采集。"""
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
    """未声明 auth_method（opencode / kimi 形态）→ 不发 authenticate。

    脚本未声明 auth：fake agent 对 authenticate 回方法不存在——如果采集器
    错误地发了请求，采集会失败；通过即证明未发（kimi 也声明 authMethods，
    但按应答自动注入会扰动它，注入必须只看条目声明）。
    """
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
    """声明 auth_method 但 agent 不认识（未登录形态）→ 主通道采集失败。"""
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
    """cursor 条目声明 metadata_acp_args=("acp",)：采集通道走 ACP 子命令。

    cursor 的条目 args 是 run 通道（print stream-json）的参数——不声明的话
    采集器会把 print 参数错发（进程等 stdin 永远不应答，采集超时）。
    opencode / kimi 未声明（None），采集器维持既有行为（用 args=["acp"]）。
    """
    from baton.catalog import CATALOG

    assert CATALOG["cursor"].metadata_acp_args == ("acp",)
    assert CATALOG["opencode"].metadata_acp_args is None
    assert CATALOG["kimi"].metadata_acp_args is None

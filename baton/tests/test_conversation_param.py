"""--conversation 对话槽位（设计 §4.7，C2）测试。

覆盖（§10 C2 验证行）：
- CLI 参数矩阵：缺省不传（None）/ 显式合法值 / 显式 main / 重复传值被拒 /
  非法值被拒（大写、前导数字、空串、超长、非法字符）；
- binding 路径：main 走既有冻结路径（逐字不变），其余槽位走带槽位形态；
- BindingClient 槽位往返：槽位 PUT/GET 三元组读写、与主槽互不串；
- run_main 全链路：带 --conversation 走槽位路径读写（旧路径不动）；
  缺省不传走旧路径（回归）。
"""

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
    """以 fake_agent 构建 catalog 条目（run_main 经 CATALOG 解析）。"""
    return ProviderEntry(
        name=name,
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / "new_flow.jsonl")],
    )


def parse_run(argv: list[str]):
    """解析 run 子命令 argv（非法时 argparse 退出码 2）。"""
    return build_parser().parse_args(
        ["run", "--provider", "fake", "--session", "cs_1", "--workdir", "/tmp", *argv]
    )


# ---- CLI 参数矩阵 ----


def test_conversation_default_absent() -> None:
    """缺省不传：args.conversation 为 None（行为与旧版逐字一致）。"""
    args = parse_run([])
    assert args.conversation is None


def test_conversation_explicit_value_and_main() -> None:
    """显式传值合法；显式 main 也合法（等价主槽）。"""
    assert parse_run(["--conversation", "step_archer"]).conversation == "step_archer"
    assert parse_run(["--conversation", "main"]).conversation == "main"


@pytest.mark.parametrize(
    "argv",
    [
        ["--conversation", "step_archer", "--conversation", "step_cody"],  # 重复传值
        ["--conversation", "Step"],  # 大写
        ["--conversation", "1step"],  # 前导数字
        ["--conversation", ""],  # 空串
        ["--conversation", "a" * 33],  # 超长
        ["--conversation", "a-b"],  # 非法字符
    ],
)
def test_conversation_rejected(argv: list[str]) -> None:
    """重复传值与非法值：argparse 用法错误，退出码 2。"""
    with pytest.raises(SystemExit) as exc_info:
        parse_run(argv)
    assert exc_info.value.code == 2


# ---- binding 路径 ----


def test_binding_path_main_is_legacy() -> None:
    """main 走既有无槽位路径（协议冻结，逐字不变）。"""
    assert binding_path("cs_1", "fake") == "/sessions/cs_1/providers/fake/binding"
    assert binding_path("cs_1", "fake", "main") == "/sessions/cs_1/providers/fake/binding"


def test_binding_path_slot_form() -> None:
    """其余槽位走带槽位形态。"""
    assert (
        binding_path("cs_1", "fake", "step_archer")
        == "/sessions/cs_1/providers/fake/conversations/step_archer/binding"
    )


@pytest.mark.asyncio
async def test_binding_client_slot_roundtrip() -> None:
    """槽位往返：PUT/GET 三元组读写；与主槽及其它槽位互不串。"""
    server = MockServer()
    await server.start()
    try:
        client = BindingClient(server.http_url)
        assert await client.get("cs_1", "fake", "step_archer") is None
        assert await client.put("cs_1", "fake", "sess_a", "step_archer") is True
        assert await client.get("cs_1", "fake", "step_archer") == "sess_a"
        # 三元组隔离：主槽与其它槽位查无
        assert await client.get("cs_1", "fake") is None
        assert await client.get("cs_1", "fake", "step_cody") is None
        assert server.slot_bindings[("cs_1", "fake", "step_archer")] == "sess_a"
        assert server.bindings == {}
    finally:
        await server.stop()


# ---- run_main 全链路 ----


async def run_once(
    server: MockServer, entry: ProviderEntry, session_id: str, monkeypatch, conversation=None
) -> int:
    """跑一次 run_main（带超时保护）。"""
    monkeypatch.setitem(CATALOG, entry.name, entry)
    return await asyncio.wait_for(
        app_module.run_main(
            entry.name, session_id, WORKDIR, server.http_url, conversation_cli=conversation
        ),
        timeout=RUN_TIMEOUT,
    )


@pytest.mark.asyncio
async def test_run_main_with_conversation_uses_slot_binding(monkeypatch) -> None:
    """带 --conversation：binding 读写走槽位路径，旧路径不动；同槽位跨 turn 续接。"""
    server = MockServer()
    await server.start()
    try:
        entry = make_entry("fake_a")
        code = await run_once(server, entry, "cs_1", monkeypatch, "step_archer")
        assert code == 0
        # 写回落在槽位三元组上；主槽（旧路径）没有任何写入
        assert server.slot_bindings[("cs_1", "fake_a", "step_archer")] == "sess_fake_1"
        assert server.bindings == {}
        # 同槽位第二次执行：命中 → resume（会话续接）
        code = await run_once(server, entry, "cs_1", monkeypatch, "step_archer")
        assert code == 0
        started = [e for e in server.events if e.get("event") == "session_started"]
        assert started[-1]["data"]["resumed"] == "resume"
        # 不同槽位查无 → new（键含槽位）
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
    """缺省不传 --conversation：binding 读写走旧路径（回归，行为逐字不变）。"""
    server = MockServer()
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a"), "cs_1", monkeypatch)
        assert code == 0
        assert server.bindings[("cs_1", "fake_a")] == "sess_fake_1"
        assert server.slot_bindings == {}
    finally:
        await server.stop()

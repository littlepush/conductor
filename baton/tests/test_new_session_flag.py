"""--new-session（启动失败后新建 native 会话的备用尝试，Issue #289）测试。

覆盖：
- CLI 参数矩阵：缺省不传（False）/ 显式 --new-session（True）/ 显式
  --new-session=false（False）/ 非法值被拒；
- run_main 全链路：带 --new-session 时跳过 binding 查询、恒按 miss 新建
  （resumed=new），新 id 走既有写回路径覆盖旧值；
- 回归：不带该参数的普通运行仍恢复已存 binding（resumed=resume）。
"""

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


def test_new_session_default_absent() -> None:
    """缺省不传：args.new_session 为 False（普通运行行为与旧版逐字一致）。"""
    args = parse_run([])
    assert args.new_session is False


def test_new_session_flag_on() -> None:
    """显式传 --new-session=true：为 True（与 --decline-mode-switch 同一套形态）。"""
    args = parse_run(["--new-session=true"])
    assert args.new_session is True


def test_new_session_flag_explicit_false() -> None:
    """显式传 --new-session=false：为 False。"""
    args = parse_run(["--new-session=false"])
    assert args.new_session is False


def test_new_session_flag_invalid_value_rejected() -> None:
    """非法值被拒（与 --decline-mode-switch 同一套 _bool_value 校验）。"""
    with pytest.raises(SystemExit):
        parse_run(["--new-session=yes-please"])


# ---- run_main 全链路 ----


@pytest.mark.asyncio
async def test_new_session_ignores_binding_and_starts_fresh(monkeypatch) -> None:
    """带 --new-session：已存 binding 被忽略，按 miss 新建（resumed=new）。"""
    server = MockServer()
    await server.start()
    try:
        entry = make_entry("fake_a")
        # 第一次运行：走旧路径建立 binding sess_fake_1
        monkeypatch.setitem(CATALOG, entry.name, entry)
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_1", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        assert server.bindings[("cs_1", "fake_a")] == "sess_fake_1"
        # 第二次运行带 --new-session：不恢复，按新建走
        server.reset_events()
        code = await asyncio.wait_for(
            app_module.run_main(
                entry.name, "cs_1", WORKDIR, server.http_url, new_session=True
            ),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        started = [e for e in server.events if e.get("event") == "session_started"]
        assert started[-1]["data"]["resumed"] == "new"
        # 新 id 经 resumed=="new" 的既有路径写回，binding 落回同键
        assert server.bindings[("cs_1", "fake_a")] == "sess_fake_1"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_normal_run_still_resumes_stored_binding(monkeypatch) -> None:
    """回归：不带 --new-session 的普通运行仍恢复已存 binding（行为不变）。"""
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

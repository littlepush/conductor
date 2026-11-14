"""P5 加固演练（§6）：四类故障注入 + 父进程死亡检测 + SIGTERM + doctor + 日志轮转。

四类故障（§9 验收）：
1. agent 崩溃 → error + turn_finished(error)，退出码 4；
2. baton 被杀后新 turn 接续（server 退出码对账 → 重派新 turn，binding 接续）；
3. WS 断线重连重发且无重复落库（P2 已覆盖全链路，此处引用不重复）；
4. 暂存超限放弃 turn（退出码对账生效，buffer_overflow 上报）。
另：父进程死亡检测（杀 server → baton 随即退出）；
5. 确认应答流动时长 turn 不触顶（暂存只保留未确认帧，真实故障回归）。
"""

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
    """构建 fake agent 的 catalog 条目。"""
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


# ---- 演练 1：agent 崩溃 ----


@pytest.mark.asyncio
async def test_drill_agent_crash(monkeypatch) -> None:
    """agent 崩溃：error + turn_finished(error)，server 侧 turn 不悬空，退出码 4。"""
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
        assert any("退出" in e["data"]["message"] or "exit" in e["data"]["message"] for e in errors)
        finished = events_of(server, "turn_finished")
        assert len(finished) == 1
        assert finished[0]["data"]["stop_reason"] == "error"
    finally:
        await server.stop()


# ---- 演练 2：baton 被杀后新 turn 接续 ----


@pytest.mark.asyncio
async def test_drill_baton_killed_then_new_turn_resumes(monkeypatch) -> None:
    """baton 被杀建模：turn 1 完成但 turn_finished 未达 server（连接停滞）→
    server 按 §2.11 对账标记不完整并释放映射 → 新 turn（新 instance）attach 放行、
    binding 命中 resume 接续上下文。"""
    monkeypatch.setattr("baton.upstream.ws.CLOSE_TIMEOUT", 0.1)
    server = MockServer(hang_after_events=2, shutdown_timeout=0.1)
    await server.start()
    try:
        entry = make_entry("fake_a", "new_flow.jsonl")
        monkeypatch.setitem(CATALOG, entry.name, entry)

        # 第一 turn：正常走完（baton 认为成功，退出码 0），但 server 缺 turn_finished
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_drill2", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0  # §2.11：退出码 0 但未收到 turn_finished → 标记「结果未知 / 不完整」
        assert server.event_types().count("turn_finished") == 0
        assert server.bindings[("cs_drill2", "fake_a")] == "sess_fake_1"

        # 新 turn（新 baton 进程 → 新 instance）：对账后映射已释放，attach 放行；
        # binding 命中 → resume 接续上下文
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


# ---- 演练 4：暂存超限放弃（退出码对账） ----


@pytest.mark.asyncio
async def test_drill_buffer_overflow_aborts_turn(monkeypatch) -> None:
    """暂存超上限：放弃本 turn（buffer_overflow 上报 + 退出码 4）。"""
    monkeypatch.setattr("baton.upstream.buffer.DEFAULT_BUFFER_CAP", 3)
    server = MockServer()
    await server.start()
    try:
        entry = make_entry("fake_a", "new_flow.jsonl")  # 产出事件数 > 3
        monkeypatch.setitem(CATALOG, entry.name, entry)
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_drill4", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 4
        errors = events_of(server, "error")
        assert any(e["data"]["code"] == "buffer_overflow" for e in errors)
        # turn_finished 必达（尽力直报的合成收尾）
        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


# ---- 演练 5：确认应答流动时长 turn 不触顶（2026-11-04 真实故障回归） ----


@pytest.mark.asyncio
async def test_drill_long_turn_survives_with_acks(monkeypatch) -> None:
    """确认应答正常流动时，事件数远超暂存上限的 turn 正常完成。

    2026-11-04 真实故障：46 分钟长 turn 累计 9999 帧触及上限 10000，baton
    主动放弃（退出码 4）。引入确认应答后暂存只保留未确认帧，本演练把上限
    缩容到 8、场景产出 20+ 帧，验证确认流动下不再触顶放弃。
    """
    monkeypatch.setattr("baton.upstream.buffer.DEFAULT_BUFFER_CAP", 8)
    server = MockServer(ack_after_persist=True)
    await server.start()
    try:
        entry = make_entry("fake_noisy", "acp_noisy_flow.jsonl")  # 产出事件数 > 8
        monkeypatch.setitem(CATALOG, entry.name, entry)
        code = await asyncio.wait_for(
            app_module.run_main(entry.name, "cs_drill5", WORKDIR, server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        assert len(server.events) > 8  # 事件数确实越过了缩容后的上限
        assert server.event_types().count("turn_finished") == 1
        assert len(server.ack_commands) > 0  # 确认应答确实下发过
    finally:
        await server.stop()


# ---- 父进程死亡检测 ----


@pytest.mark.asyncio
async def test_watch_parent_die_triggers_on_ppid_change() -> None:
    """getppid 变化（被收养）→ on_death 触发。"""
    fired = asyncio.Event()
    calls: list[int] = []
    ppid_sequence = iter([100, 100, 1])  # 第三次轮询变为 1（被 init 收养）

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
    """父进程健在（ppid 不变）→ 不触发。"""
    fired = asyncio.Event()

    async def run():
        await watch_parent_die(fired.set, interval=0.01, initial_ppid=4242, get_ppid=lambda: 4242)

    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(run(), timeout=0.15)  # 预期：永不触发
    assert not fired.is_set()


def test_set_pdeathsig_best_effort() -> None:
    """prctl 注册尽力而为：返回 bool 且不崩溃（非 Linux 返回 False）。"""
    result = set_pdeathsig()
    assert isinstance(result, bool)


@pytest.mark.asyncio
async def test_drill_parent_death_process_level(monkeypatch, tmp_path: Path) -> None:
    """进程级父死演练：中间父进程 spawn 真实 `baton run` 子进程 →
    SIGKILL 中间父 → baton 被收养 → 轮询检测触发 → baton 随即退出（退出码 4），无孤儿。"""
    server = MockServer()
    await server.start()
    try:
        monkeypatch.setenv("BATON_HOME", str(tmp_path))

        # provider=opencode 经 baton 的本地覆盖指向仓库自带的脚本化 fake agent：
        # 真实 opencode 只在 mac 开发机的 PATH 里有（CI 的 Linux 容器没有），
        # 那是平台专有假设；baton 的本地覆盖机制（HOME/.config/baton/baton.toml
        # 的 command 覆盖）本来就是给「PATH 里没有该命令」的场景用的，这里正是。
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

        # 中间父进程：spawn 真实 `baton run`（provider=opencode，配置覆盖到 fake agent）
        # 作为自己的子进程，打印其 pid，然后挂着
        intermediate_code = (
            "import subprocess, sys, time\n"
            f"p = subprocess.Popen([{sys.executable!r}, '-m', 'baton', 'run',"
            f" '--provider', 'opencode', '--session', 'cs_drill6',"
            f" '--workdir', {WORKDIR!r}, '--server-url', {server.http_url!r}])\n"
            "print(p.pid, flush=True)\n"
            "time.sleep(120)\n"
        )
        # HOME 指向上面的假 home，子进程里的 baton 读的就是我们写的覆盖配置，
        # 不会碰测试机上的真实用户配置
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
            # 等 turn 进入执行态（server 收到 turn_started）
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 20
            while not events_of(server, "turn_started"):
                assert loop.time() < deadline, "等 turn_started 超时"
                await asyncio.sleep(0.05)

            # 杀中间父：baton 被收养 → 父死检测触发
            intermediate.kill()
            await intermediate.wait()

            # baton 随即退出（轮询间隔 1s + 余量），无孤儿
            deadline = loop.time() + 10
            while True:
                try:
                    os.kill(baton_pid, 0)
                except ProcessLookupError:
                    break  # 已退出，无孤儿
                assert loop.time() < deadline, "baton 未随父退出"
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


# ---- SIGTERM 优雅路径 ----


@pytest.mark.asyncio
async def test_drill_sigterm_graceful_cancel(monkeypatch) -> None:
    """SIGTERM → 优雅取消：turn_finished(cancelled) → 退出码 0（§2.11/§2.12）。"""
    server = MockServer(cancel_on_event="message_chunk")
    await server.start()
    try:
        entry = make_entry("fake_sig", "hang_until_cancel.jsonl")
        monkeypatch.setitem(CATALOG, entry.name, entry)
        # run_main 内部对运行中 loop 注册 SIGTERM handler；
        # 向自己发 SIGTERM 模拟 server 发出的信号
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
    """日志目录可写 + server 可达 + provider 已安装 → 退出码 0。"""
    import asyncio
    import threading

    from mock_server import MockServer

    server = MockServer()
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    # mock server 活在常驻线程的 loop 上（doctor 的同步 HTTP 探针不阻塞它）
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
    """server 已配置但不可达 → 退出码 1。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    monkeypatch.setenv("BATON_SERVER_URL", "http://127.0.0.1:1")  # 不可达端口
    args = argparse.Namespace(server_url=None)
    code = app_module.doctor_entry(args)
    output = capsys.readouterr().out
    assert code == 1
    assert "FAIL" in output


def test_doctor_server_unconfigured_is_skip(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """server 未配置 → 跳过（非故障）。"""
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
    """doctor 逐 provider 输出可执行文件的命中层与绝对路径。

    问题要在部署检查阶段就能看见（设计决定 D-7），不能等到 turn 失败。
    """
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
    """可执行文件找不到时：doctor 把修复办法一并列出来。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    monkeypatch.delenv("BATON_SERVER_URL", raising=False)
    resolution = BinaryResolution(
        attempts=(
            "本地覆盖：未配置",
            "环境变量 BATON_PROVIDER_BIN_DEMO：未设置",
            "PATH 查找：PATH 里找不到 demo-bin",
        )
    )
    monkeypatch.setattr(
        app_module,
        "probe_install",
        lambda entry: InstallProbe(ok=False, detail="找不到命令 `demo-bin`", binary=resolution),
    )
    args = argparse.Namespace(server_url=None)
    code = app_module.doctor_entry(args)
    output = capsys.readouterr().out
    assert code == 0  # 没装某个 provider 不算硬故障
    assert "executable not found" in output
    assert "how to fix" in output
    # 零配置语义引导（Issue #174）：内置候选未命中 → 多半没安装或装在自定义目录
    assert "builtin candidate" in output
    assert "custom" in output


# ---- 日志轮转 ----


def test_logging_rotation_file_created(monkeypatch, tmp_path: Path) -> None:
    """configure_logging 在 BATON_HOME/logs 下建轮转日志文件并写入。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    from baton import logging_setup

    path = logging_setup.configure_logging()
    assert path == tmp_path / "baton" / "logs" / "baton.log"
    logging.getLogger("baton.test").info("轮转日志写入测试")
    for handler in logging.getLogger("baton").handlers:
        handler.flush()
    assert path.exists()
    assert "轮转日志写入测试" in path.read_text(encoding="utf-8")


# ---- 审阅修复断言：父死路径的同步清理确实终止 agent（不留孤儿） ----


@pytest.mark.asyncio
async def test_acp_session_kill_child_terminates_agent(tmp_path: Path) -> None:
    """AcpSession.kill_child（同步）→ agent 进程确实退出（pidfile 捕获断言）。"""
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
        assert asyncio.get_running_loop().time() < deadline, "等 agent 写 pidfile 超时"
        await asyncio.sleep(0.02)
    agent_pid = int(pidfile.read_text())

    session.kill_child()  # 同步路径（父死回调所用）：无事件循环也可执行
    deadline = asyncio.get_running_loop().time() + 5
    while True:
        try:
            os.kill(agent_pid, 0)
        except ProcessLookupError:
            break  # agent 已退出，无孤儿
        assert asyncio.get_running_loop().time() < deadline, "agent 未被同步终止"
        await asyncio.sleep(0.05)
    await session.close()


@pytest.mark.asyncio
async def test_exec_session_kill_child_terminates_process() -> None:
    """ExecSession.kill_child（同步）→ exec 子进程退出。"""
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
    """base.kill_child_sync 按鸭子类型调用会话的同步 kill_child；缺失则跳过。"""

    class Fake:
        def __init__(self) -> None:
            self.called = 0

        def kill_child(self) -> None:
            self.called += 1

    fake = Fake()
    kill_child_sync(fake)
    assert fake.called == 1
    kill_child_sync(object())  # 无 kill_child 属性：静默跳过

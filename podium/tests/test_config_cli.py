"""S0 验证用例（设计文档 §10 S0 行）。

覆盖：参数/环境变量/默认值优先级矩阵、home 推导与目录创建、
无凭证启动日志警告、health 返回版本与 protocol、SIGTERM 优雅退出、
访问日志格式断言（`?token=` 不落日志）、启动信息人类可读（无裸 JSON）。

运行：uv run pytest podium/tests/test_config_cli.py
"""

from __future__ import annotations

import json
import logging
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import aiohttp
import aiosqlite
import pytest
from aiohttp import web

import podium
from podium.config import load_config
from podium.db import SCHEMA_VERSION, read_schema_version
from podium.logging_setup import AccessLogger, configure_logging
from podium.server import create_app

PODIUM_ENV_VARS = (
    "PODIUM_HOME",
    "PODIUM_HOST",
    "PODIUM_PORT",
    "PODIUM_AUTH_USER",
    "PODIUM_AUTH_PASSWORD",
    "PODIUM_API_TOKEN",
    "PODIUM_BATON_EXEC",
)


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """隔离环境：清掉全部 PODIUM_* 变量，HOME 指向临时目录（不动真实用户数据）。"""
    for name in PODIUM_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return tmp_path


def _flush_log_handlers() -> None:
    """把日志 handler 的缓冲刷进文件（断言日志内容前调用）。"""
    for handler in logging.getLogger("podium").handlers:
        handler.flush()


def _free_port() -> int:
    """向系统要一个空闲端口（子进程测试用）。"""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@asynccontextmanager
async def running_server(config, *, baton_version: str | None = None) -> AsyncIterator[int]:
    """按生产路径在进程内起一个实例（同一套 AppRunner + AccessLogger），结束即收。

    返回实际监听端口（绑定 127.0.0.1 临时端口，避免与真实服务冲突）。
    """
    app = create_app(config, baton_version=baton_version)
    runner = web.AppRunner(
        app,
        access_log_class=AccessLogger,
        access_log=logging.getLogger("podium.access"),
        handle_signals=False,  # 测试进程不装信号处理器
    )
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    session = aiohttp.ClientSession()
    try:
        yield port
    finally:
        await session.close()
        await runner.cleanup()


# ---- config：参数 / 环境变量 / 默认值优先级矩阵 ----


def test_config_priority_matrix(clean_env, monkeypatch, tmp_path):
    """优先级：默认值 < 环境变量 < 命令行参数（设计文档 config.py 职责）。"""
    # 1) 全部取默认值
    config = load_config()
    assert config.host == "0.0.0.0"
    assert config.port == 4099
    assert config.home == tmp_path / "home" / ".conductor" / "podium"
    assert config.baton_exec == "baton"
    assert config.auth_user is None
    assert config.auth_password is None
    assert config.api_token is None
    assert config.has_auth() is False

    # 2) 环境变量覆盖默认值
    monkeypatch.setenv("PODIUM_HOST", "127.0.0.1")
    monkeypatch.setenv("PODIUM_PORT", "5000")
    monkeypatch.setenv("PODIUM_HOME", str(tmp_path / "env-home"))
    monkeypatch.setenv("PODIUM_AUTH_USER", "envuser")
    monkeypatch.setenv("PODIUM_AUTH_PASSWORD", "envpass")
    monkeypatch.setenv("PODIUM_API_TOKEN", "envtoken")
    monkeypatch.setenv("PODIUM_BATON_EXEC", "/opt/env-baton")
    config = load_config()
    assert config.host == "127.0.0.1"
    assert config.port == 5000
    assert config.home == tmp_path / "env-home"
    assert config.auth_user == "envuser"
    assert config.auth_password == "envpass"
    assert config.api_token == "envtoken"
    assert config.has_auth() is True
    assert config.baton_exec == "/opt/env-baton"

    # 3) 命令行参数覆盖环境变量
    config = load_config(
        cli_host="0.0.0.0",
        cli_port=6000,
        cli_home=str(tmp_path / "cli-home"),
        cli_auth_user="cliuser",
        cli_auth_password="clipass",
        cli_api_token="clitoken",
        cli_baton_exec="/opt/cli-baton",
    )
    assert config.host == "0.0.0.0"
    assert config.port == 6000
    assert config.home == tmp_path / "cli-home"
    assert config.auth_user == "cliuser"
    assert config.auth_password == "clipass"
    assert config.api_token == "clitoken"
    assert config.baton_exec == "/opt/cli-baton"


def test_config_home_expands_user(clean_env):
    """--home 支持 ~ 写法，按 HOME 环境变量展开。"""
    home = Path(os.environ["HOME"])
    config = load_config(cli_home="~/podium-data")
    assert config.home == home / "podium-data"


def test_config_port_env_invalid(clean_env, monkeypatch):
    """环境变量端口不合法时给出带变量名的报错（cli 层转人类可读退出）。"""
    monkeypatch.setenv("PODIUM_PORT", "not-a-number")
    with pytest.raises(ValueError, match="PODIUM_PORT"):
        load_config()


def test_config_empty_env_treated_as_unset(clean_env, monkeypatch):
    """环境变量为空串视为未设置，回落默认值。"""
    monkeypatch.setenv("PODIUM_HOST", "")
    monkeypatch.setenv("PODIUM_PORT", "")
    config = load_config()
    assert config.host == "0.0.0.0"
    assert config.port == 4099


# ---- config：home 推导与目录创建 ----


def test_ensure_dirs_creates_directories(clean_env, tmp_path):
    """ensure_dirs 建出数据目录与日志目录；db / 日志路径按约定推导。"""
    config = load_config(cli_home=str(tmp_path / "podium"))
    assert not config.home.exists()
    config.ensure_dirs()
    assert config.home.is_dir()
    assert config.log_dir.is_dir()
    assert config.db_path == tmp_path / "podium" / "podium.db"
    assert config.log_file == tmp_path / "podium" / "logs" / "podium.log"


# ---- server：health 与 schema 初始化 ----


@pytest.mark.asyncio
async def test_health_reports_version_and_protocol(clean_env, tmp_path):
    """health 返回 status / version / protocol；app 启动即完成 schema 初始化。"""
    config = load_config(cli_home=str(tmp_path / "podium"))
    configure_logging(config)
    async with (
        running_server(config, baton_version="1.2.3") as port,
        aiohttp.ClientSession() as session,
        session.get(f"http://127.0.0.1:{port}/api/health") as resp,
    ):
        assert resp.status == 200
        body: dict[str, Any] = await resp.json()
    assert body == {
        "status": "ok",
        "version": podium.__version__,
        "protocol": 1,
        "baton_version": "1.2.3",
    }
    # schema 初始化：库文件已建，meta 里记录 schema_version
    assert config.db_path.is_file()
    assert await read_schema_version(config.db_path) == SCHEMA_VERSION


@pytest.mark.asyncio
async def test_schema_init_is_idempotent(clean_env, tmp_path):
    """重复建表无害（IF NOT EXISTS），schema_version 只有一条。"""
    config = load_config(cli_home=str(tmp_path / "podium"))
    configure_logging(config)
    for _ in range(2):
        async with running_server(config):
            pass
    assert await read_schema_version(config.db_path) == SCHEMA_VERSION
    async with (
        aiosqlite.connect(config.db_path) as conn,
        conn.execute("SELECT COUNT(*) FROM meta") as cursor,
    ):
        count = (await cursor.fetchone())[0]
    assert count == 1


# ---- logging：无凭证警告 与 访问日志不含查询串 ----


@pytest.mark.asyncio
async def test_no_credentials_startup_warning(clean_env, tmp_path):
    """未配置任何凭证时启动日志有警告（设计文档 D5：放行 + 警告）。"""
    config = load_config(cli_home=str(tmp_path / "podium"))
    assert config.has_auth() is False
    configure_logging(config)
    async with running_server(config):
        pass
    _flush_log_handlers()
    content = config.log_file.read_text(encoding="utf-8")
    assert "未配置任何凭证" in content


@pytest.mark.asyncio
async def test_access_log_omits_query_string(clean_env, tmp_path):
    """访问日志只记路径：携带 ?token= 的请求，日志行不含 token。"""
    config = load_config(cli_home=str(tmp_path / "podium"))
    configure_logging(config)
    async with (
        running_server(config) as port,
        aiohttp.ClientSession() as session,
        session.get(
            f"http://127.0.0.1:{port}/api/health",
            params={"token": "supersecret-token"},
        ) as resp,
    ):
        assert resp.status == 200
    _flush_log_handlers()
    content = config.log_file.read_text(encoding="utf-8")
    assert "GET /api/health" in content
    assert "supersecret-token" not in content


# ---- cli：SIGTERM 优雅退出 + 启动信息人类可读 ----


def _wait_health(port: int, timeout: float = 15.0) -> dict[str, Any]:
    """轮询 /api/health 直到服务就绪（子进程测试用，不走 async 客户端）。"""
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/api/health"
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                return json.loads(resp.read())
        except OSError as exc:  # 服务未就绪时连接被拒
            last_error = exc
            time.sleep(0.1)
    raise AssertionError(f"podium 未在 {timeout}s 内就绪：{last_error}")


def test_sigterm_graceful_exit_and_startup_banner(clean_env, tmp_path):
    """SIGTERM 后优雅退出（退出码 0）；启动信息人类可读（无裸 JSON）。"""
    home = tmp_path / "podium"
    port = _free_port()
    env = dict(os.environ)
    for name in PODIUM_ENV_VARS:
        env.pop(name, None)
    env["HOME"] = str(tmp_path / "home")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "podium",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--home",
            str(home),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    try:
        body = _wait_health(port)
    except BaseException:
        proc.kill()
        proc.communicate()
        raise
    assert body["status"] == "ok"
    assert body["protocol"] == 1
    # 目录与日志文件按 --home 推导创建
    assert home.is_dir()
    assert (home / "logs" / "podium.log").is_file()

    proc.send_signal(signal.SIGTERM)
    output, _ = proc.communicate(timeout=15)
    assert proc.returncode == 0
    # 启动信息人类可读：版本 / 监听地址 / 关停提示，无裸 JSON 行
    assert "podium v" in output
    assert f"http://127.0.0.1:{port}" in output
    assert "已停止" in output
    assert not any(line.strip().startswith("{") for line in output.splitlines())
    # 无凭证警告落日志文件
    log_content = (home / "logs" / "podium.log").read_text(encoding="utf-8")
    assert "未配置任何凭证" in log_content


def test_cli_config_error_exit_code(clean_env, monkeypatch):
    """环境变量端口非法 → 人类可读报错 + 退出码 2。"""
    monkeypatch.setenv("PODIUM_PORT", "abc")
    from podium.cli import main

    assert main(["serve"]) == 2

"""podium 测试夹具与进程内起停工具（设计文档 §5.2 tests/conftest.py）。

- podium_config：隔离的临时 home 配置（清 PODIUM_* 环境变量、HOME 指向临时目录）；
- running_podium：按生产路径起进程内实例（AppRunner + 中间件 + turn_manager），
  绑定 127.0.0.1 临时端口，退出时走完整 app 收尾（含 baton 收尸与关库）；
- make_session：直接经 store 建会话行（S1 尚无 HTTP 创建接口）。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import pytest
from aiohttp import web

from podium.appkeys import KEY_BUS, KEY_STORE, KEY_TURN_MANAGER
from podium.config import Config, load_config
from podium.ids import new_session_id, now_ts
from podium.logging_setup import AccessLogger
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
def podium_config(tmp_path, monkeypatch) -> Config:
    """隔离环境 + 临时 home 的配置（各测试互不串数据）。"""
    for name in PODIUM_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return load_config(cli_home=str(tmp_path / "podium"))


@dataclass
class Podium:
    """进程内实例的句柄集合。"""

    app: web.Application
    port: int
    config: Config

    @property
    def store(self):
        return self.app[KEY_STORE]

    @property
    def turn_manager(self):
        return self.app[KEY_TURN_MANAGER]

    @property
    def bus(self):
        return self.app[KEY_BUS]

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


@asynccontextmanager
async def running_podium(
    config: Config, *, baton_version: str | None = "test", spawn_env: dict[str, str] | None = None
) -> AsyncIterator[Podium]:
    """按生产路径起进程内实例；结束即完整收尾（baton 收尸 + 关库）。"""
    app = create_app(config, baton_version=baton_version, spawn_env=spawn_env or {})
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
    # spawn 的 server-url 用实际绑定端口（与 serve() 同一规则）
    app[KEY_TURN_MANAGER].server_base_url = f"http://127.0.0.1:{port}"
    # 启动排空（与 serve() 同一位置语义：base_url 就绪后执行；空库时为空操作）
    await app[KEY_TURN_MANAGER].drain_startup_queues()
    try:
        yield Podium(app=app, port=port, config=config)
    finally:
        await runner.cleanup()


async def make_session(
    store,
    *,
    session_id: str | None = None,
    default_provider: str = "fake",
    default_workdir: str = "/tmp/nonexistent-workdir",
) -> str:
    """经 store 直接建一个会话（S1 无 HTTP 创建接口；返回 session_id）。"""
    sid = session_id or new_session_id()
    await store.insert_session(
        session_id=sid,
        title="测试会话",
        default_provider=default_provider,
        default_workdir=default_workdir,
        created_at=now_ts(),
    )
    return sid


async def wait_turn_terminal(store, turn_id: str, timeout: float = 15.0) -> dict:
    """轮询等待 turn 进入终态（受控 baton 退出与对账是异步任务，毫秒级窗口）。"""
    import asyncio

    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        row = await store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.05)
    raise AssertionError(f"turn {turn_id} 未在 {timeout}s 内进入终态")


async def find_turn_by_prompt(store, session_id: str, text: str):
    """按用户 prompt 原文（JSON 归一后）找 turn 行（无则 None；共享测试辅助）。"""
    import json as json_module

    wanted = json_module.dumps([{"type": "text", "text": text}], ensure_ascii=False)
    turns, _ = await store.list_turns(session_id, 50, 0)
    for row in turns:
        if row["prompt_json"] == wanted:
            return row
    return None


def make_event(
    event: str,
    *,
    event_id: str,
    ts: str | None = None,
    session_id: str = "cs_x",
    provider: str = "fake",
    instance: str = "baton@test/000001",
    **data: Any,
) -> dict:
    """构造符合协议 envelope 形态的事件帧（测试用）。"""
    return {
        "frame": "event",
        "protocol": 1,
        "event": event,
        "event_id": event_id,
        "ts": ts or now_ts(),
        "baton_instance": instance,
        "session_id": session_id,
        "provider": provider,
        "data": data,
    }

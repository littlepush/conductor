"""podium test fixtures and the in-process start/stop helpers (design doc §5.2 tests/conftest.py).

- podium_config: an isolated config with a temporary home (clears PODIUM_* env vars, points HOME at a temp dir, and
  pins sys.argv so the default baton sibling lookup stays deterministic);
- running_podium: starts an in-process instance along the production path (AppRunner + middleware + turn_manager),
  binds 127.0.0.1 on an ephemeral port, and runs the full app teardown on exit (including baton reaping and DB close);
- make_session: creates a session row directly through the store (S1 has no HTTP creation endpoint yet).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Any
from uuid import uuid4

import aiohttp
import pytest
from aiohttp import web

from podium.appkeys import KEY_BUS, KEY_STORE, KEY_TURN_MANAGER
from podium.config import Config, load_config
from podium.ids import new_session_id, now_ts
from podium.logging_setup import AccessLogger
from podium.server import create_app

# 测试钩子：提交等待宽限窗口缩短到 2s（formatter 提交缺失的场景不需要等满默认 10s；
# e2e 的 running_podium 会把真实 spawn 环境也带上这个值）。引擎在运行时读这个
# 变量（conductor/engine.py），所以放在 import 之后生效即可。
# 记下最终生效的值：podium_config 的前缀清理会把它一并清掉，之后按原值补回。
TEST_SUBMIT_GRACE_SECONDS = os.environ.setdefault("PODIUM_SUBMIT_GRACE_SECONDS", "2")


async def create_template_for_test(pod: object, body: dict) -> tuple[int, dict]:
    """Create a template through the public atomic save contract."""
    payload = {
        "request_id": str(uuid4()),
        "original_name": None,
        "original": None,
        "body": body,
        "canvas": None,
    }
    async with (
        aiohttp.ClientSession() as session,
        session.post(f"{pod.base_url}/api/templates/save", json=payload) as response,
    ):
        return response.status, await response.json()


async def update_template_for_test(pod: object, name: str, body: dict) -> tuple[int, dict]:
    """Update a template using the full content currently stored as the baseline."""
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{pod.base_url}/api/templates/{name}") as response:
            current = await response.json()
            if response.status != 200:
                return response.status, current
        payload = {
            "request_id": str(uuid4()),
            "original_name": name,
            "original": {"body": current["body"], "canvas": current.get("canvas")},
            "body": body,
            "canvas": current.get("canvas"),
        }
        async with session.post(f"{pod.base_url}/api/templates/save", json=payload) as response:
            return response.status, await response.json()


def podium_env_vars() -> list[str]:
    """收集当前环境里所有 PODIUM_ 开头的变量名（测试隔离用）。

    按前缀整体收集，不维护固定清单：podium 每新增一个环境变量配置项，固定清单
    都得记得同步，漏了就会把本机残留值漏进测试（GitLab Issue #93：stand 注入的
    PODIUM_WEBROOT 经进程继承进入 pytest，清单里没有这个变量，3 个 Web 静态
    用例在 Conductor 托管环境下必挂）。
    """
    return [name for name in os.environ if name.startswith("PODIUM_")]


@pytest.fixture(autouse=True)
def _relax_temp_workdir_guard(monkeypatch):
    """测试放宽 workdir 的临时目录守卫（GitLab Issue #40）。

    resolve_workdir 会拒绝系统临时目录下的工作目录；而测试的 tmp_path 本身就在
    系统临时目录里，按生产语义全部会被 400。这里把临时根清空，让用例按
    "稳定目录"语义跑。守卫自身的用例（test_workdir_guard.py）自行覆盖真实语义，
    不依赖本放宽。
    """
    from podium.api import serializers as api_serializers

    monkeypatch.setattr(api_serializers, "_temp_roots", lambda: [])


@pytest.fixture
def podium_config(tmp_path, monkeypatch) -> Config:
    """Config with an isolated environment and a temporary home (tests do not share data)."""
    # 按 PODIUM_ 前缀整体清理（见 podium_env_vars 的说明），不透传宿主环境的 podium 配置
    for name in podium_env_vars():
        monkeypatch.delenv(name, raising=False)
    # 前缀清理会把上面模块级 setdefault 的测试钩子一并清掉，按原值补回，
    # 保证子进程测试拿到的真实环境仍带缩短后的提交等待窗口
    monkeypatch.setenv("PODIUM_SUBMIT_GRACE_SECONDS", TEST_SUBMIT_GRACE_SECONDS)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    # Pin argv: the default baton lookup derives the sibling directory from sys.argv[0],
    # which under pytest points at the pytest binary — an unrelated directory the tests
    # must never probe.
    monkeypatch.setattr(sys, "argv", ["podium"])
    config = load_config(cli_home=str(tmp_path / "podium"))
    # provider 可用性探测循环关闭（Issue #178）：后台 spawn 会污染 metadata
    # 采集测试的 spawn 计数与缓存断言；monitor 行为由 test_provider_monitor 专测
    # metadata 巡检循环同理关闭（Issue #184）：预热 / 巡检会主动 spawn 采集；
    # request 通道（refresh=true 排队）保持可用，行为由 test_metadata_refresher 专测
    return replace(config, provider_monitor_enabled=False, metadata_refresher_enabled=False)


@dataclass
class Podium:
    """Handle bundle for the in-process instance."""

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
    """Start an in-process instance along the production path; exit runs the full teardown (baton reaping + DB close)."""
    env = {"PODIUM_SUBMIT_GRACE_SECONDS": "0.1", **(spawn_env or {})}
    app = create_app(config, baton_version=baton_version, spawn_env=env)
    runner = web.AppRunner(
        app,
        access_log_class=AccessLogger,
        access_log=logging.getLogger("podium.access"),
        handle_signals=False,  # the test process must not install signal handlers
    )
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    # the spawned server-url uses the actually bound port (same rule as serve())
    app[KEY_TURN_MANAGER].server_base_url = f"http://127.0.0.1:{port}"
    # startup drain (same positional semantics as serve(): run once base_url is ready; a no-op on an empty DB)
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
    """Create a session directly through the store (S1 has no HTTP creation endpoint; returns session_id)."""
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
    """Poll until the turn reaches a terminal state (controlled baton exit and reconciliation are async tasks with a millisecond window)."""
    import asyncio

    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        row = await store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.05)
    raise AssertionError(f"turn {turn_id} did not reach a terminal state within {timeout}s")


async def find_turn_by_prompt(store, session_id: str, text: str):
    """Find the turn row by the raw user prompt text (after JSON normalization; None when absent; shared test helper)."""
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
    """Build an event frame matching the protocol envelope shape (test helper)."""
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


async def recv_ws_frame(ws: aiohttp.ClientWebSocketResponse, timeout: float = 5.0) -> dict:
    """Receive one JSON frame from a client WS (test helper; raises on timeout)."""
    msg = await asyncio.wait_for(ws.receive(), timeout=timeout)
    assert msg.type == aiohttp.WSMsgType.TEXT, f"expected a text frame, got {msg.type}"
    return json.loads(msg.data)


async def open_server_scope_ws(
    pod,
) -> tuple[aiohttp.ClientWebSocketResponse, aiohttp.ClientSession]:
    """Open /ws/client, subscribe the server scope, and confirm the sub_ack (test helper).

    Returns (ws, session); the caller closes both. Used by the list-change
    notification frame tests (api.md §7).
    """
    session = aiohttp.ClientSession()
    ws = await session.ws_connect(f"ws://127.0.0.1:{pod.port}/ws/client")
    hello = await asyncio.wait_for(ws.receive(), timeout=5)
    assert json.loads(hello.data)["frame"] == "hello"
    await ws.send_str(json.dumps({"frame": "subscribe", "scope": "server"}))
    ack = await asyncio.wait_for(ws.receive(), timeout=5)
    assert json.loads(ack.data)["scope"] == {"server": True}
    return ws, session

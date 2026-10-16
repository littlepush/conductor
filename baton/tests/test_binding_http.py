"""binding HTTP 客户端测试：查询（命中 / 404）与写回（204 / 重试 / 最终失败）。"""

import pytest

from baton.upstream.http import BindingClient
from mock_server import MockServer


@pytest.mark.asyncio
async def test_get_miss_returns_none() -> None:
    """查无 binding（404）→ None。"""
    server = MockServer()
    await server.start()
    try:
        client = BindingClient(server.http_url)
        assert await client.get("cs_1", "opencode") is None
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_put_then_get_hit() -> None:
    """写回（204）后再查 → 命中且键含 provider。"""
    server = MockServer()
    await server.start()
    try:
        client = BindingClient(server.http_url)
        assert await client.put("cs_1", "opencode", "sess_a") is True
        assert await client.get("cs_1", "opencode") == "sess_a"
        # 键含 provider：另一 provider 查无
        assert await client.get("cs_1", "other") is None
        assert server.bindings[("cs_1", "opencode")] == "sess_a"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_put_retries_then_success() -> None:
    """写回失败后重试成功 → True（短退避重试语义）。"""
    server = MockServer(put_binding_status=[500, 500, 204])
    await server.start()
    try:
        client = BindingClient(server.http_url)
        assert await client.put("cs_1", "opencode", "sess_a") is True
        assert await client.get("cs_1", "opencode") == "sess_a"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_put_exhausted_retries_returns_false() -> None:
    """写回重试耗尽 → False（不抛异常，由调用方上报 binding_write_failed 继续 turn）。"""
    server = MockServer(put_binding_status=[500, 500, 500, 500])
    await server.start()
    try:
        client = BindingClient(server.http_url)
        assert await client.put("cs_1", "opencode", "sess_a") is False
    finally:
        await server.stop()

"""Test binding http module."""

import pytest

from baton.upstream.http import BindingClient
from mock_server import MockServer


@pytest.mark.asyncio
async def test_get_miss_returns_none() -> None:
    """Test that get miss returns none."""
    server = MockServer()
    await server.start()
    try:
        client = BindingClient(server.http_url)
        assert await client.get("cs_1", "opencode") is None
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_put_then_get_hit() -> None:
    """Test that put then get hit."""
    server = MockServer()
    await server.start()
    try:
        client = BindingClient(server.http_url)
        assert await client.put("cs_1", "opencode", "sess_a") is True
        assert await client.get("cs_1", "opencode") == "sess_a"

        assert await client.get("cs_1", "other") is None
        assert server.bindings[("cs_1", "opencode")] == "sess_a"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_put_retries_then_success() -> None:
    """Test that put retries then success."""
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
    """Test that put exhausted retries returns false."""
    server = MockServer(put_binding_status=[500, 500, 500, 500])
    await server.start()
    try:
        client = BindingClient(server.http_url)
        assert await client.put("cs_1", "opencode", "sess_a") is False
    finally:
        await server.stop()

"""Tests for the Podium Streamable HTTP MCP entry point and tool catalog."""

from __future__ import annotations

from dataclasses import replace

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from conftest import call_mcp_tool, running_podium
from podium.appkeys import KEY_CONFIG
from podium.auth import access_control
from podium.mcp_server import (
    MCP_PROTOCOL_VERSION,
    TOOL_HANDLERS,
    list_tools,
)

TOOL_NAMES = {
    "create_session",
    "delete_template",
    "get_session",
    "get_template",
    "get_turn",
    "list_messages",
    "list_sessions",
    "list_templates",
    "list_turns",
    "publish_turn",
    "save_template",
    "submit_human_input",
}
READ_ONLY_TOOLS = {
    "get_session",
    "get_template",
    "get_turn",
    "list_messages",
    "list_sessions",
    "list_templates",
    "list_turns",
}
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
    "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
}


class _PeerTransport:
    """Provide a transport peer address to a mocked aiohttp request."""

    def __init__(self, address: str) -> None:
        self.address = address

    def get_extra_info(self, name: str, default=None):  # noqa: ANN001
        if name == "peername":
            return (self.address, 54321)
        return default


def initialize_message(request_id: str | int = 1) -> dict[str, object]:
    """Build a valid MCP initialize request."""
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "initialize",
        "params": {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "podium-test", "version": "1.0"},
        },
    }


def test_tool_catalog_and_dispatch_table_are_fixed() -> None:
    tools = list_tools()
    names = [tool["name"] for tool in tools]

    assert len(tools) == 12
    assert names == sorted(TOOL_NAMES)
    assert set(TOOL_HANDLERS) == TOOL_NAMES
    assert all(tool["description"] for tool in tools)
    assert all(tool["inputSchema"]["$schema"].endswith("2020-12/schema") for tool in tools)
    assert all(tool["inputSchema"]["additionalProperties"] is False for tool in tools)

    annotations = {tool["name"]: tool["annotations"] for tool in tools}
    for name, annotation in annotations.items():
        assert annotation["readOnlyHint"] is (name in READ_ONLY_TOOLS)
        assert annotation["destructiveHint"] is (name == "delete_template")

    create_schema = next(tool["inputSchema"] for tool in tools if tool["name"] == "create_session")
    prompt_item = create_schema["properties"]["prompt"]["items"]
    text_schema = prompt_item["oneOf"][0]["properties"]["text"]
    assert text_schema == {"type": "string"}


def test_list_tools_returns_independent_values() -> None:
    first = list_tools()
    first[0]["name"] = "changed"
    assert list_tools()[0]["name"] == "create_session"


@pytest.mark.asyncio
async def test_mcp_without_credentials_is_loopback_only(podium_config) -> None:
    app = web.Application()
    app[KEY_CONFIG] = podium_config

    async def handler(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    remote_request = make_mocked_request(
        "POST",
        "/mcp",
        transport=_PeerTransport("10.1.2.3"),
        app=app,
    )
    response = await access_control(remote_request, handler)
    assert response.status == 403

    loopback_request = make_mocked_request(
        "POST",
        "/mcp",
        transport=_PeerTransport("127.0.0.1"),
        app=app,
    )
    response = await access_control(loopback_request, handler)
    assert response.status == 200


@pytest.mark.asyncio
async def test_initialize_ping_notification_and_list_tools(podium_config) -> None:
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        async with client.post(
            f"{pod.base_url}/mcp", headers=MCP_HEADERS, json=initialize_message("init-1")
        ) as response:
            assert response.status == 200
            initialized = await response.json()
        assert initialized["id"] == "init-1"
        assert initialized["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
        assert initialized["result"]["serverInfo"]["name"] == "podium"
        assert initialized["result"]["capabilities"] == {"tools": {}}

        notification = {
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
            "params": {},
        }
        async with client.post(
            f"{pod.base_url}/mcp", headers=MCP_HEADERS, json=notification
        ) as response:
            assert response.status == 202
            assert await response.read() == b""

        ping = {"jsonrpc": "2.0", "id": 2, "method": "ping"}
        async with client.post(f"{pod.base_url}/mcp", headers=MCP_HEADERS, json=ping) as response:
            assert response.status == 200
            assert await response.json() == {"jsonrpc": "2.0", "id": 2, "result": {}}

        tool_list = {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}
        async with client.post(
            f"{pod.base_url}/mcp", headers=MCP_HEADERS, json=tool_list
        ) as response:
            assert response.status == 200
            payload = await response.json()
        assert set(payload["result"]) == {"tools"}
        assert [tool["name"] for tool in payload["result"]["tools"]] == sorted(TOOL_NAMES)


@pytest.mark.asyncio
async def test_http_request_guards(podium_config) -> None:
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        async with client.get(f"{pod.base_url}/mcp") as response:
            assert response.status == 405
            assert response.headers["Allow"] == "POST"

        async with client.post(
            f"{pod.base_url}/mcp", headers={"Accept": MCP_HEADERS["Accept"]}, data="{}"
        ) as response:
            assert response.status == 415

        async with client.post(
            f"{pod.base_url}/mcp",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            data="{}",
        ) as response:
            assert response.status == 406

        async with client.post(
            f"{pod.base_url}/mcp?token=forbidden",
            headers=MCP_HEADERS,
            json=initialize_message(),
        ) as response:
            assert response.status == 400

        async with client.post(
            f"{pod.base_url}/mcp",
            headers={**MCP_HEADERS, "Origin": "https://example.invalid"},
            json=initialize_message(),
        ) as response:
            assert response.status == 403

        async with client.post(
            f"{pod.base_url}/mcp",
            headers={**MCP_HEADERS, "Origin": pod.base_url},
            json=initialize_message(),
        ) as response:
            assert response.status == 200

        async with client.post(
            f"{pod.base_url}/mcp",
            headers={**MCP_HEADERS, "Origin": f"{pod.base_url}/"},
            json=initialize_message(),
        ) as response:
            assert response.status == 403


@pytest.mark.asyncio
async def test_configured_credentials_are_required(podium_config) -> None:
    config = replace(
        podium_config,
        auth_user="reader",
        auth_password="secret",
        api_token="api-secret",
    )
    async with running_podium(config) as pod, aiohttp.ClientSession() as client:
        async with client.post(
            f"{pod.base_url}/mcp", headers=MCP_HEADERS, json=initialize_message()
        ) as response:
            assert response.status == 401

        async with client.post(
            f"{pod.base_url}/mcp",
            headers={**MCP_HEADERS, "Authorization": "Bearer api-secret"},
            json=initialize_message(),
        ) as response:
            assert response.status == 200

        async with client.post(
            f"{pod.base_url}/mcp?token=api-secret",
            headers=MCP_HEADERS,
            json=initialize_message(),
        ) as response:
            assert response.status == 401


@pytest.mark.asyncio
async def test_protocol_and_json_rpc_errors(podium_config) -> None:
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        async with client.post(
            f"{pod.base_url}/mcp", headers=MCP_HEADERS, data="not-json"
        ) as response:
            assert response.status == 200
            assert (await response.json())["error"]["code"] == -32700

        ping = {"jsonrpc": "2.0", "id": 7, "method": "ping"}
        missing_version_headers = {
            "Accept": MCP_HEADERS["Accept"],
            "Content-Type": "application/json",
        }
        async with client.post(
            f"{pod.base_url}/mcp", headers=missing_version_headers, json=ping
        ) as response:
            assert response.status == 400
            error = await response.json()
        assert error["id"] == 7
        assert error["error"]["data"]["supported"] == [MCP_PROTOCOL_VERSION]

        unknown = {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "api_health", "arguments": {}},
        }
        async with client.post(
            f"{pod.base_url}/mcp", headers=MCP_HEADERS, json=unknown
        ) as response:
            assert response.status == 200
            error = await response.json()
        assert error["id"] == 8
        assert error["error"]["code"] == -32602


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "message",
    [
        {
            "jsonrpc": "2.0",
            "method": "initialize",
            "params": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "podium-test", "version": "1.0"},
            },
        },
        {"jsonrpc": "2.0", "method": "ping"},
        {"jsonrpc": "2.0", "method": "tools/list", "params": {}},
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "list_sessions", "arguments": {}},
        },
        {"jsonrpc": "2.0", "id": None, "method": "ping"},
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "notifications/initialized",
            "params": {},
        },
    ],
)
async def test_request_and_notification_ids_are_validated(podium_config, message) -> None:
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession() as client,
        client.post(f"{pod.base_url}/mcp", headers=MCP_HEADERS, json=message) as response,
    ):
        assert response.status == 200
        payload = await response.json()
    assert payload["id"] is None
    assert payload["error"]["code"] == -32600


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"choice": "yes", "verdict": "approve"},
        {"decline": False},
        {"answers": []},
        {"answers": [{"choice": []}]},
        {"answers": [{"choice": "yes", "unknown": "value"}]},
    ],
)
async def test_submit_human_input_rejects_invalid_answer_shapes(podium_config, answer) -> None:
    async with running_podium(podium_config) as pod:
        result = await call_mcp_tool(
            pod,
            "submit_human_input",
            {"session_id": "cs_missing", "turn_id": "tn_missing", **answer},
        )
    assert result["isError"] is True
    assert result["structuredContent"]["status"] == 400
    assert result["structuredContent"]["error"]["code"] == "invalid_arguments"

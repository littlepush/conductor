"""Tests for the MCP session creation and turn publication tools."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import aiohttp
import pytest

from conftest import create_template_for_test, running_podium, wait_turn_terminal
from podium.bus import Subscriber
from podium.mcp_server import MCP_PROTOCOL_VERSION
from podium.turn_manager import InvalidPromptBlock
from test_publish_orchestrated import install_runner

FAKE_BATON = Path(__file__).parent / "fake_baton.py"
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
    "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
}


def fake_config(config: Any) -> Any:
    """Use the controlled Baton process for publication tests."""
    return replace(config, baton_exec=str(FAKE_BATON))


async def call_tool(
    client: aiohttp.ClientSession,
    base_url: str,
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Call one MCP tool and return its tool result."""
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    async with client.post(f"{base_url}/mcp", headers=MCP_HEADERS, json=message) as response:
        assert response.status == 200
        result = (await response.json())["result"]
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    return result


@pytest.mark.asyncio
async def test_create_session_publishes_prompt_and_broadcasts(
    podium_config: Any, tmp_path: Path
) -> None:
    """Creation writes one turn, registers it as opened, and sends both notifications."""
    async with running_podium(fake_config(podium_config)) as pod:
        subscriber = Subscriber(maxsize=10, on_overflow=lambda: None)
        pod.bus.subscribe(subscriber=subscriber, server=True, sub_id="mcp-create")
        arguments = {
            "provider": "fake",
            "workdir": str(tmp_path),
            "prompt": [
                {
                    "type": "resource_link",
                    "uri": "https://example.invalid/spec.txt",
                    "name": "spec.txt",
                },
                {"type": "text", "text": "Review attachment"},
            ],
            "agent": "review",
            "model": "model-a",
            "thought_level": "high",
        }
        async with aiohttp.ClientSession() as client:
            result = await call_tool(client, pod.base_url, "create_session", arguments)

        assert result["isError"] is False
        created = result["structuredContent"]
        assert created["status"] == "pending"
        assert created["session_id"].startswith("cs_")
        assert created["turn_id"].startswith("tn_")
        rows, total = await pod.store.list_turns(created["session_id"], 20, 0)
        assert total == 1
        assert rows[0]["turn_id"] == created["turn_id"]
        assert json.loads(rows[0]["prompt_json"]) == arguments["prompt"]
        session = await pod.store.get_session(created["session_id"])
        assert session["title"] == "Review attachment"
        assert session["default_provider"] == "fake"
        assert session["default_model"] == "model-a"
        assert subscriber.queue.get_nowait() == {
            "frame": "sessions_changed",
            "action": "created",
            "session_id": created["session_id"],
        }
        opened = await pod.store.get_opened_session(created["session_id"])
        assert opened is not None
        assert subscriber.queue.get_nowait() == {
            "frame": "opened_sessions_changed",
            "action": "registered",
            "session_id": created["session_id"],
            "opened_at": opened["opened_at"],
        }
        await wait_turn_terminal(pod.store, created["turn_id"])


@pytest.mark.asyncio
async def test_create_session_failure_removes_empty_session(
    podium_config: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The MCP creation path uses the same first-publication cleanup as REST."""

    async def fail_publish(**_kwargs: Any) -> None:
        raise InvalidPromptBlock("invalid prompt block")

    async with running_podium(fake_config(podium_config)) as pod:
        monkeypatch.setattr(pod.turn_manager, "publish_turn", fail_publish)
        async with aiohttp.ClientSession() as client:
            result = await call_tool(
                client,
                pod.base_url,
                "create_session",
                {"provider": "fake", "workdir": str(tmp_path), "text": "task"},
            )

        assert result["isError"] is True
        assert result["structuredContent"] == {
            "status": 400,
            "error": {"code": "invalid_arguments", "message": "invalid prompt block"},
        }
        rows, total = await pod.store.list_sessions(20, 0)
        assert rows == []
        assert total == 0
        assert await pod.store.list_opened_sessions() == []


@pytest.mark.asyncio
async def test_create_session_rejects_values_outside_its_schema(
    podium_config: Any, tmp_path: Path
) -> None:
    """Explicit nulls and malformed prompt blocks do not create sessions or turns."""
    base = {"provider": "fake", "workdir": str(tmp_path), "text": "task"}
    invalid_arguments = [
        {**base, "provider": None},
        {**base, "workdir": None},
        {**base, "conductor_template": None},
        {**base, "agent": None},
        {**base, "model": None},
        {**base, "thought_level": None},
        {**base, "auto_choose_enabled": None},
        {"provider": "fake", "workdir": str(tmp_path), "prompt": [{"type": "text"}]},
        {
            "provider": "fake",
            "workdir": str(tmp_path),
            "prompt": [{"type": "resource_link"}],
        },
        {
            "provider": "fake",
            "workdir": str(tmp_path),
            "prompt": [{"type": "text", "text": "task", "extra": True}],
        },
        {
            "provider": "fake",
            "workdir": str(tmp_path),
            "prompt": [
                {
                    "type": "resource_link",
                    "uri": "https://example.invalid/input.txt",
                    "extra": True,
                }
            ],
        },
    ]

    async with running_podium(fake_config(podium_config)) as pod, aiohttp.ClientSession() as client:
        for arguments in invalid_arguments:
            result = await call_tool(client, pod.base_url, "create_session", arguments)
            assert result["isError"] is True
            assert result["structuredContent"]["status"] == 400
            assert result["structuredContent"]["error"]["code"] == "invalid_arguments"

        rows, total = await pod.store.list_sessions(20, 0)
        assert rows == []
        assert total == 0


@pytest.mark.asyncio
async def test_publish_turn_uses_session_defaults_when_idle(
    podium_config: Any, tmp_path: Path
) -> None:
    """An idle MCP append uses the fixed provider, model, and work directory defaults."""
    async with running_podium(fake_config(podium_config)) as pod, aiohttp.ClientSession() as client:
        created = await call_tool(
            client,
            pod.base_url,
            "create_session",
            {
                "provider": "fake",
                "workdir": str(tmp_path),
                "model": "model-default",
                "text": "first",
            },
        )
        session_id = created["structuredContent"]["session_id"]
        first_turn_id = created["structuredContent"]["turn_id"]
        await wait_turn_terminal(pod.store, first_turn_id)

        published = await call_tool(
            client,
            pod.base_url,
            "publish_turn",
            {"session_id": session_id, "text": "second"},
        )
        assert published["isError"] is False
        value = published["structuredContent"]
        assert value["status"] == "pending"
        row = await pod.store.get_turn(value["turn_id"])
        assert row["provider"] == "fake"
        assert row["model"] == "model-default"
        assert row["workdir"] == str(tmp_path)
        _rows, total = await pod.store.list_turns(session_id, 20, 0)
        assert total == 2
        await wait_turn_terminal(pod.store, value["turn_id"])


@pytest.mark.asyncio
async def test_publish_turn_queues_once_and_broadcasts_when_busy(
    podium_config: Any, tmp_path: Path
) -> None:
    """A busy MCP append creates one queue row and emits the standard queue frame."""
    async with (
        running_podium(
            fake_config(podium_config),
            spawn_env={"FAKE_SLEEP": "2"},
        ) as pod,
        aiohttp.ClientSession() as client,
    ):
        created = await call_tool(
            client,
            pod.base_url,
            "create_session",
            {"provider": "fake", "workdir": str(tmp_path), "text": "first"},
        )
        session_id = created["structuredContent"]["session_id"]
        subscriber = Subscriber(maxsize=20, on_overflow=lambda: None)
        pod.bus.subscribe(subscriber=subscriber, session_id=session_id, sub_id="mcp-queue")

        invalid = await call_tool(
            client,
            pod.base_url,
            "publish_turn",
            {
                "session_id": session_id,
                "prompt": [{"type": "resource_link", "uri": None}],
            },
        )
        assert invalid["isError"] is True
        assert invalid["structuredContent"]["error"]["code"] == "invalid_arguments"
        assert await pod.store.count_queued_tasks(session_id) == 0

        queued = await call_tool(
            client,
            pod.base_url,
            "publish_turn",
            {
                "session_id": session_id,
                "prompt": [
                    {"type": "text", "text": "second"},
                    {"type": "resource_link", "uri": "https://example.invalid/input.txt"},
                ],
            },
        )
        value = queued["structuredContent"]
        assert value == {"status": "queued", "queue_id": value["queue_id"]}
        queue_rows = await pod.store.list_queued_tasks(session_id)
        assert [row["queue_id"] for row in queue_rows] == [value["queue_id"]]
        _turns, total = await pod.store.list_turns(session_id, 20, 0)
        assert total == 1
        frames = []
        while not subscriber.queue.empty():
            frames.append(subscriber.queue.get_nowait())
        enqueue_frames = [frame for frame in frames if frame.get("action") == "enqueue"]
        assert len(enqueue_frames) == 1
        assert enqueue_frames[0]["item"]["queue_id"] == value["queue_id"]


@pytest.mark.asyncio
async def test_create_session_with_template_and_publish_validation(
    podium_config: Any, tmp_path: Path
) -> None:
    """Template creation needs no session provider, and invalid calls make no records."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        install_runner(pod, {"run": "done"})
        status, _result = await create_template_for_test(
            pod,
            {
                "name": "review",
                "entry": "run",
                "steps": {"run": {"provider": "fake", "config": "Review the task."}},
            },
        )
        assert status == 201
        created = await call_tool(
            client,
            pod.base_url,
            "create_session",
            {"conductor_template": "review", "workdir": str(tmp_path), "text": "review"},
        )
        value = created["structuredContent"]
        row = await pod.store.get_turn(value["turn_id"])
        assert row["mode"] == "orchestrated"
        assert row["template_name"] == "review"
        assert await pod.store.get_opened_session(value["session_id"]) is not None
        await wait_turn_terminal(pod.store, value["turn_id"])

        missing_workdir = await call_tool(
            client,
            pod.base_url,
            "create_session",
            {"provider": "fake", "workdir": "/missing/mcp-workdir", "text": "bad"},
        )
        assert missing_workdir["structuredContent"]["error"]["code"] == "invalid_arguments"
        unknown = await call_tool(
            client,
            pod.base_url,
            "publish_turn",
            {"session_id": value["session_id"], "text": "bad", "extra": True},
        )
        assert unknown["structuredContent"] == {
            "status": 400,
            "error": {"code": "invalid_arguments", "message": "Unknown argument: extra"},
        }
        _rows, total = await pod.store.list_turns(value["session_id"], 20, 0)
        assert total == 1

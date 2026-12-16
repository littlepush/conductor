"""Tests for the Podium MCP session, turn, and message read tools."""

from __future__ import annotations

import json
from typing import Any

import aiohttp
import pytest

from conftest import running_podium
from podium.mcp_server import MCP_PROTOCOL_VERSION, list_tools

MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
    "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
}
SESSION_SUMMARY_FIELDS = {
    "session_id",
    "title",
    "created_at",
    "updated_at",
    "last_turn_status",
    "last_turn_created_at",
    "active_turn_id",
    "waiting_human",
}
TURN_SUMMARY_FIELDS = {
    "session_id",
    "turn_id",
    "status",
    "created_at",
    "mode",
    "provider",
    "template_name",
    "prompt_summary",
    "started_at",
    "finished_at",
}
MESSAGE_FIELDS = {
    "id",
    "message_id",
    "session_id",
    "turn_id",
    "origin",
    "role",
    "text",
    "started_at",
    "ended_at",
    "subagent",
    "job_id",
    "request_id",
    "synthetic_message_id",
    "content",
}


async def call_tool(
    client: aiohttp.ClientSession,
    base_url: str,
    name: str,
    arguments: dict[str, Any],
    *,
    request_id: int = 1,
) -> dict[str, Any]:
    """Call one MCP tool and verify its text and structured results agree."""
    message = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    async with client.post(f"{base_url}/mcp", headers=MCP_HEADERS, json=message) as response:
        assert response.status == 200
        payload = await response.json()
    result = payload["result"]
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    return result


async def insert_session(
    store: Any,
    session_id: str,
    title: str,
    created_at: str,
    *,
    provider: str | None = None,
    workdir: str | None = None,
    model: str | None = None,
) -> None:
    """Insert one session with explicit values for read-tool tests."""
    await store.insert_session(
        session_id=session_id,
        title=title,
        default_provider=provider,
        default_workdir=workdir,
        default_model=model,
        created_at=created_at,
    )


async def insert_turn(
    store: Any,
    *,
    session_id: str,
    turn_id: str,
    created_at: str,
    status: str,
    provider: str | None = "fake",
    mode: str = "single",
    template_name: str | None = None,
    template_json: str | None = None,
    agent: str | None = None,
    model: str | None = None,
    thought_level: str | None = None,
    auto_choose_enabled: bool = False,
) -> None:
    """Insert one turn with the fields needed by read-tool tests."""
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider=provider,
        agent=agent,
        thought_level=thought_level,
        model=model,
        workdir="/project",
        prompt_blocks=[{"type": "text", "text": f"prompt {turn_id}"}],
        status=status,
        created_at=created_at,
        mode=mode,
        template_name=template_name,
        template_json=template_json,
        auto_choose_enabled=auto_choose_enabled,
    )


@pytest.mark.asyncio
async def test_mcp_session_reads_page_filter_project_and_fill_nullable_fields(
    podium_config,
) -> None:
    """Session reads use MCP paging, return selected fields, and include null values."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        empty = await call_tool(client, pod.base_url, "list_sessions", {})
        assert empty == {
            "isError": False,
            "structuredContent": {"items": [], "total": 0},
            "content": empty["content"],
        }

        await insert_session(
            pod.store,
            "cs_alpha",
            "Alpha review",
            "2026-11-01T00:00:00.000Z",
            provider="fake",
            workdir="/alpha",
            model="model-a",
        )
        await insert_session(
            pod.store,
            "cs_beta",
            "Beta build",
            "2026-11-02T00:00:00.000Z",
        )
        await insert_turn(
            pod.store,
            session_id="cs_alpha",
            turn_id="tn_alpha_done",
            created_at="2026-11-01T01:00:00.000Z",
            status="completed",
        )
        await insert_turn(
            pod.store,
            session_id="cs_beta",
            turn_id="tn_beta_wait",
            created_at="2026-11-02T01:00:00.000Z",
            status="running",
            mode="orchestrated",
            template_name="review",
            template_json=json.dumps({"steps": {"approve": {}}}),
        )
        waiting_request = {
            "request_id": "hr_beta",
            "kind": "question",
            "title": "Choose a result",
            "description": "Select one option.",
            "options": ["approve", "reject"],
        }
        await pod.store.insert_job(
            job_id="jb_beta_wait",
            turn_id="tn_beta_wait",
            session_id="cs_beta",
            kind="step",
            step_id="approve",
            iteration=1,
            seq=1,
            provider="fake",
            agent=None,
            workdir="/project",
            prompt_json="[]",
            status="waiting_human",
            created_at="2026-11-02T01:00:01.000Z",
            wait_kind="agent_question",
            waiting_request_json=json.dumps(waiting_request),
        )
        await pod.store.insert_queued_task(
            queue_id="qu_beta",
            session_id="cs_beta",
            workdir="/project",
            prompt_blocks=[{"type": "text", "text": "later"}],
            created_at="2026-11-02T02:00:00.000Z",
        )

        page = await call_tool(
            client,
            pod.base_url,
            "list_sessions",
            {"limit": 1, "offset": 0},
        )
        assert page["isError"] is False
        assert page["structuredContent"]["total"] == 2
        assert len(page["structuredContent"]["items"]) == 1
        beta = page["structuredContent"]["items"][0]
        assert set(beta) == SESSION_SUMMARY_FIELDS
        assert beta["session_id"] == "cs_beta"
        assert beta["last_turn_status"] == "running"
        assert beta["last_turn_created_at"] == "2026-11-02T01:00:00.000Z"
        assert beta["active_turn_id"] == "tn_beta_wait"
        assert beta["waiting_human"] is True

        filtered = await call_tool(
            client,
            pod.base_url,
            "list_sessions",
            {"q": " alpha ", "limit": 20},
        )
        assert filtered["structuredContent"]["total"] == 1
        alpha = filtered["structuredContent"]["items"][0]
        assert alpha["session_id"] == "cs_alpha"
        assert alpha["active_turn_id"] is None
        assert alpha["waiting_human"] is False

        detail_result = await call_tool(
            client,
            pod.base_url,
            "get_session",
            {"session_id": "cs_beta"},
        )
        detail = detail_result["structuredContent"]
        assert set(detail) == SESSION_SUMMARY_FIELDS | {
            "default_provider",
            "default_model",
            "default_workdir",
            "first_template_name",
            "queued_count",
        }
        assert detail["default_provider"] is None
        assert detail["default_model"] is None
        assert detail["default_workdir"] is None
        assert detail["first_template_name"] == "review"
        assert detail["queued_count"] == 1

        missing = await call_tool(
            client,
            pod.base_url,
            "get_session",
            {"session_id": "cs_missing"},
        )
        assert missing["isError"] is True
        assert missing["structuredContent"]["status"] == 404
        assert missing["structuredContent"]["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_mcp_turn_reads_filter_project_wait_and_check_ownership(podium_config) -> None:
    """Turn reads combine filters, expose current waits, and reject another session's turn."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_turns", "Turns", "2026-11-03T00:00:00.000Z")
        await insert_session(pod.store, "cs_other", "Other", "2026-11-04T00:00:00.000Z")
        template_json = json.dumps({"steps": {"first": {}, "second": {}}})
        await insert_turn(
            pod.store,
            session_id="cs_turns",
            turn_id="tn_done",
            created_at="2026-11-03T01:00:00.000Z",
            status="completed",
            provider="fake",
            mode="orchestrated",
            template_name="two-step",
            template_json=template_json,
            agent="writer",
            model="model-a",
            thought_level="high",
            auto_choose_enabled=True,
        )
        await pod.store.update_turn(
            "tn_done",
            started_at="2026-11-03T01:00:01.000Z",
            finished_at="2026-11-03T01:00:03.000Z",
            duration_ms=2000,
            response_text="finished",
            stop_reason="end_turn",
        )
        await insert_turn(
            pod.store,
            session_id="cs_turns",
            turn_id="tn_single",
            created_at="2026-11-03T02:00:00.000Z",
            status="failed",
            provider="other",
        )
        await insert_turn(
            pod.store,
            session_id="cs_turns",
            turn_id="tn_wait",
            created_at="2026-11-03T03:00:00.000Z",
            status="running",
            provider="fake",
        )
        waiting_request = {
            "request_id": "hr_wait",
            "kind": "question",
            "title": "Pick files",
            "description": "Choose the files to edit.",
            "options": ["a.py", "b.py"],
            "questions": [
                {
                    "header": "Files",
                    "question": "Which files?",
                    "options": ["a.py", "b.py"],
                    "multiSelect": True,
                    "option_details": [
                        {"label": "a.py", "description": "Application"},
                        {"label": "b.py", "description": "Tests"},
                    ],
                }
            ],
        }
        await pod.store.insert_job(
            job_id="jb_wait",
            turn_id="tn_wait",
            session_id="cs_turns",
            kind="step",
            step_id="ask",
            iteration=1,
            seq=1,
            provider="fake",
            agent=None,
            workdir="/project",
            prompt_json="[]",
            status="waiting_human",
            created_at="2026-11-03T03:00:01.000Z",
            wait_kind=None,
            waiting_request_json=json.dumps(waiting_request),
        )

        page = await call_tool(
            client,
            pod.base_url,
            "list_turns",
            {"session_id": "cs_turns", "provider": "fake", "limit": 1},
        )
        assert page["structuredContent"]["total"] == 2
        newest = page["structuredContent"]["items"][0]
        assert set(newest) == TURN_SUMMARY_FIELDS
        assert newest["turn_id"] == "tn_wait"
        assert newest["template_name"] is None
        assert newest["started_at"] is None
        assert newest["finished_at"] is None

        orchestrated = await call_tool(
            client,
            pod.base_url,
            "list_turns",
            {"session_id": "cs_turns", "mode": "orchestrated"},
        )
        assert orchestrated["structuredContent"]["total"] == 1
        assert orchestrated["structuredContent"]["items"][0]["turn_id"] == "tn_done"

        done_result = await call_tool(
            client,
            pod.base_url,
            "get_turn",
            {"session_id": "cs_turns", "turn_id": "tn_done"},
        )
        done = done_result["structuredContent"]
        assert set(done) == TURN_SUMMARY_FIELDS | {
            "workdir",
            "steps_total",
            "auto_choose_enabled",
            "agent",
            "model",
            "thought_level",
            "response",
            "error_code",
            "error_message",
            "stop_reason",
            "resumed_from",
            "duration_ms",
            "wait_kind",
            "waiting_request",
        }
        assert done["steps_total"] == 2
        assert done["auto_choose_enabled"] is True
        assert done["response"] == "finished"
        assert done["error_code"] is None
        assert done["error_message"] is None
        assert done["resumed_from"] is None
        assert done["duration_ms"] == 2000
        assert done["wait_kind"] is None
        assert done["waiting_request"] is None

        waiting_result = await call_tool(
            client,
            pod.base_url,
            "get_turn",
            {"session_id": "cs_turns", "turn_id": "tn_wait"},
        )
        waiting = waiting_result["structuredContent"]
        assert waiting["wait_kind"] == "declared"
        assert waiting["waiting_request"]["request_id"] == "hr_wait"
        assert waiting["waiting_request"]["questions"][0]["multiSelect"] is True

        wrong_owner = await call_tool(
            client,
            pod.base_url,
            "get_turn",
            {"session_id": "cs_other", "turn_id": "tn_done"},
        )
        assert wrong_owner["isError"] is True
        assert wrong_owner["structuredContent"]["status"] == 404


@pytest.mark.asyncio
async def test_mcp_messages_read_session_or_turn_with_paging_and_ownership(
    podium_config,
) -> None:
    """Message reads preserve stored order and support session and turn ranges."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_messages", "Messages", "2026-11-05T00:00:00.000Z")
        await insert_session(pod.store, "cs_other", "Other", "2026-11-06T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_messages",
            turn_id="tn_first",
            created_at="2026-11-05T01:00:00.000Z",
            status="completed",
        )
        await insert_turn(
            pod.store,
            session_id="cs_messages",
            turn_id="tn_second",
            created_at="2026-11-05T02:00:00.000Z",
            status="completed",
        )
        await pod.store.insert_message(
            turn_id="tn_first",
            session_id="cs_messages",
            message_id="m1",
            role="user",
            origin="podium",
            content_blocks=[{"type": "text", "text": "first"}],
            content_text="first",
            started_at="2026-11-05T01:00:00.000Z",
        )
        await pod.store.insert_message(
            turn_id="tn_first",
            session_id="cs_messages",
            message_id="m2",
            role="assistant",
            origin="agent",
            content_blocks=[{"type": "text", "text": "answer"}],
            content_text="answer",
            started_at="2026-11-05T01:00:01.000Z",
            ended_at="2026-11-05T01:00:02.000Z",
            subagent="reviewer",
            synthetic=True,
            job_id="jb_answer",
            request_id="req_answer",
        )
        await pod.store.insert_message(
            turn_id="tn_second",
            session_id="cs_messages",
            message_id="m3",
            role="user",
            origin="podium",
            content_blocks=[{"type": "text", "text": "second"}],
            content_text="second",
            started_at="2026-11-05T02:00:00.000Z",
        )

        session_page = await call_tool(
            client,
            pod.base_url,
            "list_messages",
            {"session_id": "cs_messages", "limit": 2, "offset": 1},
        )
        assert session_page["structuredContent"]["total"] == 3
        messages = session_page["structuredContent"]["items"]
        assert [message["message_id"] for message in messages] == ["m2", "m3"]
        assert all(set(message) == MESSAGE_FIELDS for message in messages)
        assert messages[0]["subagent"] == "reviewer"
        assert messages[0]["ended_at"] == "2026-11-05T01:00:02.000Z"
        assert messages[0]["synthetic_message_id"] is True
        assert messages[1]["subagent"] is None
        assert messages[1]["ended_at"] is None
        assert messages[1]["job_id"] is None
        assert messages[1]["request_id"] is None

        turn_page = await call_tool(
            client,
            pod.base_url,
            "list_messages",
            {"session_id": "cs_messages", "turn_id": "tn_first", "limit": 1},
        )
        assert turn_page["structuredContent"]["total"] == 2
        assert [item["message_id"] for item in turn_page["structuredContent"]["items"]] == ["m1"]

        wrong_owner = await call_tool(
            client,
            pod.base_url,
            "list_messages",
            {"session_id": "cs_other", "turn_id": "tn_first"},
        )
        assert wrong_owner["isError"] is True
        assert wrong_owner["structuredContent"]["status"] == 404

        missing = await call_tool(
            client,
            pod.base_url,
            "list_messages",
            {"session_id": "cs_missing"},
        )
        assert missing["isError"] is True
        assert missing["structuredContent"]["status"] == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("list_sessions", {"limit": 0}),
        ("list_sessions", {"limit": True}),
        ("list_sessions", {"q": 42}),
        ("get_session", {"session_id": ""}),
        ("get_session", {"session_id": "   "}),
        ("get_session", {"session_id": "cs_x", "extra": True}),
        ("list_turns", {"session_id": "cs_x", "provider": None}),
        ("list_turns", {"session_id": "cs_x", "provider": ""}),
        ("list_turns", {"session_id": "cs_x", "mode": None}),
        ("list_turns", {"session_id": "cs_x", "mode": "parallel"}),
        ("list_turns", {"session_id": "cs_x", "mode": ["single"]}),
        ("get_turn", {"session_id": "cs_x"}),
        ("get_turn", {"session_id": "cs_x", "turn_id": "tn_x", "monitor": "yes"}),
        ("get_turn", {"session_id": "cs_x", "turn_id": "tn_x", "monitor": 1}),
        ("get_turn", {"session_id": "cs_x", "turn_id": "tn_x", "monitor": True, "after_seq": -1}),
        ("get_turn", {"session_id": "cs_x", "turn_id": "tn_x", "monitor": True, "after_seq": True}),
        (
            "get_turn",
            {"session_id": "cs_x", "turn_id": "tn_x", "monitor": True, "after_seq": "5"},
        ),
        ("get_turn", {"session_id": "cs_x", "turn_id": "tn_x", "after_seq": 5}),
        ("get_turn", {"session_id": "cs_x", "turn_id": "tn_x", "monitor": False, "after_seq": 5}),
        ("list_messages", {"session_id": "cs_x", "turn_id": None}),
        ("list_messages", {"session_id": "cs_x", "turn_id": ""}),
        ("list_messages", {"session_id": "cs_x", "offset": -1}),
    ],
)
async def test_mcp_read_tools_reject_invalid_arguments(
    podium_config,
    name: str,
    arguments: dict[str, Any],
) -> None:
    """Read tools reject unknown, missing, and incorrectly typed arguments."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        result = await call_tool(client, pod.base_url, name, arguments)
    assert result["isError"] is True
    assert result["structuredContent"]["status"] == 400
    assert result["structuredContent"]["error"]["code"] == "invalid_arguments"


EXPECTED_READ_TOOL_PROPERTIES: dict[str, set[str]] = {
    "create_session": {
        "text",
        "prompt",
        "workdir",
        "provider",
        "conductor_template",
        "agent",
        "model",
        "thought_level",
        "auto_choose_enabled",
    },
    "delete_template": {"name", "revision", "request_id"},
    "get_session": {"session_id"},
    "get_template": {"name"},
    "get_turn": {"session_id", "turn_id", "monitor", "after_seq"},
    "list_messages": {"session_id", "turn_id", "limit", "offset"},
    "list_sessions": {"q", "limit", "offset"},
    "list_templates": {"limit", "offset"},
    "list_turns": {"session_id", "provider", "mode", "limit", "offset"},
    "publish_turn": {
        "session_id",
        "text",
        "prompt",
        "workdir",
        "provider",
        "conductor_template",
        "agent",
        "model",
        "thought_level",
        "auto_choose_enabled",
    },
    "save_template": {"body", "original_name", "revision", "request_id"},
    "submit_human_input": {
        "session_id",
        "turn_id",
        "verdict",
        "text",
        "choice",
        "answers",
        "decline",
    },
}
EXPECTED_READ_TOOL_REQUIRED_FIELDS: dict[str, set[str]] = {
    "create_session": {"workdir"},
    "delete_template": {"name", "revision"},
    "get_session": {"session_id"},
    "get_template": {"name"},
    "get_turn": {"session_id", "turn_id"},
    "list_messages": {"session_id"},
    "list_sessions": set(),
    "list_templates": set(),
    "list_turns": {"session_id"},
    "publish_turn": {"session_id"},
    "save_template": {"body"},
    "submit_human_input": {"session_id", "turn_id"},
}


def _after_seq_requires_monitor_true(schema: dict[str, Any]) -> bool:
    """Whether the schema conditionally ties after_seq to a literal monitor true."""
    conditionals = [schema]
    if isinstance(schema.get("allOf"), list):
        conditionals.extend(schema["allOf"])
    for candidate in conditionals:
        if candidate.get("if", {}).get("required") != ["after_seq"]:
            continue
        then = candidate.get("then", {})
        if "monitor" not in then.get("required", []):
            continue
        monitor_schema = then.get("properties", {}).get("monitor", {})
        if monitor_schema.get("const") is True:
            return True
    return False


def test_mcp_tool_catalog_only_get_turn_gains_monitor_and_after_seq() -> None:
    """Only get_turn changes: it gains monitor and after_seq; the other tools stay fixed."""
    tools = {tool["name"]: tool for tool in list_tools()}
    assert len(tools) == 12
    for name, tool in tools.items():
        schema = tool["inputSchema"]
        assert set(schema["properties"]) == EXPECTED_READ_TOOL_PROPERTIES[name]
        assert schema["additionalProperties"] is False
        assert sorted(schema.get("required", [])) == sorted(
            EXPECTED_READ_TOOL_REQUIRED_FIELDS[name]
        )

    get_turn = tools["get_turn"]
    schema = get_turn["inputSchema"]
    assert schema["required"] == ["session_id", "turn_id"]
    assert schema["properties"]["session_id"] == {"type": "string", "minLength": 1}
    assert schema["properties"]["turn_id"] == {"type": "string", "minLength": 1}
    # The two new properties may carry a free-text description, but nothing else.
    monitor_schema = schema["properties"]["monitor"]
    assert monitor_schema["type"] == "boolean"
    assert monitor_schema["default"] is False
    assert set(monitor_schema) - {"type", "default", "description"} == set()
    after_seq_schema = schema["properties"]["after_seq"]
    assert after_seq_schema["type"] == "integer"
    assert after_seq_schema["minimum"] == 0
    assert after_seq_schema["default"] == 0
    assert set(after_seq_schema) - {"type", "minimum", "default", "description"} == set()
    assert _after_seq_requires_monitor_true(schema)
    assert get_turn["annotations"] == {"readOnlyHint": True, "destructiveHint": False}
    description = get_turn["description"]
    assert "monitor" in description
    assert "after_seq" in description
    assert "sse" in description.lower()
    assert "terminal" in description.lower()


@pytest.mark.asyncio
async def test_mcp_get_turn_monitor_resource_errors_stay_plain_json(podium_config) -> None:
    """monitor:true argument and ownership errors return the plain JSON tool errors."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_monitor", "Monitor", "2026-11-07T00:00:00.000Z")
        await insert_session(pod.store, "cs_other", "Other", "2026-11-08T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_monitor",
            turn_id="tn_monitored",
            created_at="2026-11-07T01:00:00.000Z",
            status="running",
        )
        cases = [
            {"session_id": "cs_monitor", "turn_id": "tn_missing", "monitor": True},
            {"session_id": "cs_missing", "turn_id": "tn_monitored", "monitor": True},
            {"session_id": "cs_other", "turn_id": "tn_monitored", "monitor": True},
        ]
        for arguments in cases:
            message = {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "get_turn", "arguments": arguments},
            }
            async with client.post(
                f"{pod.base_url}/mcp", headers=MCP_HEADERS, json=message
            ) as response:
                assert response.status == 200
                assert response.headers["Content-Type"].startswith("application/json")
                payload = await response.json()
            result = payload["result"]
            assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
            assert result["isError"] is True
            assert result["structuredContent"]["status"] == 404
            assert result["structuredContent"]["error"]["code"] == "not_found"

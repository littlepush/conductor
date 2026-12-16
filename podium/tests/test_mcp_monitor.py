"""Tests for the get_turn monitor:true SSE stream (design doc §6)."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any

import aiohttp
import pytest

from conftest import running_podium
from podium.ids import now_ts
from podium.mcp_server import MCP_PROTOCOL_VERSION
from test_mcp_read_tools import call_tool, insert_session, insert_turn

MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
    "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
}
TURN_STATUS_METHOD = "notifications/podium/turn_status"
MESSAGE_METHOD = "notifications/podium/message"
MESSAGE_PARAMS_FIELDS = {
    "session_id",
    "turn_id",
    "seq",
    "event_id",
    "ts",
    "job_id",
    "step_id",
    "subagent",
    "event",
    "data",
}
STATUS_PARAMS_FIELDS = {"session_id", "turn_id", "after_seq", "turn"}
READ_TIMEOUT_SECONDS = 5.0


def assert_sse_headers(response: aiohttp.ClientResponse) -> None:
    """Assert the response opened as the contractual SSE stream."""
    assert response.status == 200
    assert response.headers["Content-Type"] == "text/event-stream; charset=utf-8"
    assert response.headers["Cache-Control"] == "no-cache, no-transform"


async def post_monitor(
    client: aiohttp.ClientSession,
    base_url: str,
    arguments: dict[str, Any],
    *,
    request_id: str,
) -> aiohttp.ClientResponse:
    """Post one get_turn monitor:true call and return the open SSE response."""
    message = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {"name": "get_turn", "arguments": arguments},
    }
    response = await client.post(f"{base_url}/mcp", headers=MCP_HEADERS, json=message)
    assert_sse_headers(response)
    return response


@asynccontextmanager
async def open_monitor(
    client: aiohttp.ClientSession,
    base_url: str,
    arguments: dict[str, Any],
    *,
    request_id: str,
):
    """Open one monitor stream and close the response when the block exits."""
    message = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {"name": "get_turn", "arguments": arguments},
    }
    async with client.post(f"{base_url}/mcp", headers=MCP_HEADERS, json=message) as response:
        assert_sse_headers(response)
        yield response


async def read_frame(
    response: aiohttp.ClientResponse, *, timeout: float = READ_TIMEOUT_SECONDS
) -> tuple[str, Any] | None:
    """Read one SSE frame; ("message", JSON-RPC object), ("comment", raw line), or None at EOF.

    The parser enforces the outer stream contract: every data event is named
    `message`, carries exactly one compact JSON data line (a literal newline
    inside the JSON or pretty-printed output would split the frame), and no
    id or retry field is ever sent.
    """
    event_name: str | None = None
    data_lines: list[str] = []
    comment: str | None = None
    while True:
        raw = await asyncio.wait_for(response.content.readline(), timeout=timeout)
        if raw == b"":
            break
        line = raw.decode("utf-8").rstrip("\r\n")
        if line == "":
            if event_name is not None or data_lines or comment is not None:
                break
            continue
        if line.startswith(":"):
            comment = line
            continue
        field, _, value = line.partition(":")
        if value.startswith(" "):
            value = value[1:]
        if field == "event":
            assert event_name is None, f"repeated SSE event field: {line!r}"
            event_name = value
        elif field == "data":
            data_lines.append(value)
        else:
            raise AssertionError(f"SSE frames must not carry {field!r} fields: {line!r}")
    if event_name is None and not data_lines:
        if comment is None:
            return None
        return ("comment", comment)
    assert event_name == "message", f"SSE data events must use event: message, got: {event_name!r}"
    assert len(data_lines) == 1, "each data event must be one compact JSON line"
    return ("message", json.loads(data_lines[0]))


async def read_message(
    response: aiohttp.ClientResponse, *, timeout: float = READ_TIMEOUT_SECONDS
) -> dict[str, Any]:
    """Return the next data frame, skipping keep-alive comments."""
    while True:
        frame = await read_frame(response, timeout=timeout)
        assert frame is not None, "the stream ended before the expected data frame"
        if frame[0] == "message":
            return frame[1]


async def drain_frames(
    response: aiohttp.ClientResponse, *, timeout: float = READ_TIMEOUT_SECONDS
) -> list[tuple[str, Any]]:
    """Read every remaining frame until the server closes the stream."""
    frames: list[tuple[str, Any]] = []
    while True:
        frame = await read_frame(response, timeout=timeout)
        if frame is None:
            return frames
        frames.append(frame)


def status_params(frame: dict[str, Any]) -> dict[str, Any]:
    """Validate one turn_status notification frame and return its params."""
    assert frame["jsonrpc"] == "2.0"
    assert "id" not in frame
    assert frame["method"] == TURN_STATUS_METHOD
    params = frame["params"]
    assert set(params) == STATUS_PARAMS_FIELDS
    assert isinstance(params["after_seq"], int) and not isinstance(params["after_seq"], bool)
    assert params["after_seq"] >= 0
    return params


def message_params(frame: dict[str, Any]) -> dict[str, Any]:
    """Validate one business message notification frame and return its params."""
    assert frame["jsonrpc"] == "2.0"
    assert "id" not in frame
    assert frame["method"] == MESSAGE_METHOD
    params = frame["params"]
    assert set(params) == MESSAGE_PARAMS_FIELDS
    assert params["event"] in ("message", "message_chunk")
    assert isinstance(params["seq"], int) and not isinstance(params["seq"], bool)
    assert params["seq"] > 0
    return params


def result_payload(frame: dict[str, Any]) -> dict[str, Any]:
    """Validate one final JSON-RPC result frame and return its result object."""
    assert frame["jsonrpc"] == "2.0"
    assert "method" not in frame
    assert "error" not in frame
    return frame["result"]


async def insert_event(
    store: Any,
    turn_id: str,
    session_id: str,
    event: str,
    data: dict[str, Any],
    *,
    event_id: str,
    job_id: str | None = None,
    step_id: str | None = None,
    subagent: str | None = None,
    ts: str | None = None,
) -> None:
    """Store one event with the raw baton event frame as its payload."""
    frame_ts = ts or now_ts()
    payload: dict[str, Any] = {
        "frame": "event",
        "protocol": 1,
        "event": event,
        "event_id": event_id,
        "ts": frame_ts,
        "baton_instance": "baton@test/000001",
        "session_id": session_id,
        "provider": "fake",
        "data": data,
    }
    if subagent is not None:
        payload["subagent"] = subagent
    await store.insert_event(
        event_id=event_id,
        turn_id=turn_id,
        session_id=session_id,
        event=event,
        ts=frame_ts,
        payload=payload,
        job_id=job_id,
        step_id=step_id,
    )


async def event_seqs(store: Any, turn_id: str) -> dict[str, int]:
    """Map event_id to the persisted seq for one turn."""
    return {row["event_id"]: row["seq"] for row in await store.get_events(turn_id)}


@pytest.mark.asyncio
async def test_monitor_streams_initial_status_messages_final_status_and_result(
    podium_config,
) -> None:
    """One monitor stream sends the initial status, the stored content, and the final result."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_flow", "Flow", "2026-11-10T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_flow",
            turn_id="tn_flow",
            created_at="2026-11-10T01:00:00.000Z",
            status="running",
        )
        message_data = {
            "message_id": "m1",
            "role": "assistant",
            "content": [{"type": "text", "text": "working"}],
            "synthetic_message_id": False,
        }
        chunk_data = {
            "message_id": "m1",
            "role": "assistant",
            "block_index": 0,
            "content": {"type": "text", "text": " on it"},
            "synthetic_message_id": False,
        }
        await insert_event(
            pod.store, "tn_flow", "cs_flow", "message", message_data, event_id="ev_flow_message"
        )
        await insert_event(
            pod.store, "tn_flow", "cs_flow", "message_chunk", chunk_data, event_id="ev_flow_chunk"
        )
        seqs = await event_seqs(pod.store, "tn_flow")
        ordinary = await call_tool(
            client, pod.base_url, "get_turn", {"session_id": "cs_flow", "turn_id": "tn_flow"}
        )

        request_id = "mon-flow"
        async with open_monitor(
            client,
            pod.base_url,
            {"session_id": "cs_flow", "turn_id": "tn_flow", "monitor": True},
            request_id=request_id,
        ) as response:
            initial = status_params(await read_message(response))
            assert initial["session_id"] == "cs_flow"
            assert initial["turn_id"] == "tn_flow"
            assert initial["after_seq"] == 0
            assert initial["turn"] == ordinary["structuredContent"]
            assert initial["turn"]["status"] == "running"

            await pod.store.update_turn(
                "tn_flow",
                status="completed",
                finished_at="2026-11-10T02:00:00.000Z",
                response_text="final answer",
                stop_reason="end_turn",
            )

            first = message_params(await read_message(response))
            assert first["seq"] == seqs["ev_flow_message"]
            assert first["event"] == "message"
            assert first["data"] == message_data

            second = message_params(await read_message(response))
            assert second["seq"] == seqs["ev_flow_chunk"]
            assert second["event"] == "message_chunk"
            assert second["data"] == chunk_data
            assert second["seq"] > first["seq"]

            # The terminal round sends at least one completed status; the last one
            # before the result carries the final cursor.
            terminal_statuses: list[dict[str, Any]] = []
            while True:
                frame = await read_message(response)
                if "method" not in frame:
                    break
                terminal_statuses.append(status_params(frame))
            assert terminal_statuses
            for params in terminal_statuses:
                assert params["turn"]["status"] == "completed"
                assert params["turn"]["response"] == "final answer"
            terminal = terminal_statuses[-1]
            assert terminal["after_seq"] == max(seqs.values())

            final = result_payload(frame)
            assert final["isError"] is False
            assert final["structuredContent"] == terminal["turn"]
            assert len(final["content"]) == 1
            assert final["content"][0]["type"] == "text"
            assert json.loads(final["content"][0]["text"]) == final["structuredContent"]

            tail = await drain_frames(response)
            assert tail == []


@pytest.mark.asyncio
async def test_monitor_message_params_match_the_stored_events_exactly(podium_config) -> None:
    """Notification params carry the stored event fields and data without rewriting."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_fid", "Fidelity", "2026-11-11T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_fid",
            turn_id="tn_fid",
            created_at="2026-11-11T01:00:00.000Z",
            status="completed",
        )
        message_ts = "2026-11-11T01:00:01.000Z"
        chunk_ts = "2026-11-11T01:00:02.000Z"
        message_data = {
            "message_id": "m_full",
            "role": "assistant",
            "content": [
                {"type": "text", "text": "part one"},
                {"type": "resource_link", "uri": "file:///project/a.py", "name": "a.py"},
            ],
            "synthetic_message_id": False,
        }
        chunk_data: dict[str, Any] = {
            "message_id": "m_chunk",
            "role": "reasoning",
            "block_index": 2,
            "content": {"type": "text", "text": "chunk body"},
            "synthetic_message_id": True,
            "human_input": True,
        }
        multiline_ts = "2026-11-11T01:00:03.000Z"
        multiline_data = {
            "message_id": "m_lines",
            "role": "assistant",
            "content": [{"type": "text", "text": "first line\nsecond line"}],
            "synthetic_message_id": False,
        }
        await insert_event(
            pod.store,
            "tn_fid",
            "cs_fid",
            "message",
            message_data,
            event_id="ev_fid_message",
            job_id="jb_fid",
            step_id="step_a",
            subagent="reviewer",
            ts=message_ts,
        )
        await insert_event(
            pod.store,
            "tn_fid",
            "cs_fid",
            "message_chunk",
            chunk_data,
            event_id="ev_fid_chunk",
            ts=chunk_ts,
        )
        await insert_event(
            pod.store,
            "tn_fid",
            "cs_fid",
            "message",
            multiline_data,
            event_id="ev_fid_multiline",
            ts=multiline_ts,
        )
        seqs = await event_seqs(pod.store, "tn_fid")

        async with open_monitor(
            client,
            pod.base_url,
            {"session_id": "cs_fid", "turn_id": "tn_fid", "monitor": True},
            request_id="mon-fidelity",
        ) as response:
            initial = status_params(await read_message(response))
            assert initial["after_seq"] == 0

            full = message_params(await read_message(response))
            assert full == {
                "session_id": "cs_fid",
                "turn_id": "tn_fid",
                "seq": seqs["ev_fid_message"],
                "event_id": "ev_fid_message",
                "ts": message_ts,
                "job_id": "jb_fid",
                "step_id": "step_a",
                "subagent": "reviewer",
                "event": "message",
                "data": message_data,
            }

            chunk = message_params(await read_message(response))
            assert chunk == {
                "session_id": "cs_fid",
                "turn_id": "tn_fid",
                "seq": seqs["ev_fid_chunk"],
                "event_id": "ev_fid_chunk",
                "ts": chunk_ts,
                "job_id": None,
                "step_id": None,
                "subagent": None,
                "event": "message_chunk",
                "data": chunk_data,
            }

            # Content containing a newline must arrive escaped inside one
            # compact JSON data line; the parser rejects split frames, and the
            # decoded params carry the original text unchanged.
            multiline = message_params(await read_message(response))
            assert multiline == {
                "session_id": "cs_fid",
                "turn_id": "tn_fid",
                "seq": seqs["ev_fid_multiline"],
                "event_id": "ev_fid_multiline",
                "ts": multiline_ts,
                "job_id": None,
                "step_id": None,
                "subagent": None,
                "event": "message",
                "data": multiline_data,
            }

            terminal = status_params(await read_message(response))
            final = result_payload(await read_message(response))
            assert final["isError"] is False
            assert final["structuredContent"] == terminal["turn"]
            assert await drain_frames(response) == []

        assert terminal["after_seq"] == seqs["ev_fid_multiline"]


@pytest.mark.asyncio
async def test_monitor_after_seq_skips_processed_and_non_content_events(podium_config) -> None:
    """after_seq resumes from the cursor; non-content events only advance the cursor."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_cursor", "Cursor", "2026-11-12T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_cursor",
            turn_id="tn_cursor",
            created_at="2026-11-12T01:00:00.000Z",
            status="completed",
        )
        await pod.store.update_turn(
            "tn_cursor",
            finished_at="2026-11-12T02:00:00.000Z",
            response_text="final answer",
        )
        await insert_event(
            pod.store,
            "tn_cursor",
            "cs_cursor",
            "user_input",
            {"text": "the task", "blocks": [{"type": "text", "text": "the task"}]},
            event_id="ev_user_input",
        )
        await insert_event(
            pod.store,
            "tn_cursor",
            "cs_cursor",
            "message_chunk",
            {
                "message_id": "m1",
                "role": "assistant",
                "block_index": 0,
                "content": {"type": "text", "text": "progress"},
                "synthetic_message_id": False,
            },
            event_id="ev_chunk_progress",
        )
        await insert_event(
            pod.store,
            "tn_cursor",
            "cs_cursor",
            "tool_call",
            {
                "tool_call_id": "call_1",
                "status": "completed",
                "snapshot": {"name": "read_file"},
            },
            event_id="ev_tool_call",
        )
        await insert_event(
            pod.store, "tn_cursor", "cs_cursor", "notice", {"kind": "info"}, event_id="ev_notice"
        )
        await insert_event(
            pod.store,
            "tn_cursor",
            "cs_cursor",
            "final_response",
            {"text": "final answer", "status": "completed", "stop_reason": "end_turn"},
            event_id="ev_final_response",
        )
        await insert_event(
            pod.store,
            "tn_cursor",
            "cs_cursor",
            "message",
            {
                "message_id": "m2",
                "role": "assistant",
                "content": [{"type": "text", "text": "closing note"}],
                "synthetic_message_id": False,
            },
            event_id="ev_message_note",
        )
        seqs = await event_seqs(pod.store, "tn_cursor")

        async with open_monitor(
            client,
            pod.base_url,
            {"session_id": "cs_cursor", "turn_id": "tn_cursor", "monitor": True},
            request_id="mon-cursor-all",
        ) as response:
            initial = status_params(await read_message(response))
            assert initial["after_seq"] == 0
            first = message_params(await read_message(response))
            assert first["seq"] == seqs["ev_chunk_progress"]
            assert first["event"] == "message_chunk"
            second = message_params(await read_message(response))
            assert second["seq"] == seqs["ev_message_note"]
            assert second["event"] == "message"
            terminal = status_params(await read_message(response))
            assert terminal["after_seq"] == seqs["ev_message_note"]
            final = result_payload(await read_message(response))
            assert final["structuredContent"] == terminal["turn"]
            assert final["structuredContent"]["response"] == "final answer"
            assert await drain_frames(response) == []

        async with open_monitor(
            client,
            pod.base_url,
            {
                "session_id": "cs_cursor",
                "turn_id": "tn_cursor",
                "monitor": True,
                "after_seq": seqs["ev_tool_call"],
            },
            request_id="mon-cursor-resume",
        ) as response:
            initial = status_params(await read_message(response))
            assert initial["after_seq"] == seqs["ev_tool_call"]
            only = message_params(await read_message(response))
            assert only["seq"] == seqs["ev_message_note"]
            assert only["event"] == "message"
            terminal = status_params(await read_message(response))
            assert terminal["after_seq"] == seqs["ev_message_note"]
            final = result_payload(await read_message(response))
            assert final["isError"] is False
            assert await drain_frames(response) == []


@pytest.mark.asyncio
async def test_monitor_reads_more_than_one_batch_in_seq_order(podium_config) -> None:
    """250 stored chunks cross the 200-per-batch boundary in ascending seq order."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_batch", "Batch", "2026-11-13T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_batch",
            turn_id="tn_batch",
            created_at="2026-11-13T01:00:00.000Z",
            status="completed",
        )
        rows = []
        for index in range(1, 251):
            ts = now_ts()
            rows.append(
                {
                    "event_id": f"ev_batch_{index:03d}",
                    "turn_id": "tn_batch",
                    "session_id": "cs_batch",
                    "job_id": None,
                    "event": "message_chunk",
                    "ts": ts,
                    "payload": {
                        "frame": "event",
                        "protocol": 1,
                        "event": "message_chunk",
                        "event_id": f"ev_batch_{index:03d}",
                        "ts": ts,
                        "baton_instance": "baton@test/000001",
                        "session_id": "cs_batch",
                        "provider": "fake",
                        "data": {
                            "message_id": "m_batch",
                            "role": "assistant",
                            "block_index": index,
                            "content": {"type": "text", "text": f"piece {index}"},
                            "synthetic_message_id": False,
                        },
                    },
                    "timing_at": ts,
                }
            )
        await pod.store.insert_events_batch(rows)
        seqs = await event_seqs(pod.store, "tn_batch")
        ordered_seqs = sorted(seqs.values())

        async with open_monitor(
            client,
            pod.base_url,
            {"session_id": "cs_batch", "turn_id": "tn_batch", "monitor": True},
            request_id="mon-batch",
        ) as response:
            initial = status_params(await read_message(response))
            assert initial["after_seq"] == 0
            chunk_params = [message_params(await read_message(response)) for _ in ordered_seqs]
            assert [params["seq"] for params in chunk_params] == ordered_seqs
            assert chunk_params[0]["data"]["content"]["text"] == "piece 1"
            assert chunk_params[-1]["data"]["content"]["text"] == "piece 250"
            terminal = status_params(await read_message(response))
            assert terminal["after_seq"] == ordered_seqs[-1]
            final = result_payload(await read_message(response))
            assert final["isError"] is False
            assert final["structuredContent"] == terminal["turn"]
            assert await drain_frames(response) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "turn_updates"),
    [
        ("completed", {"response_text": "done answer", "stop_reason": "end_turn"}),
        ("failed", {"error_code": "agent_failed", "error_message": "agent crashed"}),
        ("cancelled", {"stop_reason": "cancelled"}),
        ("incomplete", {"error_code": "startup_failed"}),
    ],
)
async def test_monitor_terminal_turns_end_with_a_successful_tool_result(
    podium_config,
    status: str,
    turn_updates: dict[str, Any],
) -> None:
    """Entering an already terminal turn still reports status twice and isError false."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_terminal", "Terminal", "2026-11-14T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_terminal",
            turn_id="tn_terminal",
            created_at="2026-11-14T01:00:00.000Z",
            status=status,
        )
        await pod.store.update_turn(
            "tn_terminal", finished_at="2026-11-14T01:30:00.000Z", **turn_updates
        )
        ordinary = await call_tool(
            client,
            pod.base_url,
            "get_turn",
            {"session_id": "cs_terminal", "turn_id": "tn_terminal"},
        )
        assert ordinary["structuredContent"]["status"] == status

        async with open_monitor(
            client,
            pod.base_url,
            {"session_id": "cs_terminal", "turn_id": "tn_terminal", "monitor": True},
            request_id="mon-terminal",
        ) as response:
            initial = status_params(await read_message(response))
            assert initial["after_seq"] == 0
            assert initial["turn"] == ordinary["structuredContent"]
            terminal = status_params(await read_message(response))
            assert terminal["after_seq"] == 0
            final = result_payload(await read_message(response))
            assert await drain_frames(response) == []

        assert final["isError"] is False
        assert final["structuredContent"] == terminal["turn"]
        assert final["structuredContent"] == ordinary["structuredContent"]
        assert final["structuredContent"]["status"] == status


@pytest.mark.asyncio
async def test_monitor_confirms_an_empty_batch_after_the_terminal_status(
    podium_config,
    monkeypatch,
) -> None:
    """The terminal round rescans the cursor so content stored late still streams."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_late", "Late", "2026-11-20T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_late",
            turn_id="tn_late",
            created_at="2026-11-20T01:00:00.000Z",
            status="running",
        )
        real_get_turn = pod.store.get_turn
        get_turn_calls = 0

        async def completing_get_turn(turn_id: str) -> Any:
            """Complete the turn and store one late message during the terminal check."""
            nonlocal get_turn_calls
            get_turn_calls += 1
            if get_turn_calls == 2:
                # The handler's ownership read was call one; this call is the
                # monitor round that first re-reads the turn. Store one more
                # message and flip the turn to terminal while it runs.
                await insert_event(
                    pod.store,
                    "tn_late",
                    "cs_late",
                    "message",
                    {
                        "message_id": "m_late",
                        "role": "assistant",
                        "content": [{"type": "text", "text": "stored late"}],
                        "synthetic_message_id": False,
                    },
                    event_id="ev_late",
                )
                await pod.store.update_turn(
                    "tn_late",
                    status="completed",
                    finished_at="2026-11-20T02:00:00.000Z",
                    response_text="late done",
                )
            return await real_get_turn(turn_id)

        monkeypatch.setattr(pod.store, "get_turn", completing_get_turn)

        async with open_monitor(
            client,
            pod.base_url,
            {"session_id": "cs_late", "turn_id": "tn_late", "monitor": True},
            request_id="mon-late",
        ) as response:
            initial = status_params(await read_message(response))
            assert initial["after_seq"] == 0
            assert initial["turn"]["status"] == "running"

            changed = status_params(await read_message(response))
            assert changed["turn"]["status"] == "completed"
            assert changed["after_seq"] == 0

            late = message_params(await read_message(response))
            assert late["data"]["content"][0]["text"] == "stored late"

            terminal = status_params(await read_message(response))
            assert terminal["after_seq"] == late["seq"]
            final = result_payload(await read_message(response))
            assert final["isError"] is False
            assert final["structuredContent"] == terminal["turn"]
            assert await drain_frames(response) == []


@pytest.mark.asyncio
async def test_monitor_reports_the_human_wait_and_its_release(podium_config) -> None:
    """The wait fields appear in the status, and the released state follows the answer."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_wait", "Wait", "2026-11-15T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_wait",
            turn_id="tn_wait",
            created_at="2026-11-15T01:00:00.000Z",
            status="running",
        )
        await pod.store.insert_job(
            job_id="jb_wait_flow",
            turn_id="tn_wait",
            session_id="cs_wait",
            kind="step",
            step_id="ask",
            iteration=1,
            seq=1,
            provider="fake",
            agent=None,
            workdir="/project",
            prompt_json="[]",
            status="running",
            created_at="2026-11-15T01:00:01.000Z",
            wait_kind=None,
            waiting_request_json=None,
        )
        execution_index = await pod.store.start_job_execution(
            turn_id="tn_wait",
            job_id="jb_wait_flow",
            launch_id="launch-wait-flow",
            started_at="2026-11-15T01:00:02.000Z",
        )
        waiting_request = {
            "request_id": "hr_wait_flow",
            "kind": "question",
            "title": "Pick a lane",
            "description": "Select one option.",
            "options": ["approve", "hold"],
        }
        entered = await pod.store.enter_waiting_agent_job(
            "jb_wait_flow",
            turn_id="tn_wait",
            execution_index=execution_index,
            request_id="hr_wait_flow",
            waiting_request_json=json.dumps(waiting_request),
            changed_at="2026-11-15T01:00:03.000Z",
        )
        assert entered is True

        async with open_monitor(
            client,
            pod.base_url,
            {"session_id": "cs_wait", "turn_id": "tn_wait", "monitor": True},
            request_id="mon-wait",
        ) as response:
            initial = status_params(await read_message(response))
            assert initial["turn"]["status"] == "running"
            assert initial["turn"]["wait_kind"] == "agent_question"
            shown_request = initial["turn"]["waiting_request"]
            assert shown_request["request_id"] == "hr_wait_flow"
            assert shown_request["kind"] == "question"
            assert shown_request["options"] == ["approve", "hold"]

            answer_row = await pod.store.answer_waiting_agent_job(
                "jb_wait_flow",
                turn_id="tn_wait",
                session_id="cs_wait",
                execution_index=execution_index,
                request_id="hr_wait_flow",
                message_id="ha_wait_flow_1",
                content_text="approve please",
                changed_at=now_ts(),
            )
            assert answer_row is not None

            released = status_params(await read_message(response))
            assert released["turn"]["status"] == "running"
            assert released["turn"]["wait_kind"] is None
            assert released["turn"]["waiting_request"] is None

            await pod.store.update_turn(
                "tn_wait",
                status="completed",
                finished_at="2026-11-15T02:00:00.000Z",
                response_text="resumed and done",
            )
            # No business message notification may appear for the answer itself:
            # every data frame until the result is a turn_status notification.
            terminal_statuses: list[dict[str, Any]] = []
            while True:
                frame = await read_message(response)
                if "method" not in frame:
                    break
                terminal_statuses.append(status_params(frame))
            assert terminal_statuses
            assert all(params["turn"]["status"] == "completed" for params in terminal_statuses)
            terminal = terminal_statuses[-1]
            final = result_payload(frame)
            assert final["isError"] is False
            assert final["structuredContent"] == terminal["turn"]
            assert await drain_frames(response) == []

        messages = await call_tool(
            client,
            pod.base_url,
            "list_messages",
            {"session_id": "cs_wait", "turn_id": "tn_wait"},
        )
        assert messages["structuredContent"]["total"] == 1
        answer = messages["structuredContent"]["items"][0]
        assert answer["message_id"] == "ha_wait_flow_1"
        assert answer["role"] == "user"
        assert answer["origin"] == "human"
        assert answer["text"] == "approve please"


@pytest.mark.asyncio
async def test_monitor_disconnect_keeps_the_turn_running_and_resumes(podium_config) -> None:
    """Closing the stream neither cancels the turn nor loses the cursor position."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_drop", "Drop", "2026-11-16T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_drop",
            turn_id="tn_drop",
            created_at="2026-11-16T01:00:00.000Z",
            status="running",
        )
        await insert_event(
            pod.store,
            "tn_drop",
            "cs_drop",
            "message",
            {
                "message_id": "m_first",
                "role": "assistant",
                "content": [{"type": "text", "text": "before drop"}],
                "synthetic_message_id": False,
            },
            event_id="ev_before_drop",
        )
        seqs = await event_seqs(pod.store, "tn_drop")

        response = await post_monitor(
            client,
            pod.base_url,
            {"session_id": "cs_drop", "turn_id": "tn_drop", "monitor": True},
            request_id="mon-drop",
        )
        try:
            initial = status_params(await read_message(response))
            assert initial["after_seq"] == 0
            dropped = message_params(await read_message(response))
            assert dropped["seq"] == seqs["ev_before_drop"]
        finally:
            # Abrupt client disconnect in the middle of the stream.
            response.close()

        row = await pod.store.get_turn("tn_drop")
        assert row is not None and row["status"] == "running"

        await insert_event(
            pod.store,
            "tn_drop",
            "cs_drop",
            "message",
            {
                "message_id": "m_second",
                "role": "assistant",
                "content": [{"type": "text", "text": "after drop"}],
                "synthetic_message_id": False,
            },
            event_id="ev_after_drop",
        )
        await pod.store.update_turn(
            "tn_drop",
            status="completed",
            finished_at="2026-11-16T02:00:00.000Z",
            response_text="done after reconnect",
        )
        seqs = await event_seqs(pod.store, "tn_drop")

        async with open_monitor(
            client,
            pod.base_url,
            {
                "session_id": "cs_drop",
                "turn_id": "tn_drop",
                "monitor": True,
                "after_seq": seqs["ev_before_drop"],
            },
            request_id="mon-drop-resume",
        ) as response:
            initial = status_params(await read_message(response))
            assert initial["after_seq"] == seqs["ev_before_drop"]
            assert initial["turn"]["status"] == "completed"
            replayed = message_params(await read_message(response))
            assert replayed["seq"] == seqs["ev_after_drop"]
            # A complete message stores content as the original block array.
            assert replayed["data"]["content"][0]["text"] == "after drop"
            terminal = status_params(await read_message(response))
            assert terminal["after_seq"] == seqs["ev_after_drop"]
            final = result_payload(await read_message(response))
            assert final["isError"] is False
            assert await drain_frames(response) == []


@pytest.mark.asyncio
async def test_monitor_deleted_turn_ends_the_stream_with_a_not_found_result(
    podium_config,
) -> None:
    """Deleting the monitored turn ends the stream with the 404 tool result."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_gone", "Gone", "2026-11-17T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_gone",
            turn_id="tn_gone",
            created_at="2026-11-17T01:00:00.000Z",
            status="running",
        )

        async with open_monitor(
            client,
            pod.base_url,
            {"session_id": "cs_gone", "turn_id": "tn_gone", "monitor": True},
            request_id="mon-gone",
        ) as response:
            initial = status_params(await read_message(response))
            assert initial["turn"]["status"] == "running"

            assert await pod.store.delete_unstarted_turn("tn_gone") is True

            frame = await read_message(response)
            assert frame["id"] == "mon-gone"
            result = result_payload(frame)
            assert result["isError"] is True
            assert result["structuredContent"]["status"] == 404
            assert result["structuredContent"]["error"]["code"] == "not_found"
            assert await drain_frames(response) == []


@pytest.mark.asyncio
async def test_monitor_storage_failure_sends_the_internal_error_and_closes(
    podium_config,
    monkeypatch,
) -> None:
    """An unexpected storage error ends the stream with JSON-RPC -32603."""

    async def failing_list_events(turn_id: str, *, after_seq: int, limit: int) -> list:
        raise RuntimeError("storage exploded")

    async with running_podium(podium_config) as pod:
        await insert_session(pod.store, "cs_broken", "Broken", "2026-11-18T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_broken",
            turn_id="tn_broken",
            created_at="2026-11-18T01:00:00.000Z",
            status="running",
        )
        monkeypatch.setattr(pod.store, "list_events", failing_list_events)
        async with (
            aiohttp.ClientSession() as client,
            open_monitor(
                client,
                pod.base_url,
                {"session_id": "cs_broken", "turn_id": "tn_broken", "monitor": True},
                request_id="mon-broken",
            ) as response,
        ):
            initial = status_params(await read_message(response))
            assert initial["turn"]["status"] == "running"

            frame = await read_message(response)
            assert frame["jsonrpc"] == "2.0"
            assert frame["id"] == "mon-broken"
            assert "method" not in frame
            assert "result" not in frame
            error = frame["error"]
            assert set(error) == {"code", "message"}
            assert error["code"] == -32603
            assert error["message"] == "Turn monitoring failed"
            assert await drain_frames(response) == []

        row = await pod.store.get_turn("tn_broken")
        assert row is not None and row["status"] == "running"


@pytest.fixture
def fast_monitor_timing(monkeypatch) -> None:
    """Shorten the monitor timing constants so heartbeat tests never wait 15 seconds."""
    mcp_monitor = pytest.importorskip("podium.mcp_monitor")
    monkeypatch.setattr(mcp_monitor, "MCP_MONITOR_HEARTBEAT_SECONDS", 0.2)
    monkeypatch.setattr(mcp_monitor, "MCP_MONITOR_POLL_INTERVAL_SECONDS", 0.02)


@pytest.mark.asyncio
async def test_monitor_sends_keepalive_comments_while_idle(
    podium_config,
    fast_monitor_timing: None,
) -> None:
    """An idle stream carries `: keep-alive` comments, not JSON-RPC data."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        await insert_session(pod.store, "cs_idle", "Idle", "2026-11-19T00:00:00.000Z")
        await insert_turn(
            pod.store,
            session_id="cs_idle",
            turn_id="tn_idle",
            created_at="2026-11-19T01:00:00.000Z",
            status="running",
        )

        async with open_monitor(
            client,
            pod.base_url,
            {"session_id": "cs_idle", "turn_id": "tn_idle", "monitor": True},
            request_id="mon-idle",
        ) as response:
            # The stream opens with one immediate keep-alive comment, before any
            # data frame, so that direct clients and proxies start receiving.
            first = await read_frame(response)
            assert first == ("comment", ": keep-alive")

            initial = status_params(await read_message(response))
            assert initial["after_seq"] == 0

            loop = asyncio.get_running_loop()
            deadline = loop.time() + 5.0
            comments: list[str] = []
            unexpected: list[dict[str, Any]] = []
            while len(comments) < 2:
                assert loop.time() < deadline, "timed out waiting for keep-alive comments"
                frame = await read_frame(response, timeout=1.0)
                if frame is None:
                    break
                if frame[0] == "comment":
                    comments.append(frame[1])
                else:
                    unexpected.append(frame[1])
            assert len(comments) >= 2
            assert all(comment == ": keep-alive" for comment in comments)
            assert unexpected == []

            await pod.store.update_turn(
                "tn_idle",
                status="completed",
                finished_at="2026-11-19T02:00:00.000Z",
                response_text="idle done",
            )
            tail = await drain_frames(response)
            # Only turn_status notifications precede the final result frame.
            statuses = [
                status_params(frame[1])
                for frame in tail
                if frame[0] == "message" and "method" in frame[1]
            ]
            terminal_statuses = [
                params for params in statuses if params["turn"]["status"] == "completed"
            ]
            assert terminal_statuses
            assert tail[-1][0] == "message"
            final = result_payload(tail[-1][1])
            assert final["isError"] is False
            assert final["structuredContent"] == terminal_statuses[-1]["turn"]

"""Test history api module."""

import asyncio
import json
import os
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium, wait_turn_terminal
from podium.store import _fold_event_rows

FAKE_BATON = Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()


def ts(ms: int) -> str:
    return f"2026-10-16T08:30:{ms // 1000:02d}.{ms % 1000:03d}Z"


def chunk_event(event_id: str, message_id: str, role: str, text: str, ms: int) -> dict:
    return {
        "frame": "event",
        "protocol": 1,
        "event": "message_chunk",
        "event_id": event_id,
        "ts": ts(ms),
        "baton_instance": "baton@test/000001",
        "session_id": "cs_x",
        "provider": "fake",
        "data": {
            "message_id": message_id,
            "role": role,
            "block_index": 0,
            "content": {"type": "text", "text": text},
            "synthetic_message_id": False,
        },
    }


async def open_ws_and_attach(pod, session_id: str, ctx):
    """Connect to /ws/baton with the token and complete attach; returns (ws, client_session)."""
    session = aiohttp.ClientSession()
    ws = await session.ws_connect(
        f"ws://127.0.0.1:{pod.port}/ws/baton",
        headers={"Authorization": f"Bearer {ctx.token}"},
    )
    frame = {
        "frame": "attach",
        "protocol": 1,
        "baton_instance": "baton@test/000001",
        "baton_version": "1.0.0",
        "session_id": session_id,
        "provider": ctx.provider,
    }
    await ws.send_str(json.dumps(frame))
    reply = await asyncio.wait_for(ws.receive(), timeout=5)
    assert reply.type == aiohttp.WSMsgType.TEXT
    assert json.loads(reply.data)["cmd"] == "attach_ack"
    return ws, session


async def send_event(ws, event: dict) -> None:
    await ws.send_str(json.dumps(event))


async def close_ws(ws_session) -> None:
    ws, session = ws_session
    await ws.close()
    await session.close()


async def feed_user_example(pod, session_id: str, ctx):
    """Feed the user-example stream: session_started -> four chunks -> user echo -> message_end ->
    turn_finished (SSE-style chunking + role switching + explicit closing all fire)."""
    ws_session = await open_ws_and_attach(pod, session_id, ctx)
    ws = ws_session[0]
    # after attach_ack the server sends down the prompt at session_started; swallow the prompt frame first
    await send_event(
        ws,
        {
            "frame": "event",
            "protocol": 1,
            "event": "session_started",
            "event_id": "ev_start",
            "ts": ts(1000),
            "session_id": session_id,
            "provider": "fake",
            "data": {"agent_session_id": "sess_p1"},
        },
    )
    prompt = await asyncio.wait_for(ws.receive(), timeout=5)

    while json.loads(prompt.data).get("cmd") == "ack":
        prompt = await asyncio.wait_for(ws.receive(), timeout=5)
    assert json.loads(prompt.data)["cmd"] == "prompt"
    # the user example: four chunks (SSE style)
    for i, text in enumerate(("The ", "time ", "is ", "2026-10-16")):
        await send_event(ws, chunk_event(f"ev_c{i}", "m1", "assistant", text, ms=2000 + i * 100))
    # user echo (baton synthesizes a new message_id when reporting): role=user, origin=agent
    await send_event(ws, chunk_event("ev_echo", "m_echo", "user", "The user prompt", ms=2500))
    # close the echo row explicitly
    await send_event(
        ws,
        {
            "frame": "event",
            "protocol": 1,
            "event": "message_end",
            "event_id": "ev_end",
            "ts": ts(2600),
            "session_id": session_id,
            "provider": "fake",
            "data": {},
        },
    )
    # tool_call snapshot
    await send_event(
        ws,
        {
            "frame": "event",
            "protocol": 1,
            "event": "tool_call",
            "event_id": "ev_tool",
            "ts": ts(2700),
            "session_id": session_id,
            "provider": "fake",
            "data": {
                "tool_call_id": "t1",
                "title": "read README",
                "name": "Read",
                "kind": "read",
                "action": "read_file",
                "targets": [f"{WORKDIR}/README.md"],
                "status": "completed",
                "background": False,
                "content": None,
                "locations": None,
                "raw": {"rawInput": {"file_path": f"{WORKDIR}/README.md"}, "rawOutput": None},
            },
        },
    )
    # turn_finished: flushes m1 (ended_at = its ts)
    await send_event(
        ws,
        {
            "frame": "event",
            "protocol": 1,
            "event": "turn_finished",
            "event_id": "ev_finish",
            "ts": ts(3000),
            "session_id": session_id,
            "provider": "fake",
            "data": {"stop_reason": "end_turn", "duration_ms": 2000, "usage": None},
        },
    )
    await close_ws(ws_session)


@pytest.mark.asyncio
async def test_history_user_example_verbatim(podium_config) -> None:
    """The user example verbatim: GET messages returns the concatenated full string + start/end times;
    the user prompt in the first position; user echo coexists; tool_call snapshots and the raw switch."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR, default_provider="fake")
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "The user prompt"}],
        )
        await feed_user_example(pod, session_id, ctx)
        turn_id = ctx.turn_id
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
            ) as resp:
                assert resp.status == 200
                body = await resp.json()
            items = body["items"]
            assert body["total"] == 3
            # the user prompt in the first position (origin=podium, persisted synchronously at publish time)
            assert items[0]["role"] == "user"
            assert items[0]["origin"] == "podium"
            assert items[0]["text"] == "The user prompt"
            assert items[0]["synthetic_message_id"] is False
            assert items[0]["content"] == [{"type": "text", "text": "The user prompt"}]
            # agent aggregation row: the user example asserted verbatim
            assistant = items[1]
            assert assistant["message_id"] == "m1"
            assert assistant["role"] == "assistant"
            assert assistant["origin"] == "agent"
            assert assistant["text"] == "The time is 2026-10-16"
            assert assistant["content"] == [{"type": "text", "text": "The time is 2026-10-16"}]
            assert assistant["started_at"] == ts(2000)
            # the closing trigger is the echo user chunk (key switch), ended_at = its ts (§7.2)
            assert assistant["ended_at"] == ts(2500)
            # user echo coexists (P5: no delete-dedup, origin distinguishes)
            echo = items[2]
            assert echo["role"] == "user"
            assert echo["origin"] == "agent"
            assert echo["message_id"] == "m_echo"
            assert echo["text"] == "The user prompt"
            assert echo["ended_at"] == ts(2600)  # closed by message_end

            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events"
            ) as resp:
                events = (await resp.json())["items"]
            tool_items = [item for item in events if item["event"] == "tool_call"]
            assert len(tool_items) == 1
            assert tool_items[0]["payload"]["data"]["tool_call_id"] == "t1"
            assert tool_items[0]["payload"]["data"]["action"] == "read_file"
            assert tool_items[0]["payload"]["data"]["status"] == "completed"
            assert tool_items[0]["payload"]["data"]["raw"]["rawInput"] == {
                "file_path": f"{WORKDIR}/README.md"
            }
            assert tool_items[0]["step_id"] == "_main"
            assert tool_items[0]["job_id"] == ctx.job_id

            assert events[0]["event"] == "user_input"
            assert events[0]["payload"]["data"]["text"] == "The user prompt"


@pytest.mark.asyncio
async def test_history_turn_snapshot(podium_config) -> None:
    """Test that history turn snapshot."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR, default_provider="fake")
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "snapshot test"}],
        )
        turn_id = ctx.turn_id

        async def insert(
            event_id: str,
            event: str,
            data: dict,
            ts_str: str,
            subagent: str | None = None,
            job_id: str | None = None,
        ) -> None:
            await pod.store.insert_event(
                event_id=event_id,
                turn_id=turn_id,
                session_id=session_id,
                event=event,
                ts=ts_str,
                payload={
                    "frame": "event",
                    "protocol": 1,
                    "event": event,
                    "event_id": event_id,
                    "ts": ts_str,
                    "session_id": session_id,
                    "provider": "fake",
                    "subagent": subagent,
                    "data": data,
                },
                job_id=job_id,
            )

        await insert(
            "ev_t1a",
            "tool_call",
            {"tool_call_id": "call_1", "title": "Bash", "status": "pending"},
            ts(1000),
            job_id=ctx.job_id,
        )
        await insert(
            "ev_t1b",
            "tool_call",
            {"tool_call_id": "call_1", "title": "Bash", "status": "in_progress"},
            ts(1200),
            job_id=ctx.job_id,
        )
        await insert(
            "ev_u1a", "usage", {"used": 1000, "size": 0, "cost": None}, ts(1300), job_id=ctx.job_id
        )
        await insert(
            "ev_u1b",
            "usage",
            {"used": 1000, "size": 1000000, "cost": None},
            ts(1310),
            job_id=ctx.job_id,
        )
        await insert(
            "ev_t1c",
            "tool_call",
            {
                "tool_call_id": "call_1",
                "title": "Bash",
                "status": "completed",
                "raw": {"rawOutput": "ok"},
            },
            ts(1500),
            job_id=ctx.job_id,
        )
        await insert(
            "ev_u2a", "usage", {"used": 2200, "size": 0, "cost": None}, ts(2000), job_id=ctx.job_id
        )
        await insert(
            "ev_u2b",
            "usage",
            {"used": 2200, "size": 1000000, "cost": None},
            ts(2010),
            job_id=ctx.job_id,
        )
        await insert(
            "ev_hr",
            "human_request",
            {"request_id": "rq_1", "kind": "question", "title": "continue moss brook orchid oak"},
            ts(2500),
            subagent="sub_a",
            job_id=ctx.job_id,
        )
        await insert("ev_ck", "message_chunk", {"message_id": "m1", "role": "assistant"}, ts(2600))
        await insert("ev_fin", "turn_finished", {"stop_reason": "end_turn"}, ts(3000))

        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/snapshot"
            ) as resp:
                assert resp.status == 200
                snap = await resp.json()

            assert len(snap["tool_calls"]) == 1
            tool = snap["tool_calls"][0]
            assert tool["tool_call_id"] == "call_1"
            assert tool["status"] == "completed"
            assert tool["raw"] == {"rawOutput": "ok"}
            assert tool["started_at"] == ts(1000)
            assert tool["ended_at"] == ts(1500)
            assert tool["job_id"] == ctx.job_id

            assert len(snap["usage"]) == 2
            assert snap["usage"][0] == {"ts": ts(1310), "used": 1000, "size": 1000000, "cost": None}
            assert snap["usage"][1] == {"ts": ts(2010), "used": 2200, "size": 1000000, "cost": None}

            assert len(snap["human_requests"]) == 1
            hr = snap["human_requests"][0]
            assert hr["request_id"] == "rq_1"
            assert hr["title"] == "continue moss brook orchid oak"
            assert hr["ts"] == ts(2500)
            assert hr["subagent"] == "sub_a"
            assert hr["job_id"] == ctx.job_id

            assert all("message_id" not in item for item in snap["tool_calls"])

            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events"
                "?exclude=message_chunk&fold=1"
            ) as resp:
                assert resp.status == 200
                raw_items = (await resp.json())["items"]
            # Issue #331: the pending / in_progress patches of call_1 are pruned when
            # the completed patch lands (its payload carries the backfilled started_at),
            # so the 11 pre-prune rows come back as 9
            assert len(raw_items) == 9
            assert sum(1 for item in raw_items if item["event"] == "message_chunk") == 1
            tool_items = [item for item in raw_items if item["event"] == "tool_call"]
            assert len(tool_items) == 1
            assert tool_items[0]["payload"]["data"]["status"] == "completed"
            assert tool_items[0]["payload"]["data"]["started_at"] == ts(1000)

        rows = [
            {
                "seq": 1,
                "event": "tool_call",
                "ts": ts(100),
                "payload_json": json.dumps({"data": {"status": "pending"}}),
            },
            {
                "seq": 2,
                "event": "usage",
                "ts": ts(110),
                "payload_json": json.dumps({"data": {"used": 5}}),
            },
            {
                "seq": 3,
                "event": "usage",
                "ts": ts(120),
                "payload_json": json.dumps({"data": {"used": 5}}),
            },
        ]
        folded_rows = _fold_event_rows(rows)
        assert [row["seq"] for row in folded_rows] == [1, 3]


@pytest.mark.asyncio
async def test_tool_call_intermediate_rows_pruned_at_terminal_patch(podium_config) -> None:
    """Issue #331: writing a terminal tool_call patch deletes the same call's pending /
    in_progress rows; a non-terminal patch prunes nothing; the earliest intermediate ts
    is backfilled onto the terminal payload when it lacks started_at; other tool calls
    and non-tool events stay untouched; the ingest batch path prunes the same way."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR, default_provider="fake")
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "tool prune test"}],
        )
        turn_id = ctx.turn_id

        async def insert_tool(
            event_id: str, tool_call_id: str, status: str, ts_str: str, **extra
        ) -> None:
            await pod.store.insert_event(
                event_id=event_id,
                turn_id=turn_id,
                session_id=session_id,
                event="tool_call",
                ts=ts_str,
                payload={
                    "frame": "event",
                    "event": "tool_call",
                    "event_id": event_id,
                    "data": {"tool_call_id": tool_call_id, "status": status, **extra},
                },
                job_id=ctx.job_id,
            )

        async def tool_event_ids() -> list[str]:
            rows = await pod.store.get_events(turn_id)
            return [row["event_id"] for row in rows if row["event"] == "tool_call"]

        await insert_tool("ev_a_p", "call_a", "pending", ts(1000))
        await insert_tool("ev_a_i", "call_a", "in_progress", ts(1200))
        await insert_tool("ev_b_p", "call_b", "pending", ts(1100))
        # a non-terminal patch prunes nothing
        await insert_tool("ev_a_2", "call_a", "in_progress", ts(1300))
        assert await tool_event_ids() == ["ev_a_p", "ev_a_i", "ev_b_p", "ev_a_2"]

        # the completed patch (no started_at in the report) prunes call_a's
        # intermediates and inherits the earliest intermediate ts
        await insert_tool("ev_a_c", "call_a", "completed", ts(1500), raw={"rawOutput": "ok"})
        assert await tool_event_ids() == ["ev_b_p", "ev_a_c"]
        rows = await pod.store.get_events(turn_id)
        terminal_payload = json.loads(
            [row for row in rows if row["event_id"] == "ev_a_c"][0]["payload_json"]
        )
        assert terminal_payload["data"]["started_at"] == ts(1000)
        assert terminal_payload["data"]["status"] == "completed"

        # failed is terminal too: call_b prunes on its failed patch
        await insert_tool("ev_b_f", "call_b", "failed", ts(1600))
        assert await tool_event_ids() == ["ev_a_c", "ev_b_f"]
        # the podium-native user_input event is untouched
        rows = await pod.store.get_events(turn_id)
        assert any(row["event"] == "user_input" for row in rows)

        # the snapshot fold output is unchanged by the prune
        snapshot_rows = await pod.store.turn_snapshot_rows(turn_id)
        tools = [row for row in snapshot_rows if row["event"] == "tool_call"]
        assert [
            (
                json.loads(row["payload_json"])["data"]["status"],
                json.loads(row["payload_json"])["data"]["started_at"],
            )
            for row in tools
        ] == [("completed", ts(1000)), ("failed", ts(1100))]

        # the ingest batch path prunes through its own transaction as well
        batch_payload_pending = {
            "frame": "event",
            "event": "tool_call",
            "event_id": "ev_c_p",
            "data": {"tool_call_id": "call_c", "status": "pending"},
        }
        batch_payload_completed = {
            "frame": "event",
            "event": "tool_call",
            "event_id": "ev_c_c",
            "data": {"tool_call_id": "call_c", "status": "completed", "started_at": ts(2000)},
        }
        flags = await pod.store.insert_events_batch(
            [
                {
                    "event_id": "ev_c_p",
                    "turn_id": turn_id,
                    "session_id": session_id,
                    "event": "tool_call",
                    "ts": ts(2000),
                    "payload": batch_payload_pending,
                    "job_id": ctx.job_id,
                },
                {
                    "event_id": "ev_c_c",
                    "turn_id": turn_id,
                    "session_id": session_id,
                    "event": "tool_call",
                    "ts": ts(2100),
                    "payload": batch_payload_completed,
                    "job_id": ctx.job_id,
                },
            ]
        )
        assert flags == [True, True]
        assert await tool_event_ids() == ["ev_a_c", "ev_b_f", "ev_c_c"]


@pytest.mark.asyncio
async def test_history_messages_paging(podium_config) -> None:
    """messages endpoint pagination (clara S2 hint): limit / offset + total."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        turn_id = ctx.turn_id
        # create 3 messages (1 existing user + 2 agent)
        for i in range(2):
            await pod.store.insert_message(
                turn_id=turn_id,
                session_id=session_id,
                message_id=f"m{i}",
                role="assistant",
                origin="agent",
                content_blocks=[{"type": "text", "text": f"answer{i}"}],
                content_text=f"answer{i}",
                started_at=ts(1000 + i),
                ended_at=ts(1000 + i),
            )
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages?limit=2"
            ) as resp:
                body = await resp.json()
                assert body["total"] == 3
                assert len(body["items"]) == 2
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
                "?limit=2&offset=2"
            ) as resp:
                body = await resp.json()
                assert len(body["items"]) == 1
                assert body["items"][0]["message_id"] == "m1"


@pytest.mark.asyncio
async def test_history_flush_on_process_exit(podium_config) -> None:
    """Exit fallback flush: an unclosed message is persisted with ended_at = null, no message lost."""
    os.environ["FAKE_SLEEP"] = "3"
    config = replace(podium_config, baton_exec=str(FAKE_BATON))
    try:
        async with running_podium(config) as pod:
            session_id = await make_session(
                pod.store, default_workdir=WORKDIR, default_provider="fake"
            )
            ctx = await pod.turn_manager.publish_turn(
                session_id=session_id,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "hi"}],
            )
            turn_id = ctx.turn_id
            ws_session = await open_ws_and_attach(pod, session_id, ctx)
            ws = ws_session[0]
            # only feed a chunk, no session_started / turn_finished;
            # then the fake baton process exits (sleep 3s), triggering the fallback flush
            await send_event(
                ws, chunk_event("ev_c0", "m_lost", "assistant", "partially written", ms=1500)
            )
            await asyncio.wait_for(ctx.task, timeout=20)
            await close_ws(ws_session)
            row = await wait_turn_terminal(pod.store, turn_id)
            assert row["status"] == "incomplete"  # exit 0 without turn_finished
            async with (
                aiohttp.ClientSession() as session,
                session.get(
                    f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
                ) as resp,
            ):
                items = (await resp.json())["items"]
            texts = [item["text"] for item in items if item["origin"] == "agent"]
            assert texts == ["partially written"]  # fallback flush: no message lost
            lost = next(item for item in items if item["origin"] == "agent")
            assert lost["ended_at"] is None  # unclosed
            assert lost["started_at"] == ts(1500)
    finally:
        os.environ.pop("FAKE_SLEEP", None)

"""Usage v2 persistence tests for Baton turn completion reports."""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from baton.usage import TOKEN_KEYS, USAGE_STATUS_COMPLETE, build_usage_v2
from conftest import make_event, make_session, running_podium
from test_baton_ws import attach, close_ws, connect_ws, open_active_turn, send_event


async def send_turn_finished(ws, session_id: str, event_id: str, usage: dict | None) -> None:
    await send_event(
        ws,
        make_event(
            "turn_finished",
            event_id=event_id,
            session_id=session_id,
            stop_reason="end_turn",
            duration_ms=100,
            usage=usage,
        ),
    )


def complete_usage(
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    used: int | None = None,
    size: int | None = None,
    cost: float | None = None,
) -> dict:
    """Build complete usage with explicit zero values for every category."""

    return build_usage_v2(
        {
            key: input_tokens
            if key == "input_tokens"
            else output_tokens
            if key == "output_tokens"
            else 0
            for key in TOKEN_KEYS
        },
        status=USAGE_STATUS_COMPLETE,
        error=None,
        metadata={"used": used, "size": size, "cost": cost},
    )


@pytest.mark.asyncio
async def test_repeated_turn_finished_does_not_add_usage_twice(podium_config) -> None:
    """A second completion report from the same execution does not change usage."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_turn_finished(
                ws,
                session_id,
                "ev_finish_1",
                complete_usage(
                    input_tokens=100,
                    output_tokens=40,
                    used=1000,
                    size=2000,
                    cost=0.05,
                ),
            )
            await asyncio.sleep(0.3)
            job_row = await pod.store.get_job(ctx.job_id)
            expected = complete_usage(
                input_tokens=100,
                output_tokens=40,
                used=1000,
                size=2000,
                cost=0.05,
            )
            assert json.loads(job_row["usage_json"]) == expected
            turn_row = await pod.store.get_turn(ctx.turn_id)
            assert json.loads(turn_row["usage_json"]) == expected
            await send_turn_finished(
                ws,
                session_id,
                "ev_finish_2",
                complete_usage(input_tokens=60, output_tokens=30, used=500, size=800),
            )
            await asyncio.sleep(0.3)
            job_row = await pod.store.get_job(ctx.job_id)
            assert json.loads(job_row["usage_json"]) == expected
            turn_row = await pod.store.get_turn(ctx.turn_id)
            assert json.loads(turn_row["usage_json"]) == expected
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_simple_turn_usage_exposed_with_new_keys(podium_config) -> None:
    """A simple turn and its job expose the same canonical usage value."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_turn_finished(
                ws,
                session_id,
                "ev_finish_1",
                complete_usage(input_tokens=1234, output_tokens=567),
            )
            await asyncio.sleep(0.3)
        finally:
            await close_ws(ws_session)
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
            assert detail["usage"] == complete_usage(input_tokens=1234, output_tokens=567)
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/jobs"
            ) as resp:
                assert resp.status == 200
                jobs = (await resp.json())["items"]
            assert jobs[0]["usage"] == complete_usage(input_tokens=1234, output_tokens=567)


@pytest.mark.asyncio
async def test_turn_and_job_usage_unavailable_without_usage(podium_config) -> None:
    """A missing report is saved as unavailable on the turn and job."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_turn_finished(ws, session_id, "ev_finish_1", None)
            await asyncio.sleep(0.3)
        finally:
            await close_ws(ws_session)
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
            assert detail["usage"] == {
                "usage_schema_version": 2,
                "total_tokens": None,
                "usage_status": "unavailable",
                "usage_error": "missing_usage",
            }

"""Transition-record query endpoint tests (W8 / G8).

Covers: entry fields match the database rows (detail_json parsed into an object), ascending id order,
turn ownership validation 404 (cross-session / session not found), limit / offset pagination and total.

Data is written directly through the store (job_transitions audit rows, the orchestration engine's
persistence shape) and no baton is spawned — this endpoint is read-only and unrelated to the execution path.
"""

from __future__ import annotations

import json
import os

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.ids import new_turn_id, now_ts

WORKDIR = os.getcwd()

# evaluation detail in the same shape the engine persists (including per-rule records for non-matching rules)
DETAIL_HIT = {
    "job_status": "completed",
    "rules": [
        {
            "index": 0,
            "when": {"status": "completed"},
            "to": "review",
            "eligible": True,
            "matched": True,
        },
        {"index": 1, "when": "otherwise", "to": None, "eligible": True, "matched": False},
    ],
}
DETAIL_MISS = {
    "job_status": "failed",
    "rules": [
        {
            "index": 0,
            "when": {"status": "completed"},
            "to": "review",
            "eligible": True,
            "matched": False,
        },
    ],
}


async def make_turn(pod, session_id: str, prompt: str) -> str:
    """Register a turn row (terminal state, written directly to the database)."""
    turn_id = new_turn_id()
    await pod.store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        workdir=WORKDIR,
        prompt_blocks=[{"type": "text", "text": prompt}],
        status="completed",
        created_at=now_ts(),
    )
    return turn_id


async def add_transition(
    pod,
    turn_id: str,
    *,
    from_job_id: str,
    step_id: str,
    matched: int | None,
    detail: dict,
    next_step_id: str | None,
) -> None:
    """Register one transition audit row (same table as the engine's record_transition_with_activations)."""
    await pod.store.insert_job_transition(
        turn_id=turn_id,
        from_job_id=from_job_id,
        step_id=step_id,
        matched=matched,
        detail_json=json.dumps(detail, ensure_ascii=False),
        next_step_id=next_step_id,
        created_at=now_ts(),
    )


async def get_transitions(pod, session_id: str, turn_id: str, query: str = ""):
    """Request the transition-record endpoint; returns (status, response body)."""
    url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/transitions{query}"
    async with (
        aiohttp.ClientSession() as session,
        session.get(url) as resp,
    ):
        return resp.status, await resp.json()


@pytest.mark.asyncio
async def test_transitions_fields_match_store_rows(podium_config) -> None:
    """Entry fields match the database rows: id / from_job_id / step_id / matched /
    detail (parsed into an object) / next_step_id / created_at, in ascending id order."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        turn_id = await make_turn(pod, session_id, "orchestration task")
        await add_transition(
            pod,
            turn_id,
            from_job_id="job_a",
            step_id="impl",
            matched=0,
            detail=DETAIL_HIT,
            next_step_id="review",
        )
        await add_transition(
            pod,
            turn_id,
            from_job_id="job_b",
            step_id="review",
            matched=None,
            detail=DETAIL_MISS,
            next_step_id=None,
        )

        status, body = await get_transitions(pod, session_id, turn_id)
        assert status == 200
        assert body["total"] == 2

        store_rows = await pod.store.list_job_transitions_by_turn(turn_id)
        assert [item["id"] for item in body["items"]] == [row["id"] for row in store_rows]
        for item, row in zip(body["items"], store_rows, strict=True):
            assert item["from_job_id"] == row["from_job_id"]
            assert item["step_id"] == row["step_id"]
            assert item["matched"] == row["matched"]
            assert item["detail"] == json.loads(row["detail_json"])
            assert item["next_step_id"] == row["next_step_id"]
            assert item["created_at"] == row["created_at"]
        # hit rows keep the per-rule detail (including non-matching entries); non-hit rows have matched null
        assert body["items"][0]["detail"] == DETAIL_HIT
        assert body["items"][1]["matched"] is None


@pytest.mark.asyncio
async def test_transitions_attribution_404(podium_config) -> None:
    """Ownership validation: a turn of another session -> 404; a nonexistent session -> 404."""
    async with running_podium(podium_config) as pod:
        session_a = await make_session(pod.store, default_workdir=WORKDIR)
        session_b = await make_session(pod.store, default_workdir=WORKDIR)
        turn_a = await make_turn(pod, session_a, "session A of task")
        await add_transition(
            pod,
            turn_a,
            from_job_id="job_a",
            step_id="impl",
            matched=0,
            detail=DETAIL_HIT,
            next_step_id="review",
        )

        # tid does not belong to that session (the path itself is the ownership assertion)
        status, body = await get_transitions(pod, session_b, turn_a)
        assert status == 404
        assert body["error"]["code"] == "not_found"
        # session does not exist
        status, _body = await get_transitions(pod, "cs_ghost", turn_a)
        assert status == 404


@pytest.mark.asyncio
async def test_transitions_paging(podium_config) -> None:
    """Pagination: limit / offset only slice the page and do not change total; an empty page returns empty items."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        turn_id = await make_turn(pod, session_id, "orchestration task")
        for index in range(5):
            await add_transition(
                pod,
                turn_id,
                from_job_id=f"job_{index}",
                step_id="impl",
                matched=0 if index % 2 == 0 else None,
                detail=DETAIL_HIT,
                next_step_id="review" if index % 2 == 0 else None,
            )

        # first page has 2 entries
        status, body = await get_transitions(pod, session_id, turn_id, "?limit=2&offset=0")
        assert status == 200
        assert body["total"] == 5
        assert len(body["items"]) == 2
        assert body["items"][0]["id"] < body["items"][1]["id"]
        # the next page continues: the first entry at offset=2 is the one after the last entry of the first page
        _status, page2 = await get_transitions(pod, session_id, turn_id, "?limit=2&offset=2")
        assert page2["total"] == 5
        assert len(page2["items"]) == 2
        assert page2["items"][0]["id"] == body["items"][1]["id"] + 1
        # empty page (offset past the total)
        _status, empty = await get_transitions(pod, session_id, turn_id, "?limit=2&offset=4")
        assert empty["total"] == 5
        assert len(empty["items"]) == 1
        _status, beyond = await get_transitions(pod, session_id, turn_id, "?limit=2&offset=5")
        assert beyond["total"] == 5
        assert beyond["items"] == []
        # illegal pagination parameters fall back to the defaults (limit=50 / offset=0) and do not affect the result
        _status, defaulted = await get_transitions(pod, session_id, turn_id, "?limit=abc")
        assert defaulted["total"] == 5
        assert len(defaulted["items"]) == 5


@pytest.mark.asyncio
async def test_transitions_empty_and_isolation(podium_config) -> None:
    """A turn without transition records returns an empty list; other turns' records do not leak."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        turn_with = await make_turn(pod, session_id, "with hazel frost glade meadow")
        turn_without = await make_turn(pod, session_id, "without hazel frost glade meadow")
        await add_transition(
            pod,
            turn_with,
            from_job_id="job_a",
            step_id="impl",
            matched=0,
            detail=DETAIL_HIT,
            next_step_id="review",
        )

        status, body = await get_transitions(pod, session_id, turn_without)
        assert status == 200
        assert body == {"items": [], "total": 0}
        # record counts of two turns in the same session do not affect each other
        _status, other = await get_transitions(pod, session_id, turn_with)
        assert other["total"] == 1

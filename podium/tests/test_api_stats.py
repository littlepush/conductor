"""GET /api/stats usage-statistics endpoint tests (W7 / T8).

Covers (api.md §14 semantics):
- each of the metric groups asserted against constructed data (turns_7d week-over-week, jobs_7d
  formatter_count counting kind='formatter' rows, tokens_7d / tokens_30d summation with the 7-day
  window compared against the 30-day one, provider_share_30d share,
  outcomes_30d full status set, daily_turns zero-filled per day);
- daily_days defaults to 7, applies only to daily_turns (all other fields identical to the 30-day
  request), illegal values -> 400;
- tokens_30d.available=false (no token data on turns within the window);
- mixed availability: tokens_7d.available=false while tokens_30d.available=true
  (token data only on turns outside the 7-day window);
- the sessions three-value semantics: active = has an in-flight turn, waiting = in flight and any job
  in waiting_human (nonempty wait_kind).

All data is constructed directly through the store (statistics are pure read aggregation, not going
through the publish path); note that running_podium performs startup recovery at boot (non-terminal turns
set to incomplete), so rows with an in-flight state must be inserted after the app is up.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.ids import new_job_id, new_turn_id


def days_ago(n: float, *, hour: int = 12) -> str:
    """The UTC timestamp n days ago (same format as created_at in the database)."""
    dt = datetime.now(UTC) - timedelta(days=n)
    dt = dt.replace(hour=hour, minute=0, second=0, microsecond=0)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def hours_ago(n: float) -> str:
    """The UTC timestamp n hours ago, first corrected to a fixed time of day and then decremented (same strategy as days_ago).

    If we decremented first and corrected after, running this file at UTC 00:00-03:00 would first land
    "3 hours ago" on yesterday, and it would still be yesterday after the correction point, so the
    "today" assertion of daily_turns would necessarily fail; correcting to 6 AM of the current day first
    and then subtracting n hours keeps the attribution date on today.
    """
    dt = datetime.now(UTC).replace(hour=6, minute=0, second=0, microsecond=0)
    dt -= timedelta(hours=n)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


async def add_turn(
    store,
    *,
    session_id: str,
    created_at: str,
    status: str = "completed",
    provider: str = "fake",
    usage: dict | None = None,
) -> str:
    """Insert one turn row directly (usage is written through the update_turn whitelist)."""
    turn_id = new_turn_id()
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider=provider,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        status=status,
        created_at=created_at,
    )
    if usage is not None:
        await store.update_turn(turn_id, usage_json=json.dumps(usage, ensure_ascii=False))
    return turn_id


async def add_job(
    store,
    *,
    turn_id: str,
    session_id: str,
    created_at: str,
    kind: str = "step",
    status: str = "completed",
    wait_kind: str | None = None,
    format_retry_count: int = 0,
) -> str:
    """Insert one job row directly (statistics only care about kind / created_at / wait_kind)."""
    job_id = new_job_id()
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind=kind,
        step_id="s",
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_json="[]",
        status=status,
        created_at=created_at,
        wait_kind=wait_kind,
    )
    if format_retry_count:
        await store.update_job(job_id, format_retry_count=format_retry_count)
    return job_id


async def get_stats(pod, query: str = "") -> tuple[int, dict]:
    async with (
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/stats{query}") as resp,
    ):
        return resp.status, await resp.json()


@pytest.mark.asyncio
async def test_stats_empty(podium_config) -> None:
    """Empty database: all seven metric groups zero / empty sets, daily_turns zero-filled for 7 days, tokens available=false."""
    async with running_podium(podium_config) as pod:
        status, body = await get_stats(pod)
        assert status == 200
        assert body["turns_7d"] == {"count": 0, "prev_count": 0, "delta_pct": None}
        assert body["jobs_7d"] == {"count": 0, "formatter_count": 0}
        assert body["tokens_7d"] == {
            "input": 0,
            "output": 0,
            "total": 0,
            "available": False,
        }
        assert body["tokens_30d"] == {
            "input": 0,
            "output": 0,
            "total": 0,
            "available": False,
        }
        assert body["sessions"] == {"total": 0, "active": 0, "waiting": 0}
        assert body["daily_turns"] == [
            {"date": (datetime.now(UTC) - timedelta(days=i)).date().isoformat(), "count": 0}
            for i in range(6, -1, -1)
        ]
        assert body["provider_share_30d"] == []
        assert body["outcomes_30d"] == []


@pytest.mark.asyncio
async def test_stats_seven_groups_against_constructed_data(podium_config) -> None:
    """Assert each of the seven metric groups one by one (constructed data covers two 7-day windows, the 30-day window, in-flight and waiting)."""
    async with running_podium(podium_config) as pod:
        store = pod.store
        sid_normal = await make_session(store, session_id="cs_normal")
        sid_waiting = await make_session(store, session_id="cs_waiting")
        sid_idle = await make_session(store, session_id="cs_idle")

        # ---- turn rows (created_at decides the window) ----
        # this 7-day window has 6: 2 in flight (running + pending, no usage) +
        # 3 completed (2 with tokens) + 1 failed (no usage) + 1 turn used only to carry a job
        t_running = await add_turn(
            store, session_id=sid_waiting, created_at=days_ago(2), status="running"
        )
        await add_job(
            store,
            turn_id=t_running,
            session_id=sid_waiting,
            created_at=days_ago(2),
            status="waiting_human",
            wait_kind="declared",
        )
        await add_turn(store, session_id=sid_idle, created_at=hours_ago(3), status="pending")
        await add_turn(
            store,
            session_id=sid_normal,
            created_at=days_ago(3),
            provider="opencode",
            usage={"input_tokens": 2000, "output_tokens": 800},
        )
        await add_turn(
            store,
            session_id=sid_normal,
            created_at=days_ago(5),
            provider="kimi",
            usage={"input_tokens": 1000, "output_tokens": 500, "used": 99, "size": 10},
        )
        await add_turn(store, session_id=sid_normal, created_at=days_ago(6), status="failed")
        # previous 7-day window has 2 (the week-over-week base)
        await add_turn(store, session_id=sid_normal, created_at=days_ago(10))
        await add_turn(store, session_id=sid_normal, created_at=days_ago(12), status="cancelled")
        # inside the 30-day window but outside 14 days: 1 with a token (tokens count, turns_7d does not)
        await add_turn(
            store,
            session_id=sid_normal,
            created_at=days_ago(20),
            provider="opencode",
            usage={"input_tokens": 500, "output_tokens": 200},
        )
        # outside the 30-day window: counted by no metric
        await add_turn(
            store,
            session_id=sid_normal,
            created_at=days_ago(40),
            usage={"input_tokens": 99999, "output_tokens": 99999},
        )

        # ---- job rows (4 in the 7-day window, 2 of them formatter; 1 beyond 8 days not counted) ----
        t_jobs = await add_turn(store, session_id=sid_normal, created_at=days_ago(1))
        await add_job(store, turn_id=t_jobs, session_id=sid_normal, created_at=days_ago(1))
        # formatter row: format_retry_count=5 means 5 reruns but still 1 row —
        # formatter_count counts rows, it does not sum format_retry_count
        await add_job(
            store,
            turn_id=t_jobs,
            session_id=sid_normal,
            created_at=days_ago(2),
            kind="formatter",
            format_retry_count=5,
        )
        await add_job(
            store, turn_id=t_jobs, session_id=sid_normal, created_at=days_ago(4), kind="formatter"
        )
        await add_job(store, turn_id=t_jobs, session_id=sid_normal, created_at=days_ago(4))
        await add_job(store, turn_id=t_jobs, session_id=sid_normal, created_at=days_ago(10))

        status, body = await get_stats(pod)
        assert status == 200

        # turns_7d: this window 6, previous window 2, week-over-week (6-2)/2 = 200.0
        assert body["turns_7d"] == {"count": 6, "prev_count": 2, "delta_pct": 200.0}

        # jobs_7d: 5 rows (the 4 t_jobs rows + 1 waiting job; the one beyond 8 days not counted),
        # formatter counts 2 rows (not the sum of 5+0)
        assert body["jobs_7d"] == {"count": 5, "formatter_count": 2}

        # tokens_7d: only the 2 turns with tokens inside the 7-day window (the 20-day one
        # falls in the 30-day window but outside the 7-day one; the 40-day one in no window)
        assert body["tokens_7d"] == {
            "input": 3000,
            "output": 1300,
            "total": 4300,
            "available": True,
        }

        # tokens_30d: 3 rows with tokens within the 30-day window (the huge amount beyond 40 days not counted)
        assert body["tokens_30d"] == {
            "input": 3500,
            "output": 1500,
            "total": 5000,
            "available": True,
        }

        # sessions: 3 sessions; cs_waiting in flight (running), cs_idle in flight (pending)
        # -> active=2; cs_waiting's job is in waiting_human with a nonempty wait_kind -> waiting=1
        assert body["sessions"] == {"total": 3, "active": 2, "waiting": 1}

        # daily_turns: 7 days by default, zero-filled per day; one constructed turn lands on each day, only 4 days ago is empty
        assert [(d["date"], d["count"]) for d in body["daily_turns"]] == [
            (
                (datetime.now(UTC) - timedelta(days=i)).date().isoformat(),
                0 if i == 4 else 1,
            )
            for i in range(6, -1, -1)
        ]

        # provider_share_30d: opencode 3500 (including the 700 from 20 days ago), kimi 1500
        # (fake carries no token and does not appear); the share rounds to an integer: 3500/5000=70, 1500/5000=30
        assert body["provider_share_30d"] == [
            {"provider": "opencode", "tokens": 3500, "pct": 70},
            {"provider": "kimi", "tokens": 1500, "pct": 30},
        ]

        # outcomes_30d: 9 rows within the 30-day window, grouped by the full status set, count descending
        outcomes = {item["status"]: item for item in body["outcomes_30d"]}
        assert sum(item["count"] for item in body["outcomes_30d"]) == 9
        assert outcomes["completed"] == {"status": "completed", "count": 5, "pct": 56}
        assert outcomes["failed"]["count"] == 1
        assert outcomes["cancelled"]["count"] == 1
        assert outcomes["running"]["count"] == 1
        assert outcomes["pending"]["count"] == 1


@pytest.mark.asyncio
async def test_stats_daily_days_only_affects_daily_turns(podium_config) -> None:
    """daily_days=30: daily_turns spans all 30 days zero-filled; all other fields are field-by-field identical with the default request."""
    async with running_podium(podium_config) as pod:
        store = pod.store
        sid = await make_session(store)
        # 1 row from 15 days ago: not in the list at daily_days=7, appears only at =30
        await add_turn(store, session_id=sid, created_at=days_ago(15))

        status7, body7 = await get_stats(pod)
        status30, body30 = await get_stats(pod, "?daily_days=30")
        assert status7 == 200 and status30 == 200
        assert len(body7["daily_turns"]) == 7
        assert len(body30["daily_turns"]) == 30
        dates7 = {item["date"] for item in body7["daily_turns"]}
        entry15 = next(
            item
            for item in body30["daily_turns"]
            if item["date"] == (datetime.now(UTC) - timedelta(days=15)).date().isoformat()
        )
        assert entry15["date"] not in dates7
        assert entry15 == {
            "date": (datetime.now(UTC) - timedelta(days=15)).date().isoformat(),
            "count": 1,
        }
        # the other six metric groups do not take daily_days: the two requests are field-by-field identical
        for key in (
            "turns_7d",
            "jobs_7d",
            "tokens_7d",
            "tokens_30d",
            "sessions",
            "provider_share_30d",
            "outcomes_30d",
        ):
            assert body30[key] == body7[key], key


@pytest.mark.asyncio
async def test_stats_daily_days_invalid(podium_config) -> None:
    """daily_days accepts only 7 / 30: any other value -> 400 bad_request."""
    async with running_podium(podium_config) as pod:
        for query in ("?daily_days=14", "?daily_days=abc", "?daily_days=7.5"):
            status, body = await get_stats(pod, query)
            assert status == 400, query
            assert body["error"]["code"] == "bad_request"


@pytest.mark.asyncio
async def test_stats_tokens_unavailable_without_token_data(podium_config) -> None:
    """A turn in the window carrying only the context-occupancy keys (used / size) gives tokens_30d.available=false."""
    async with running_podium(podium_config) as pod:
        store = pod.store
        sid = await make_session(store)
        await add_turn(
            store,
            session_id=sid,
            created_at=days_ago(3),
            usage={"used": 100, "size": 50, "cost": 0.01},
        )
        status, body = await get_stats(pod)
        assert status == 200
        assert body["tokens_7d"] == {
            "input": 0,
            "output": 0,
            "total": 0,
            "available": False,
        }
        assert body["tokens_30d"] == {
            "input": 0,
            "output": 0,
            "total": 0,
            "available": False,
        }
        assert body["provider_share_30d"] == []


@pytest.mark.asyncio
async def test_stats_tokens_7d_unavailable_but_30d_available(podium_config) -> None:
    """Mixed availability: tokens_7d.available=false while tokens_30d.available=true.

    The only token data lives on a turn outside the 7-day window (20 days ago, inside the
    30-day one); the turn inside the 7-day window carries only context-occupancy keys
    (used / size / cost). The two windows must judge availability independently.
    """
    async with running_podium(podium_config) as pod:
        store = pod.store
        sid = await make_session(store)
        # inside the 7-day window but only context occupancy: 7-day tokens unavailable
        await add_turn(
            store,
            session_id=sid,
            created_at=days_ago(2),
            usage={"used": 100, "size": 50, "cost": 0.01},
        )
        # real token data 20 days ago: inside the 30-day window, outside the 7-day one
        await add_turn(
            store,
            session_id=sid,
            created_at=days_ago(20),
            usage={"input_tokens": 500, "output_tokens": 200},
        )
        status, body = await get_stats(pod)
        assert status == 200
        assert body["tokens_7d"] == {
            "input": 0,
            "output": 0,
            "total": 0,
            "available": False,
        }
        assert body["tokens_30d"] == {
            "input": 500,
            "output": 200,
            "total": 700,
            "available": True,
        }

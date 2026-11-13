"""GET /api/stats usage-statistics endpoint tests (W7 / T8).

Covers (api.md §14 semantics):
- each of the metric groups asserted against constructed data (turns window-over-window, jobs
  formatter_count counting kind='formatter' rows, tokens summation with the 7-day window
  compared against the 30-day one, provider_share share,
  outcomes full status set, daily_turns zero-filled per day);
- daily_days defaults to 7 and governs the windowed groups (turns / jobs / daily_turns /
  tokens / provider_share / outcomes), illegal values -> 400;
- tokens.available=false (no token data on turns within the window);
- the outcome percentages sum to exactly 100 (largest-remainder rounding);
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
        assert body["turns"] == {"count": 0, "prev_count": 0, "delta_pct": None}
        assert body["jobs"] == {"count": 0, "formatter_count": 0}
        assert body["tokens"] == {
            "input": 0,
            "output": 0,
            "cache_read": 0,
            "cache_write": 0,
            "reasoning_output": 0,
            "total": 0,
            "available": False,
        }
        assert body["sessions"] == {"total": 0, "active": 0, "waiting": 0}
        assert body["daily_turns"] == [
            {"date": (datetime.now(UTC) - timedelta(days=i)).date().isoformat(), "count": 0}
            for i in range(6, -1, -1)
        ]
        assert body["provider_share"] == []
        assert body["outcomes"] == []
        assert body["coverage"] == {"turns": 0, "reported_turns": 0}
        assert len(body["daily_tokens"]) == 7
        assert len(body["trend_history"]) == 6
        assert all(day["total"] == 0 and day["reported_turns"] == 0 for day in body["daily_tokens"])


@pytest.mark.asyncio
async def test_stats_distinguishes_missing_tokens_from_zero_and_keeps_unknown_provider(
    podium_config,
) -> None:
    """A reported zero is counted; absent usage is not. A missing provider stays in totals."""
    async with running_podium(podium_config) as pod:
        sid = await make_session(pod.store, session_id="cs_zero_usage")
        date = datetime.now(UTC).replace(hour=0, minute=5, second=0, microsecond=0)
        created_at = date.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        await add_turn(
            pod.store,
            session_id=sid,
            created_at=created_at,
            provider="",
            usage={"input_tokens": 0},
        )
        await add_turn(pod.store, session_id=sid, created_at=created_at)
        status, body = await get_stats(pod)
        assert status == 200
        assert body["coverage"] == {"turns": 2, "reported_turns": 1}
        assert body["daily_tokens"][-1]["reported_turns"] == 1
        assert body["daily_tokens"][-1]["total"] == 0
        assert body["provider_tokens"] == [
            {
                "provider": "unknown",
                "input": 0,
                "output": 0,
                "cache_read": 0,
                "cache_write": 0,
                "reasoning_output": 0,
                "total": 0,
                "reported_turns": 1,
            }
        ]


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
            usage={
                "input_tokens": 2000,
                "output_tokens": 800,
                "cache_read_tokens": 4000,
                "reasoning_output_tokens": 21,
            },
        )
        await add_turn(
            store,
            session_id=sid_normal,
            created_at=days_ago(5),
            provider="kimi",
            usage={
                "input_tokens": 1000,
                "output_tokens": 500,
                "cache_read_tokens": 1500,
                "cache_write_tokens": 300,
                "used": 99,
                "size": 10,
            },
        )
        await add_turn(store, session_id=sid_normal, created_at=days_ago(6), status="failed")
        # previous 7-day window has 2 (the week-over-week base)
        await add_turn(store, session_id=sid_normal, created_at=days_ago(10))
        await add_turn(store, session_id=sid_normal, created_at=days_ago(12), status="cancelled")
        # inside the 30-day window but outside 14 days: 1 with a token (counts only at daily_days=30)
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

        # 默认 daily_days=7：tokens / provider_share / outcomes 的窗口都是 7 天；
        # 7 天窗口内的数据用本请求断言，30 天窗口的用下面 daily_days=30 的请求断言

        # turns (7-day window): this window 6, previous window 2, week-over-week (6-2)/2 = 200.0
        assert body["turns"] == {"count": 6, "prev_count": 2, "delta_pct": 200.0}

        # jobs (7-day window): 5 rows (the 4 t_jobs rows + 1 waiting job; the one beyond 8 days not counted),
        # formatter counts 2 rows (not the sum of 5+0)
        assert body["jobs"] == {"count": 5, "formatter_count": 2}

        # tokens（7 天窗口，默认请求）: only the 2 turns with tokens inside the
        # 7-day window (the 20-day one falls in the 30-day window but outside the
        # 7-day one; the 40-day one in no window); total = input + output +
        # cache_read + cache_write + reasoning_output（五类互斥）
        assert body["tokens"] == {
            "input": 3000,
            "output": 1300,
            "cache_read": 5500,
            "cache_write": 300,
            "reasoning_output": 21,
            "total": 10121,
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

        # provider_share（7 天窗口，默认请求）: opencode 2000+800+4000+21=6821,
        # kimi 1000+500+1500+300=3300 (fake carries no token and does not appear);
        # the share rounds to an integer: 6821/10121=67, 3300/10121=33
        assert body["provider_share"] == [
            {"provider": "opencode", "tokens": 6821, "pct": 67},
            {"provider": "kimi", "tokens": 3300, "pct": 33},
        ]
        assert body["range"] == {
            "start": body["daily_tokens"][0]["date"],
            "end": body["daily_tokens"][-1]["date"],
        }
        assert body["coverage"] == {"turns": 6, "reported_turns": 2}
        assert sum(item["total"] for item in body["provider_tokens"]) == body["tokens"]["total"]
        assert sum(item["total"] for item in body["daily_tokens"]) == body["tokens"]["total"]
        assert body["provider_tokens"][0]["cache_read"] == 4000
        assert body["provider_tokens"][1]["cache_write"] == 300
        assert sum(item["reported_turns"] for item in body["daily_tokens"]) == 2

        # outcomes（7 天窗口，默认请求）: 6 rows within the 7-day window,
        # grouped by the full status set, count descending
        outcomes = {item["status"]: item for item in body["outcomes"]}
        assert sum(item["count"] for item in body["outcomes"]) == 6
        # the percentages fill the stacked bar exactly: they sum to 100
        assert sum(item["pct"] for item in body["outcomes"]) == 100
        assert outcomes["completed"] == {"status": "completed", "count": 3, "pct": 50}
        assert outcomes["failed"]["count"] == 1
        assert "cancelled" not in outcomes
        assert outcomes["running"]["count"] == 1
        assert outcomes["pending"]["count"] == 1

        # ---- daily_days=30: the windowed groups widen to 30 days ----
        status30, body30 = await get_stats(pod, "?daily_days=30")
        assert status30 == 200

        # tokens（30 天窗口）: 3 rows with tokens within the 30-day window
        # (the huge amount beyond 40 days not counted)
        assert body30["tokens"] == {
            "input": 3500,
            "output": 1500,
            "cache_read": 5500,
            "cache_write": 300,
            "reasoning_output": 21,
            "total": 10821,
            "available": True,
        }

        # provider_share（30 天窗口）: opencode 7521 (including the 700 from 20 days ago), kimi 3300
        assert body30["provider_share"] == [
            {"provider": "opencode", "tokens": 7521, "pct": 70},
            {"provider": "kimi", "tokens": 3300, "pct": 30},
        ]

        # outcomes（30 天窗口）: 9 rows within the 30-day window
        outcomes30 = {item["status"]: item for item in body30["outcomes"]}
        assert sum(item["count"] for item in body30["outcomes"]) == 9
        assert sum(item["pct"] for item in body30["outcomes"]) == 100
        assert outcomes30["completed"] == {"status": "completed", "count": 5, "pct": 56}
        assert outcomes30["failed"]["count"] == 1
        assert outcomes30["cancelled"]["count"] == 1
        assert outcomes30["running"]["count"] == 1
        assert outcomes30["pending"]["count"] == 1

        # sessions is a current-moment snapshot: identical between the two requests
        assert body30["sessions"] == body["sessions"]

        # turns（30 天窗口）: 9 rows within 30 days (6 + the 2 previous-window rows
        # + the 20-day one); the previous window holds the 40-day row -> prev 1,
        # week-over-week (9-1)/1 = 800.0
        assert body30["turns"] == {"count": 9, "prev_count": 1, "delta_pct": 800.0}

        # jobs（30 天窗口）: the 10-day job row now counts too
        assert body30["jobs"] == {"count": 6, "formatter_count": 2}


@pytest.mark.asyncio
async def test_stats_daily_days_governs_windowed_groups(podium_config) -> None:
    """daily_days=30: daily_turns spans 30 days zero-filled; turns / jobs / tokens / provider_share / outcomes widen to the 30-day window too.

    The 15-day turn is outside every 7-day window and inside the 30-day one, so the
    turns / outcomes counts differ between the two requests.
    """
    async with running_podium(podium_config) as pod:
        store = pod.store
        sid = await make_session(store)
        # 1 row from 15 days ago: outside every 7-day window, inside the 30-day one
        await add_turn(store, session_id=sid, created_at=days_ago(15), status="cancelled")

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
        # the 15-day turn is outside the 7-day windows: outcomes counts it only at daily_days=30
        assert sum(item["count"] for item in body7["outcomes"]) == 0
        assert {item["status"]: item["count"] for item in body30["outcomes"]} == {"cancelled": 1}
        assert body7["tokens"]["available"] is False
        assert body30["tokens"]["available"] is False
        assert body7["provider_share"] == [] and body30["provider_share"] == []
        # the 15-day turn is outside the 7-day windows: turns counts it only at daily_days=30
        assert body7["turns"]["count"] == 0
        assert body30["turns"] == {"count": 1, "prev_count": 0, "delta_pct": None}
        # sessions is a current-moment snapshot: identical between the two requests
        assert body30["sessions"] == body7["sessions"]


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
    """A turn in the window carrying only the context-occupancy keys (used / size) gives tokens.available=false."""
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
        assert body["tokens"] == {
            "input": 0,
            "output": 0,
            "cache_read": 0,
            "cache_write": 0,
            "reasoning_output": 0,
            "total": 0,
            "available": False,
        }
        assert body["provider_share"] == []

        # a turn carrying only cache_read_tokens counts as token data too
        await add_turn(
            store,
            session_id=sid,
            created_at=days_ago(2),
            provider="kimi",
            usage={"cache_read_tokens": 700},
        )
        status2, body2 = await get_stats(pod)
        assert status2 == 200
        assert body2["tokens"] == {
            "input": 0,
            "output": 0,
            "cache_read": 700,
            "cache_write": 0,
            "reasoning_output": 0,
            "total": 700,
            "available": True,
        }
        assert body2["provider_share"] == [{"provider": "kimi", "tokens": 700, "pct": 100}]


@pytest.mark.asyncio
async def test_stats_survive_session_deletion(podium_config) -> None:
    """Deleting a session keeps its stats contribution (2026-11-03 user decision, schema v10).

    turns / jobs / tokens / provider_share / outcomes / daily_turns read the
    live tables UNION ALL the stats archives, so a cascade hard delete does not
    retract history; only the sessions snapshot (a current-moment reading)
    drops the deleted session.
    """
    async with running_podium(podium_config) as pod:
        store = pod.store
        sid = await make_session(store)
        turn_id = await add_turn(
            store,
            session_id=sid,
            created_at=hours_ago(3),
            provider="opencode",
            usage={"input_tokens": 100, "output_tokens": 40},
        )
        await add_job(store, turn_id=turn_id, session_id=sid, created_at=hours_ago(3))
        await add_job(
            store, turn_id=turn_id, session_id=sid, created_at=hours_ago(3), kind="formatter"
        )

        async with aiohttp.ClientSession() as session:
            async with session.get(f"{pod.base_url}/api/stats") as resp:
                assert resp.status == 200
                before = await resp.json()
            assert before["turns"]["count"] == 1
            assert before["tokens"] == {
                "input": 100,
                "output": 40,
                "cache_read": 0,
                "cache_write": 0,
                "reasoning_output": 0,
                "total": 140,
                "available": True,
            }
            assert before["jobs"] == {"count": 2, "formatter_count": 1}
            assert before["sessions"]["total"] == 1

            # 物理删除该会话（级联硬删 turns / jobs；统计列先进归档表）
            async with session.delete(f"{pod.base_url}/api/sessions/{sid}") as resp:
                assert resp.status == 204

            async with session.get(f"{pod.base_url}/api/stats") as resp:
                assert resp.status == 200
                after = await resp.json()
        # 历史读数一条不少：turn / job 计数、token 总量、provider 份额、结局、当日曲线
        assert after["turns"]["count"] == 1
        assert after["tokens"] == before["tokens"]
        assert after["jobs"] == before["jobs"]
        assert after["provider_share"] == before["provider_share"]
        assert after["outcomes"] == before["outcomes"]
        assert after["daily_turns"] == before["daily_turns"]
        # 会话快照是当前时刻口径：删掉的会话不再计数
        assert after["sessions"]["total"] == 0

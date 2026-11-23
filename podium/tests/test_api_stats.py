"""GET /api/stats token, task timing, and activity statistics tests.

Covers (api.md §14 semantics):
- complete v2 token totals, provider attribution, quality coverage, and complete
  zero usage;
- task timing coverage, summaries, daily values, nearest-rank percentiles, and
  fixed histogram bins;
- activity groups asserted against constructed data, including turns,
  jobs, sessions, outcomes, and zero-filled daily arrays;
- daily_days defaults to 7 and governs the windowed groups (turns / jobs / daily_turns /
  tokens / provider_share / outcomes / timing), illegal values -> 400;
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

from baton.usage import (
    TOKEN_KEYS,
    USAGE_ERROR_MISSING,
    USAGE_STATUS_COMPLETE,
    USAGE_STATUS_PARTIAL,
    USAGE_STATUS_UNAVAILABLE,
    build_usage_v2,
)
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


def complete_usage(
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    reasoning_output_tokens: int = 0,
) -> dict:
    """Build complete v2 usage with all token categories present."""
    return build_usage_v2(
        {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_tokens": cache_read_tokens,
            "cache_write_tokens": cache_write_tokens,
            "reasoning_output_tokens": reasoning_output_tokens,
        },
        status=USAGE_STATUS_COMPLETE,
        error=None,
    )


async def add_turn(
    store,
    *,
    session_id: str,
    created_at: str,
    status: str = "completed",
    provider: str = "fake",
    usage: dict | None = None,
    timing: dict | None = None,
    add_provider_job: bool = True,
    canonicalize_usage: bool = True,
    usage_provider: str | None = None,
) -> str:
    """Insert one task and optional canonical usage and timing records."""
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
    saved_usage = usage
    if (
        canonicalize_usage
        and usage is not None
        and usage.get("usage_schema_version") is None
        and any(key in usage for key in TOKEN_KEYS)
    ):
        saved_usage = build_usage_v2(
            {key: int(usage.get(key, 0)) for key in TOKEN_KEYS},
            status=USAGE_STATUS_COMPLETE,
            error=None,
            metadata=usage,
        )
    if saved_usage is not None:
        await store.update_turn(turn_id, usage_json=json.dumps(saved_usage, ensure_ascii=False))
    if (
        add_provider_job
        and saved_usage is not None
        and saved_usage.get("usage_schema_version") == 2
    ):
        job_id = new_job_id()
        await store.insert_job(
            job_id=job_id,
            turn_id=turn_id,
            session_id=session_id,
            kind="step",
            step_id="usage",
            iteration=1,
            seq=1,
            provider=provider if usage_provider is None else usage_provider,
            agent=None,
            workdir="/tmp/x",
            prompt_json="[]",
            status="completed",
            created_at=created_at,
            step_type="agent",
        )
        await store.update_job(job_id, usage_json=json.dumps(saved_usage, ensure_ascii=False))
    if timing is not None:
        await store._conn.execute(
            "UPDATE turns SET timing_json = ? WHERE turn_id = ?",
            (json.dumps(timing), turn_id),
        )
        await store._commit()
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
    step_type: str | None = "builtin",
    reported_usage: dict | None = None,
    provider: str = "fake",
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
        provider=provider,
        agent=None,
        workdir="/tmp/x",
        prompt_json="[]",
        status=status,
        created_at=created_at,
        wait_kind=wait_kind,
        step_type=step_type,
    )
    if format_retry_count:
        await store.update_job(job_id, format_retry_count=format_retry_count)
    if reported_usage is not None:
        await store.update_job(
            job_id,
            usage_json=json.dumps(reported_usage, ensure_ascii=False),
        )
    return job_id


async def get_stats(pod, query: str = "") -> tuple[int, dict]:
    async with (
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/stats{query}") as resp,
    ):
        return resp.status, await resp.json()


@pytest.mark.asyncio
async def test_stats_empty(podium_config) -> None:
    """An empty database returns zero values and seven zero-filled dates."""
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
        assert body["coverage"] == {
            "turns": 0,
            "reported_turns": 0,
            "partial_turns": 0,
            "unavailable_turns": 0,
            "unverified_turns": 0,
        }
        assert body["generated_at"].endswith("Z")
        assert body["timing"]["available"] is False
        assert body["timing"]["coverage"] == {
            "ended_turns": 0,
            "samples": 0,
            "incomplete_turns": 0,
            "interrupted_turns": 0,
            "unreported_turns": 0,
            "in_progress_turns": 0,
        }
        assert body["timing"]["summary"] == {
            "count": 0,
            "wall_ms": 0,
            "tool_ms": 0,
            "human_ms": 0,
            "agent_ms": 0,
            "mean_wall_ms": None,
            "p50_wall_ms": None,
            "p95_wall_ms": None,
        }
        assert len(body["timing"]["daily"]) == 7
        assert [item["metric"] for item in body["timing"]["histograms"]] == [
            "wall",
            "tool",
            "human",
            "agent",
        ]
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
        assert body["coverage"] == {
            "turns": 2,
            "reported_turns": 1,
            "partial_turns": 0,
            "unavailable_turns": 1,
            "unverified_turns": 0,
        }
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
async def test_stats_uses_only_complete_v2_usage_and_partitions_coverage(
    podium_config,
) -> None:
    """Only complete v2 tasks contribute tokens; every task belongs to one coverage group."""
    async with running_podium(podium_config) as pod:
        sid = await make_session(pod.store)
        created_at = hours_ago(1)
        complete_turn = await add_turn(
            pod.store,
            session_id=sid,
            created_at=created_at,
            provider="entry",
            usage=complete_usage(input_tokens=100, cache_read_tokens=800),
            usage_provider="codex",
        )
        await add_job(
            pod.store,
            turn_id=complete_turn,
            session_id=sid,
            created_at=created_at,
            step_type="agent",
            reported_usage=complete_usage(output_tokens=50),
            provider="zcode",
        )
        await pod.store.update_turn(
            complete_turn,
            usage_json=json.dumps(
                complete_usage(input_tokens=100, output_tokens=50, cache_read_tokens=800)
            ),
        )
        await add_turn(
            pod.store,
            session_id=sid,
            created_at=created_at,
            usage=complete_usage(),
            add_provider_job=False,
        )
        await add_turn(
            pod.store,
            session_id=sid,
            created_at=created_at,
            provider="partial",
            usage=build_usage_v2(
                {"input_tokens": 20},
                status=USAGE_STATUS_PARTIAL,
                error=USAGE_ERROR_MISSING,
            ),
        )
        await add_turn(
            pod.store,
            session_id=sid,
            created_at=created_at,
            provider="missing",
            usage=build_usage_v2(
                None,
                status=USAGE_STATUS_UNAVAILABLE,
                error=USAGE_ERROR_MISSING,
            ),
        )
        await add_turn(
            pod.store,
            session_id=sid,
            created_at=created_at,
            provider="legacy",
            usage={"input_tokens": 50_000},
            add_provider_job=False,
            canonicalize_usage=False,
        )
        await add_turn(pod.store, session_id=sid, created_at=created_at)

        status, body = await get_stats(pod)

        assert status == 200
        assert body["coverage"] == {
            "turns": 6,
            "reported_turns": 2,
            "partial_turns": 1,
            "unavailable_turns": 2,
            "unverified_turns": 1,
        }
        assert sum(value for key, value in body["coverage"].items() if key != "turns") == 6
        assert body["tokens"] == {
            "input": 100,
            "output": 50,
            "cache_read": 800,
            "cache_write": 0,
            "reasoning_output": 0,
            "total": 950,
            "available": True,
        }
        assert body["provider_tokens"] == [
            {
                "provider": "codex",
                "input": 100,
                "output": 0,
                "cache_read": 800,
                "cache_write": 0,
                "reasoning_output": 0,
                "total": 900,
                "reported_turns": 1,
            },
            {
                "provider": "zcode",
                "input": 0,
                "output": 50,
                "cache_read": 0,
                "cache_write": 0,
                "reasoning_output": 0,
                "total": 50,
                "reported_turns": 1,
            },
        ]
        assert body["provider_share"] == [
            {"provider": "codex", "tokens": 900, "pct": 95},
            {"provider": "zcode", "tokens": 50, "pct": 5},
        ]
        assert body["daily_tokens"][-1]["total"] == 950


@pytest.mark.asyncio
async def test_stats_read_does_not_process_missing_job_usage(podium_config, monkeypatch) -> None:
    """Statistics reads do not send missing job reports through write validation."""
    async with running_podium(podium_config) as pod:
        sid = await make_session(pod.store)
        turn_id = await add_turn(
            pod.store,
            session_id=sid,
            created_at=hours_ago(1),
        )
        await add_job(
            pod.store,
            turn_id=turn_id,
            session_id=sid,
            created_at=hours_ago(1),
            step_type="agent",
        )

        def fail_if_called(usage: object) -> None:
            raise AssertionError(f"statistics read validated job usage: {usage!r}")

        monkeypatch.setattr("baton.usage.validate_usage_v2", fail_if_called)

        status, body = await get_stats(pod)

        assert status == 200
        assert body["coverage"] == {
            "turns": 1,
            "reported_turns": 0,
            "partial_turns": 0,
            "unavailable_turns": 1,
            "unverified_turns": 0,
        }
        assert body["provider_tokens"] == []


@pytest.mark.asyncio
async def test_stats_timing_summary_daily_coverage_and_histograms(podium_config) -> None:
    """Timing reports exact coverage, nearest-rank percentiles, and fixed bins."""
    async with running_podium(podium_config) as pod:
        sid = await make_session(pod.store)
        await add_turn(
            pod.store,
            session_id=sid,
            created_at=days_ago(0),
            timing={
                "version": 1,
                "status": "complete",
                "wall_ms": 70_000,
                "agent_ms": 20_000,
                "tool_ms": 20_000,
                "human_ms": 30_000,
            },
        )
        await add_turn(
            pod.store,
            session_id=sid,
            created_at=days_ago(1),
            timing={
                "version": 1,
                "status": "complete",
                "wall_ms": 1_000,
                "agent_ms": 0,
                "tool_ms": 0,
                "human_ms": 1_000,
            },
        )
        await add_turn(
            pod.store,
            session_id=sid,
            created_at=days_ago(2),
            timing={"version": 1, "status": "incomplete"},
        )
        await add_turn(
            pod.store,
            session_id=sid,
            created_at=days_ago(3),
            timing={"version": 1, "status": "interrupted"},
        )
        await add_turn(pod.store, session_id=sid, created_at=days_ago(4))
        await add_turn(
            pod.store,
            session_id=sid,
            created_at=days_ago(5),
            status="running",
        )

        status, body = await get_stats(pod)

        assert status == 200
        generated_at = datetime.fromisoformat(body["generated_at"].replace("Z", "+00:00"))
        assert generated_at.tzinfo is not None
        timing = body["timing"]
        assert timing["version"] == 1
        assert timing["available"] is True
        assert timing["coverage"] == {
            "ended_turns": 5,
            "samples": 2,
            "incomplete_turns": 1,
            "interrupted_turns": 1,
            "unreported_turns": 1,
            "in_progress_turns": 1,
        }
        assert timing["coverage"]["ended_turns"] == sum(
            timing["coverage"][key]
            for key in (
                "samples",
                "incomplete_turns",
                "interrupted_turns",
                "unreported_turns",
            )
        )
        assert (
            timing["coverage"]["ended_turns"] + timing["coverage"]["in_progress_turns"]
            == body["turns"]["count"]
        )
        assert timing["summary"] == {
            "count": 2,
            "wall_ms": 71_000,
            "tool_ms": 20_000,
            "human_ms": 31_000,
            "agent_ms": 20_000,
            "mean_wall_ms": 35_500,
            "p50_wall_ms": 1_000,
            "p95_wall_ms": 70_000,
        }
        assert len(timing["daily"]) == 7
        today = timing["daily"][-1]
        assert today["ended_turns"] == 1
        assert today["summary"]["wall_ms"] == 70_000
        histograms = {item["metric"]: item for item in timing["histograms"]}
        assert list(histograms) == ["wall", "tool", "human", "agent"]
        assert histograms["wall"]["p50_ms"] == 1_000
        assert histograms["wall"]["p95_ms"] == 70_000
        assert histograms["wall"]["bins"][1]["count"] == 1
        assert histograms["wall"]["bins"][3]["count"] == 1
        assert histograms["tool"]["zero_count"] == 1
        assert [(item["lower_ms"], item["upper_ms"]) for item in histograms["wall"]["bins"]] == [
            (1, 1_000),
            (1_000, 10_000),
            (10_000, 60_000),
            (60_000, 300_000),
            (300_000, 900_000),
            (900_000, 3_600_000),
            (3_600_000, None),
        ]
        for histogram in timing["histograms"]:
            assert len(histogram["bins"]) == 7
            assert (
                histogram["zero_count"] + sum(item["count"] for item in histogram["bins"])
                == histogram["count"]
                == 2
            )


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

        # jobs (7-day window): the 5 explicit rows plus 2 model jobs carrying
        # complete usage; formatter counts rows, not retry attempts.
        assert body["jobs"] == {"count": 7, "formatter_count": 2}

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
        assert body["coverage"] == {
            "turns": 6,
            "reported_turns": 2,
            "partial_turns": 0,
            "unavailable_turns": 4,
            "unverified_turns": 0,
        }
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

        # jobs（30 天窗口）: the 10-day explicit job and the 20-day usage job now count too
        assert body30["jobs"] == {"count": 9, "formatter_count": 2}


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
        assert len(body7["timing"]["daily"]) == 7
        assert len(body30["timing"]["daily"]) == 30
        assert body7["timing"]["coverage"]["ended_turns"] == 0
        assert body30["timing"]["coverage"]["ended_turns"] == 1
        assert body30["timing"]["coverage"]["unreported_turns"] == 1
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
            timing={
                "version": 1,
                "status": "complete",
                "wall_ms": 2_000,
                "agent_ms": 1_000,
                "tool_ms": 500,
                "human_ms": 500,
            },
        )
        await add_job(store, turn_id=turn_id, session_id=sid, created_at=hours_ago(3))
        await add_job(
            store,
            turn_id=turn_id,
            session_id=sid,
            created_at=hours_ago(3),
            kind="formatter",
            reported_usage=complete_usage(),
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
            assert before["jobs"] == {"count": 3, "formatter_count": 1}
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
        assert after["timing"] == before["timing"]
        # 会话快照是当前时刻口径：删掉的会话不再计数
        assert after["sessions"]["total"] == 0

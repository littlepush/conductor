"""Read-only token and task timing aggregation for GET /api/stats.

Definitions are in api.md §14:

- All time windows are computed in UTC; a turn / job belongs to a window by created_at;
- ``daily_days`` governs every windowed metric that follows the page's
  7d / 30d switch: turns, jobs, daily_turns, tokens, provider_share and
  outcomes, including task timing. It defaults to 7 and only accepts 7 / 30,
  any other value -> 400;
- sessions is the state at the current moment (no window);
- The store fetches the saved usage and timing fields needed by statistics;
  grouping and summing happen in Python without SQLite JSON functions.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from aiohttp import web

from baton.usage import (
    TOKEN_KEYS,
    USAGE_SCHEMA_VERSION,
    USAGE_STATUS_COMPLETE,
    USAGE_STATUS_UNAVAILABLE,
)
from podium.api.errors import bad_request
from podium.appkeys import KEY_STORE
from podium.store import NONTERMINAL_STATUSES

# The only two values daily_days accepts (the 7d / 30d switch of the design)
DAILY_DAYS_DEFAULT = 7
DAILY_DAYS_CHOICES = (7, 30)
TOKEN_RESPONSE_KEYS = ("input", "output", "cache_read", "cache_write", "reasoning_output")
TIMING_METRICS = ("wall", "tool", "human", "agent")
HISTOGRAM_BOUNDS = (
    (1, 1_000),
    (1_000, 10_000),
    (10_000, 60_000),
    (60_000, 300_000),
    (300_000, 900_000),
    (900_000, 3_600_000),
    (3_600_000, None),
)


def _parse_daily_days(request: web.Request) -> int | web.Response:
    """Parse ?daily_days= (default 7; only 7 / 30 accepted, anything else 400)."""
    raw = request.query.get("daily_days")
    if raw is None:
        return DAILY_DAYS_DEFAULT
    try:
        value = int(raw)
    except ValueError:
        return bad_request("daily_days only accepts 7 or 30")
    if value not in DAILY_DAYS_CHOICES:
        return bad_request("daily_days only accepts 7 or 30")
    return value


def _iso(dt: datetime) -> str:
    """datetime -> the UTC millisecond string in the same format as the in-database created_at (lexicographically comparable)."""
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_ts(value: str) -> datetime:
    """An in-database ISO 8601 timestamp -> an aware datetime."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _round_pct(part: int | float, total: int | float) -> int:
    """The percentage rounded (round half up; 0 when total is 0)."""
    if not total:
        return 0
    return int(part * 100 / total + 0.5)


def _round_pct_series(counts: list[int]) -> list[int]:
    """Round a set of percentages by the largest remainder method, so they sum to exactly 100.

    Rounding each segment on its own (``_round_pct``) can leave the sum one or two
    points short of 100 and the stacked outcome bar would not fill the track. The
    method: floor every segment first, then hand the leftover points to the
    largest fractional remainders (ties go to the earlier entry, which is the
    larger count because the caller sorts by count descending). When the total is
    0 every segment is 0.
    """
    total = sum(counts)
    if not total:
        return [0] * len(counts)
    exact = [count * 100 / total for count in counts]
    floors = [int(value) for value in exact]
    remaining = 100 - sum(floors)
    order = sorted(range(len(counts)), key=lambda i: exact[i] - floors[i], reverse=True)
    for i in order[:remaining]:
        floors[i] += 1
    return floors


def _load_json_object(value: str | None) -> dict[str, Any] | None:
    """Load a saved JSON object, returning None for a missing value."""
    if value is None:
        return None
    return cast(dict[str, Any], json.loads(value))


def _usage_category(usage: dict[str, Any] | None) -> str:
    """Classify saved task usage for coverage reporting."""
    if usage is None:
        return USAGE_STATUS_UNAVAILABLE
    if usage.get("usage_schema_version") != USAGE_SCHEMA_VERSION:
        return "unverified"
    return str(usage["usage_status"])


def _complete_tokens(usage: dict[str, Any]) -> tuple[int, int, int, int, int]:
    """Return the five mutually exclusive token values from complete v2 usage."""
    return (
        int(usage[TOKEN_KEYS[0]]),
        int(usage[TOKEN_KEYS[1]]),
        int(usage[TOKEN_KEYS[2]]),
        int(usage[TOKEN_KEYS[3]]),
        int(usage[TOKEN_KEYS[4]]),
    )


def _empty_tokens() -> dict[str, int]:
    """Create an empty token group used by daily and provider totals."""
    return {**{key: 0 for key in TOKEN_RESPONSE_KEYS}, "total": 0, "reported_turns": 0}


def _add_tokens(target: dict[str, int], values: tuple[int, int, int, int, int]) -> None:
    """Add one complete task or provider usage object to a token group."""
    for key, value in zip(TOKEN_RESPONSE_KEYS, values, strict=True):
        target[key] += value
        target["total"] += value
    target["reported_turns"] += 1


def _nearest_rank(values: list[int], percentile: float) -> int | None:
    """Return a nearest-rank percentile from integer samples."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(percentile * len(ordered)) - 1]


def _duration_summary(samples: list[dict[str, int]]) -> dict[str, int | float | None]:
    """Summarize complete task timing samples."""
    wall_values = [sample["wall_ms"] for sample in samples]
    count = len(samples)
    wall_ms = sum(wall_values)
    return {
        "count": count,
        "wall_ms": wall_ms,
        "tool_ms": sum(sample["tool_ms"] for sample in samples),
        "human_ms": sum(sample["human_ms"] for sample in samples),
        "agent_ms": sum(sample["agent_ms"] for sample in samples),
        "mean_wall_ms": wall_ms / count if count else None,
        "p50_wall_ms": _nearest_rank(wall_values, 0.5),
        "p95_wall_ms": _nearest_rank(wall_values, 0.95),
    }


def _duration_histogram(metric: str, samples: list[dict[str, int]]) -> dict[str, Any]:
    """Build the fixed timing distribution for one metric."""
    values = [sample[f"{metric}_ms"] for sample in samples]
    bins = [{"lower_ms": lower, "upper_ms": upper, "count": 0} for lower, upper in HISTOGRAM_BOUNDS]
    for value in values:
        if value == 0:
            continue
        for item in bins:
            upper = item["upper_ms"]
            if value >= item["lower_ms"] and (upper is None or value < upper):
                item["count"] += 1
                break
    return {
        "metric": metric,
        "count": len(values),
        "zero_count": sum(value == 0 for value in values),
        "p50_ms": _nearest_rank(values, 0.5),
        "p95_ms": _nearest_rank(values, 0.95),
        "bins": bins,
    }


async def get_stats(request: web.Request) -> web.Response:
    """Return the token, task timing, activity, and coverage statistics in api.md §14."""
    daily_days = _parse_daily_days(request)
    if isinstance(daily_days, web.Response):
        return daily_days
    store = request.app[KEY_STORE]
    now = datetime.now(UTC)
    # The turn query covers both the preceding comparison window and the six
    # dates needed for the rolling seven-day chart. The job query only needs
    # the current window.
    today = now.date()
    cur_start = datetime.combine(today - timedelta(days=daily_days - 1), datetime.min.time(), UTC)
    next_start = datetime.combine(today + timedelta(days=1), datetime.min.time(), UTC)
    prev_start = cur_start - timedelta(days=daily_days)
    history_start = cur_start - timedelta(days=6)
    turn_rows = await store.stats_turn_rows(_iso(min(prev_start, history_start)))
    job_rows = await store.stats_job_rows(_iso(cur_start))
    sessions = await store.stats_session_snapshot()

    days = [(today - timedelta(days=i)).isoformat() for i in range(daily_days - 1, -1, -1)]
    history_days = [
        (today - timedelta(days=i)).isoformat() for i in range(daily_days + 5, daily_days - 1, -1)
    ]

    cur_turns = 0
    prev_turns = 0
    token_totals = _empty_tokens()
    provider_totals: dict[str, int] = {}
    outcome_counts: dict[str, int] = {}
    daily_counts = {day: 0 for day in days}
    provider_breakdown: dict[str, dict[str, int]] = {}
    daily_breakdown = {day: _empty_tokens() for day in days}
    history_breakdown = {day: _empty_tokens() for day in history_days}
    daily_providers: dict[str, dict[str, dict[str, int]]] = {day: {} for day in days}
    usage_coverage = {
        "reported_turns": 0,
        "partial_turns": 0,
        "unavailable_turns": 0,
        "unverified_turns": 0,
    }
    timing_coverage = {
        "ended_turns": 0,
        "samples": 0,
        "incomplete_turns": 0,
        "interrupted_turns": 0,
        "unreported_turns": 0,
        "in_progress_turns": 0,
    }
    timing_samples: list[dict[str, int]] = []
    daily_timing = {
        day: {
            "ended_turns": 0,
            "unreported_turns": 0,
            "incomplete_turns": 0,
            "interrupted_turns": 0,
            "samples": [],
        }
        for day in days
    }
    for row in turn_rows:
        ts = _parse_ts(row["created_at"])
        day = ts.date().isoformat()
        if day in daily_counts and cur_start <= ts < next_start:
            daily_counts[day] += 1
        if history_start <= ts < cur_start and day in history_breakdown:
            usage = _load_json_object(row["usage_json"])
            if _usage_category(usage) == USAGE_STATUS_COMPLETE:
                _add_tokens(history_breakdown[day], _complete_tokens(usage))
        if cur_start <= ts < next_start:
            cur_turns += 1
            usage = _load_json_object(row["usage_json"])
            usage_category = _usage_category(usage)
            coverage_key = (
                "reported_turns"
                if usage_category == USAGE_STATUS_COMPLETE
                else f"{usage_category}_turns"
            )
            usage_coverage[coverage_key] += 1
            if usage_category == USAGE_STATUS_COMPLETE:
                values = _complete_tokens(usage)
                _add_tokens(token_totals, values)
                _add_tokens(daily_breakdown[day], values)
                provider_usage = json.loads(row["provider_usage_json"] or "[]")
                for entry in provider_usage:
                    provider = entry["provider"]
                    provider_values = _complete_tokens(entry["usage"])
                    _add_tokens(
                        provider_breakdown.setdefault(provider, _empty_tokens()), provider_values
                    )
                    _add_tokens(
                        daily_providers[day].setdefault(provider, _empty_tokens()),
                        provider_values,
                    )
                    provider_totals[provider] = provider_totals.get(provider, 0) + sum(
                        provider_values
                    )

            if row["status"] not in NONTERMINAL_STATUSES:
                timing_coverage["ended_turns"] += 1
                daily_timing[day]["ended_turns"] += 1
                timing = _load_json_object(row["timing_json"])
                if timing is None:
                    timing_coverage["unreported_turns"] += 1
                    daily_timing[day]["unreported_turns"] += 1
                elif timing["status"] == "complete":
                    sample = {
                        key: int(timing[key])
                        for key in ("wall_ms", "tool_ms", "human_ms", "agent_ms")
                    }
                    timing_coverage["samples"] += 1
                    timing_samples.append(sample)
                    daily_timing[day]["samples"].append(sample)
                else:
                    timing_key = f"{timing['status']}_turns"
                    timing_coverage[timing_key] += 1
                    daily_timing[day][timing_key] += 1
            else:
                timing_coverage["in_progress_turns"] += 1
            outcome_counts[row["status"]] = outcome_counts.get(row["status"], 0) + 1
        elif prev_start <= ts < cur_start:
            prev_turns += 1

    jobs_count = len(job_rows)
    formatter_count = sum(1 for row in job_rows if row["kind"] == "formatter")

    total_tokens = token_totals["total"]
    share_sorted = sorted(provider_totals.items(), key=lambda item: (-item[1], item[0]))
    outcomes_sorted = sorted(outcome_counts.items(), key=lambda kv: kv[1], reverse=True)
    outcome_pcts = _round_pct_series([count for _, count in outcomes_sorted])

    return web.json_response(
        {
            "generated_at": _iso(now),
            "turns": {
                "count": cur_turns,
                "prev_count": prev_turns,
                # The comparison keeps 1 decimal place; null faithfully when the previous window is 0
                "delta_pct": (
                    round((cur_turns - prev_turns) * 100 / prev_turns, 1) if prev_turns else None
                ),
            },
            "jobs": {"count": jobs_count, "formatter_count": formatter_count},
            "tokens": {
                **{key: token_totals[key] for key in TOKEN_RESPONSE_KEYS},
                "total": total_tokens,
                "available": usage_coverage["reported_turns"] > 0,
            },
            "sessions": sessions,
            "range": {"start": days[0], "end": days[-1]},
            "coverage": {"turns": cur_turns, **usage_coverage},
            "provider_tokens": [
                {"provider": provider, **provider_breakdown[provider]}
                for provider, _ in share_sorted
            ],
            "daily_tokens": [
                {
                    "date": day,
                    **daily_breakdown[day],
                    "providers": [
                        {"provider": provider, **values}
                        for provider, values in sorted(daily_providers[day].items())
                    ],
                }
                for day in days
            ],
            "trend_history": [{"date": day, **history_breakdown[day]} for day in history_days],
            "daily_turns": [{"date": day, "count": daily_counts[day]} for day in days],
            "provider_share": [
                {
                    "provider": provider,
                    "tokens": tokens,
                    "pct": _round_pct(tokens, total_tokens),
                }
                for provider, tokens in share_sorted
                if tokens > 0
            ],
            "outcomes": [
                {"status": status, "count": count, "pct": outcome_pcts[index]}
                for index, (status, count) in enumerate(outcomes_sorted)
            ],
            "timing": {
                "version": 1,
                "available": timing_coverage["samples"] > 0,
                "coverage": timing_coverage,
                "summary": _duration_summary(timing_samples),
                "daily": [
                    {
                        "date": day,
                        "ended_turns": daily_timing[day]["ended_turns"],
                        "unreported_turns": daily_timing[day]["unreported_turns"],
                        "incomplete_turns": daily_timing[day]["incomplete_turns"],
                        "interrupted_turns": daily_timing[day]["interrupted_turns"],
                        "summary": _duration_summary(daily_timing[day]["samples"]),
                    }
                    for day in days
                ],
                "histograms": [
                    _duration_histogram(metric, timing_samples) for metric in TIMING_METRICS
                ],
            },
        }
    )


def register_routes(app: web.Application) -> None:
    """Mount the token and task timing statistics route."""
    app.router.add_get("/api/stats", get_stats)

"""The usage stats endpoint (W7 / T8): the read-only aggregation of GET /api/stats.

The data source of the metric groups of the Storage page of design S3.5.
Readings (api.md §14):

- All time windows are computed in UTC; a turn / job belongs to a window by created_at;
- ``daily_days`` governs every windowed metric that follows the page's
  7d / 30d switch: turns, jobs, daily_turns, tokens, provider_share and
  outcomes. It defaults to 7 and only accepts 7 / 30, any other value -> 400;
- sessions is the state at the current moment (no window);
- The data volume of a single-machine personal deployment is small: the store
  fetches only the few columns the stats need, and the grouping and summing
  are done in Python in this module, without relying on the SQLite JSON
  functions.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from aiohttp import web

from podium.api.errors import bad_request
from podium.appkeys import KEY_STORE

# The only two values daily_days accepts (the 7d / 30d switch of the design)
DAILY_DAYS_DEFAULT = 7
DAILY_DAYS_CHOICES = (7, 30)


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


def _usage_tokens(usage_json: str | None) -> tuple[float, float, float, float, float, bool]:
    """The usage_json of a turn row -> (input, output, cache_read, cache_write, reasoning_output, whether token data is present).

    The five token categories are mutually exclusive (the same contract as the
    local snapshot v1 of kimi-builders/usage): input excludes cache reads and
    cache writes, output excludes reasoning output. A row without token data
    (usage null, or only context occupation keys such as used / size / cost)
    returns (0, 0, 0, 0, 0, False).
    """
    if not usage_json:
        return 0, 0, 0, 0, 0, False
    try:
        usage = json.loads(usage_json)
    except (json.JSONDecodeError, TypeError):
        return 0, 0, 0, 0, 0, False
    if not isinstance(usage, dict):
        return 0, 0, 0, 0, 0, False

    def _number(key: str) -> float:
        value = usage.get(key)
        return value if isinstance(value, (int, float)) else 0

    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens")
    cache_read_tokens = usage.get("cache_read_tokens")
    cache_write_tokens = usage.get("cache_write_tokens")
    reasoning_output_tokens = usage.get("reasoning_output_tokens")
    has_tokens = any(
        isinstance(value, (int, float))
        for value in (
            input_tokens,
            output_tokens,
            cache_read_tokens,
            cache_write_tokens,
            reasoning_output_tokens,
        )
    )
    return (
        _number("input_tokens"),
        _number("output_tokens"),
        _number("cache_read_tokens"),
        _number("cache_write_tokens"),
        _number("reasoning_output_tokens"),
        has_tokens,
    )


async def get_stats(request: web.Request) -> web.Response:
    """GET /api/stats: the read-only aggregation of the metric groups (the response structure is api.md §14)."""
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
    tokens_input: float = 0
    tokens_output: float = 0
    tokens_cache_read: float = 0
    tokens_cache_write: float = 0
    tokens_reasoning_output: float = 0
    tokens_available = False
    provider_tokens: dict[str, float] = {}
    outcome_counts: dict[str, int] = {}
    daily_counts = {day: 0 for day in days}
    token_keys = ("input", "output", "cache_read", "cache_write", "reasoning_output")

    def empty_tokens() -> dict[str, float | int]:
        return {**{key: 0 for key in token_keys}, "total": 0, "reported_turns": 0}

    provider_breakdown: dict[str, dict[str, float | int]] = {}
    daily_breakdown = {day: empty_tokens() for day in days}
    history_breakdown = {day: empty_tokens() for day in history_days}
    daily_providers: dict[str, dict[str, dict[str, float | int]]] = {day: {} for day in days}
    reported_turns = 0
    for row in turn_rows:
        ts = _parse_ts(row["created_at"])
        day = ts.date().isoformat()
        if day in daily_counts and cur_start <= ts < next_start:
            daily_counts[day] += 1
        if history_start <= ts < cur_start and day in history_breakdown:
            values = _usage_tokens(row["usage_json"])
            if values[-1]:
                target = history_breakdown[day]
                for key, value in zip(token_keys, values[:5], strict=True):
                    target[key] += value
                    target["total"] += value
                target["reported_turns"] += 1
        if cur_start <= ts < next_start:
            cur_turns += 1
            (
                input_tokens,
                output_tokens,
                cache_read_tokens,
                cache_write_tokens,
                reasoning_output_tokens,
                has_tokens,
            ) = _usage_tokens(row["usage_json"])
            if has_tokens:
                tokens_available = True
                reported_turns += 1
                tokens_input += input_tokens
                tokens_output += output_tokens
                tokens_cache_read += cache_read_tokens
                tokens_cache_write += cache_write_tokens
                tokens_reasoning_output += reasoning_output_tokens
                provider = row["provider"] or "unknown"
                values = (
                    input_tokens,
                    output_tokens,
                    cache_read_tokens,
                    cache_write_tokens,
                    reasoning_output_tokens,
                )
                for target in (
                    provider_breakdown.setdefault(provider, empty_tokens()),
                    daily_breakdown[day],
                    daily_providers[day].setdefault(provider, empty_tokens()),
                ):
                    for key, value in zip(token_keys, values, strict=True):
                        target[key] += value
                        target["total"] += value
                    target["reported_turns"] += 1
                provider_tokens[provider] = provider_tokens.get(provider, 0) + sum(values)
            outcome_counts[row["status"]] = outcome_counts.get(row["status"], 0) + 1
        elif prev_start <= ts < cur_start:
            prev_turns += 1

    jobs_count = len(job_rows)
    formatter_count = sum(1 for row in job_rows if row["kind"] == "formatter")

    total_tokens = (
        tokens_input
        + tokens_output
        + tokens_cache_read
        + tokens_cache_write
        + tokens_reasoning_output
    )
    share_sorted = sorted(provider_tokens.items(), key=lambda kv: kv[1], reverse=True)
    outcomes_sorted = sorted(outcome_counts.items(), key=lambda kv: kv[1], reverse=True)
    outcome_pcts = _round_pct_series([count for _, count in outcomes_sorted])

    return web.json_response(
        {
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
                "input": tokens_input,
                "output": tokens_output,
                "cache_read": tokens_cache_read,
                "cache_write": tokens_cache_write,
                "reasoning_output": tokens_reasoning_output,
                "total": total_tokens,
                "available": tokens_available,
            },
            "sessions": sessions,
            "range": {"start": days[0], "end": days[-1]},
            "coverage": {"turns": cur_turns, "reported_turns": reported_turns},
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
        }
    )


def register_routes(app: web.Application) -> None:
    """Mount the usage stats routes (GET /api/stats)."""
    app.router.add_get("/api/stats", get_stats)

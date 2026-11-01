"""The usage stats endpoint (W7 / T8): the read-only aggregation of GET /api/stats.

The data source of the seven metric groups of the Storage page of design S3.5.
Readings (api.md §14):

- All time windows are computed in UTC; a turn / job belongs to a window by created_at;
- ``daily_days`` governs every windowed metric that follows the page's
  7d / 30d switch: daily_turns, tokens, provider_share and outcomes. It
  defaults to 7 and only accepts 7 / 30, any other value -> 400;
- The fixed-window metrics take no parameters: turns_7d / jobs_7d /
  tokens_7d are fixed at 7 days, and sessions is the state at the current
  moment (no window);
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
# Fixed windows: turns / jobs / tokens_7d are fixed at 7 days
TURNS_WINDOW_DAYS = 7


def _parse_daily_days(request: web.Request) -> int | web.Response:
    """Parse ?daily_days= (default 7; only 7 / 30 accepted, anything else 400)."""
    raw = request.query.get("daily_days")
    if raw is None:
        return DAILY_DAYS_DEFAULT
    try:
        value = int(raw)
    except ValueError:
        return bad_request("daily_days 只接受 7 或 30")
    if value not in DAILY_DAYS_CHOICES:
        return bad_request("daily_days 只接受 7 或 30")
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


def _usage_tokens(usage_json: str | None) -> tuple[float, float, bool]:
    """The usage_json of a turn row -> (input_tokens, output_tokens, whether token data is present).

    A row without token data (usage null, or only context occupation keys such
    as used / size / cost) returns (0, 0, False).
    """
    if not usage_json:
        return 0, 0, False
    try:
        usage = json.loads(usage_json)
    except (json.JSONDecodeError, TypeError):
        return 0, 0, False
    if not isinstance(usage, dict):
        return 0, 0, False
    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens")
    has_tokens = isinstance(input_tokens, (int, float)) or isinstance(output_tokens, (int, float))
    return (
        input_tokens if isinstance(input_tokens, (int, float)) else 0,
        output_tokens if isinstance(output_tokens, (int, float)) else 0,
        has_tokens,
    )


async def get_stats(request: web.Request) -> web.Response:
    """GET /api/stats: the read-only aggregation of the metric groups (the response structure is api.md §14)."""
    daily_days = _parse_daily_days(request)
    if isinstance(daily_days, web.Response):
        return daily_days
    store = request.app[KEY_STORE]
    now = datetime.now(UTC)
    # The turn rows are fetched in one go, covering the widest window any
    # metric needs: the 7-day comparison of turns_7d looks back 14 days, and
    # the daily_days-governed windows (daily_turns / tokens / provider_share /
    # outcomes) look back daily_days days; the job rows only need 7 days
    turn_rows = await store.stats_turn_rows(
        _iso(now - timedelta(days=max(daily_days, 2 * TURNS_WINDOW_DAYS)))
    )
    job_rows = await store.stats_job_rows(_iso(now - timedelta(days=TURNS_WINDOW_DAYS)))
    sessions = await store.stats_session_snapshot()

    cur_start = now - timedelta(days=TURNS_WINDOW_DAYS)  # the start of the current 7-day window
    prev_start = now - timedelta(
        days=2 * TURNS_WINDOW_DAYS
    )  # the start of the previous 7-day window
    window_start = now - timedelta(days=daily_days)  # the daily_days-governed window
    days = [(now - timedelta(days=i)).date().isoformat() for i in range(daily_days - 1, -1, -1)]

    cur_turns = 0
    prev_turns = 0
    tokens_input: float = 0
    tokens_output: float = 0
    tokens_available = False
    tokens_7d_input: float = 0
    tokens_7d_output: float = 0
    tokens_7d_available = False
    provider_tokens: dict[str, float] = {}
    outcome_counts: dict[str, int] = {}
    daily_counts = {day: 0 for day in days}
    for row in turn_rows:
        ts = _parse_ts(row["created_at"])
        day = ts.date().isoformat()
        if day in daily_counts:
            daily_counts[day] += 1
        if ts >= cur_start:
            cur_turns += 1
        elif ts >= prev_start:
            prev_turns += 1
        if ts >= window_start:
            input_tokens, output_tokens, has_tokens = _usage_tokens(row["usage_json"])
            if has_tokens:
                tokens_available = True
                tokens_input += input_tokens
                tokens_output += output_tokens
                provider = row["provider"]
                if provider:
                    provider_tokens[provider] = (
                        provider_tokens.get(provider, 0) + input_tokens + output_tokens
                    )
            outcome_counts[row["status"]] = outcome_counts.get(row["status"], 0) + 1
            if has_tokens and ts >= cur_start:
                # tokens_7d is fixed at 7 days regardless of daily_days
                tokens_7d_available = True
                tokens_7d_input += input_tokens
                tokens_7d_output += output_tokens

    jobs_count = len(job_rows)
    formatter_count = sum(1 for row in job_rows if row["kind"] == "formatter")

    total_tokens = tokens_input + tokens_output
    share_sorted = sorted(provider_tokens.items(), key=lambda kv: kv[1], reverse=True)
    outcomes_sorted = sorted(outcome_counts.items(), key=lambda kv: kv[1], reverse=True)
    total_turns_windowed = sum(outcome_counts.values())

    return web.json_response(
        {
            "turns_7d": {
                "count": cur_turns,
                "prev_count": prev_turns,
                # The comparison keeps 1 decimal place; null faithfully when the previous window is 0
                "delta_pct": (
                    round((cur_turns - prev_turns) * 100 / prev_turns, 1) if prev_turns else None
                ),
            },
            "jobs_7d": {"count": jobs_count, "formatter_count": formatter_count},
            "tokens_7d": {
                "input": tokens_7d_input,
                "output": tokens_7d_output,
                "total": tokens_7d_input + tokens_7d_output,
                "available": tokens_7d_available,
            },
            "tokens": {
                "input": tokens_input,
                "output": tokens_output,
                "total": total_tokens,
                "available": tokens_available,
            },
            "sessions": sessions,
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
                {"status": status, "count": count, "pct": _round_pct(count, total_turns_windowed)}
                for status, count in outcomes_sorted
            ],
        }
    )


def register_routes(app: web.Application) -> None:
    """Mount the usage stats routes (GET /api/stats)."""
    app.router.add_get("/api/stats", get_stats)

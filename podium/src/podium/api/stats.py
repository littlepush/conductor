"""用量统计接口（W7 / T8）：GET /api/stats 只读聚合。

设计稿 S3.5 Storage 页七组指标的数据来源。口径（api.md §14）：

- 时间窗口全部按 UTC 计算；turn / job 归属窗口看 created_at；
- ``daily_days`` 只作用于 daily_turns（设计稿中仅 DAILY TURNS 卡片有
  7d / 30d 切换），缺省 7，只接受 7 / 30，其余值 400；
- 其余指标为固定窗口，不收参数：turns_7d / jobs_7d 固定 7 天，
  tokens_30d / provider_share_30d / outcomes_30d 固定 30 天，
  sessions 为当前时点状态（无窗口）；
- 单机个人数据量小：store 只取统计需要的几列，分组与求和在本模块的
  Python 侧做，不依赖 SQLite 的 JSON 函数。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from aiohttp import web

from podium.api.errors import bad_request
from podium.appkeys import KEY_STORE

# daily_days 只接受的两个取值（设计稿的 7d / 30d 切换）
DAILY_DAYS_DEFAULT = 7
DAILY_DAYS_CHOICES = (7, 30)
# 固定窗口：turns / jobs 7 天，tokens / provider_share / outcomes 30 天
TURNS_WINDOW_DAYS = 7
TOKENS_WINDOW_DAYS = 30


def _parse_daily_days(request: web.Request) -> int | web.Response:
    """解析 ?daily_days=（缺省 7；只接受 7 / 30，其余 400）。"""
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
    """datetime → 库内 created_at 同格式的 UTC 毫秒字符串（字典序可比）。"""
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_ts(value: str) -> datetime:
    """库内 ISO 8601 时间戳 → aware datetime。"""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _round_pct(part: int | float, total: int | float) -> int:
    """占比百分数取整（四舍五入；total 为 0 时 0）。"""
    if not total:
        return 0
    return int(part * 100 / total + 0.5)


def _usage_tokens(usage_json: str | None) -> tuple[float, float, bool]:
    """turn 行 usage_json → (input_tokens, output_tokens, 是否带 token 数据)。

    不带 token 数据的行（usage 为 null、或只有 used / size / cost 等
    上下文占用键）返回 (0, 0, False)。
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
    """GET /api/stats：七组指标的只读聚合（响应结构见 api.md §14）。"""
    daily_days = _parse_daily_days(request)
    if isinstance(daily_days, web.Response):
        return daily_days
    store = request.app[KEY_STORE]
    now = datetime.now(UTC)
    # turn 行一次取回 30 天（覆盖全部 30 天窗口指标；7 天环比的上一窗口
    # [now-14d, now-7d) 也在其中）；job 行只需 7 天
    turn_rows = await store.stats_turn_rows(_iso(now - timedelta(days=TOKENS_WINDOW_DAYS)))
    job_rows = await store.stats_job_rows(_iso(now - timedelta(days=TURNS_WINDOW_DAYS)))
    sessions = await store.stats_session_snapshot()

    cur_start = now - timedelta(days=TURNS_WINDOW_DAYS)  # 本 7 天窗口起点
    prev_start = now - timedelta(days=2 * TURNS_WINDOW_DAYS)  # 上 7 天窗口起点
    days = [(now - timedelta(days=i)).date().isoformat() for i in range(daily_days - 1, -1, -1)]

    cur_turns = 0
    prev_turns = 0
    tokens_input: float = 0
    tokens_output: float = 0
    tokens_available = False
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

    jobs_count = len(job_rows)
    formatter_count = sum(1 for row in job_rows if row["kind"] == "formatter")

    total_tokens = tokens_input + tokens_output
    share_sorted = sorted(provider_tokens.items(), key=lambda kv: kv[1], reverse=True)
    outcomes_sorted = sorted(outcome_counts.items(), key=lambda kv: kv[1], reverse=True)
    total_turns_30d = len(turn_rows)

    return web.json_response(
        {
            "turns_7d": {
                "count": cur_turns,
                "prev_count": prev_turns,
                # 环比保留 1 位小数；上一窗口为 0 时无法计算，如实 null
                "delta_pct": (
                    round((cur_turns - prev_turns) * 100 / prev_turns, 1) if prev_turns else None
                ),
            },
            "jobs_7d": {"count": jobs_count, "formatter_count": formatter_count},
            "tokens_30d": {
                "input": tokens_input,
                "output": tokens_output,
                "total": total_tokens,
                "available": tokens_available,
            },
            "sessions": sessions,
            "daily_turns": [{"date": day, "count": daily_counts[day]} for day in days],
            "provider_share_30d": [
                {
                    "provider": provider,
                    "tokens": tokens,
                    "pct": _round_pct(tokens, total_tokens),
                }
                for provider, tokens in share_sorted
                if tokens > 0
            ],
            "outcomes_30d": [
                {"status": status, "count": count, "pct": _round_pct(count, total_turns_30d)}
                for status, count in outcomes_sorted
            ],
        }
    )


def register_routes(app: web.Application) -> None:
    """挂用量统计路由（GET /api/stats）。"""
    app.router.add_get("/api/stats", get_stats)

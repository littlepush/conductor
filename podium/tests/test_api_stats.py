"""GET /api/stats 用量统计端点测试（W7 / T8）。

覆盖（api.md §14 口径）：
- 七组指标与构造数据逐一断言（turns_7d 环比、jobs_7d formatter_count
  按 kind='formatter' 行数、tokens_30d 求和、provider_share_30d 占比、
  outcomes_30d 状态全集、daily_turns 按天补零）；
- daily_days 缺省 7、只作用于 daily_turns（其余字段与 30 完全一致）、
  非法值 400；
- tokens_30d.available=false（窗口内 turn 无 token 数据）；
- sessions 三值口径：active = 有在途 turn，waiting = 在途且任一 job
  处于 waiting_human（wait_kind 非空）。

数据全部经 store 直造（统计是纯读聚合，不经过发布链路）；注意
running_podium 启动时会做启动恢复（非终态 turn 置 incomplete），
所以带在途状态的行必须在 app 起来之后再插入。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.ids import new_job_id, new_turn_id


def days_ago(n: float, *, hour: int = 12) -> str:
    """n 天前的 UTC 时间戳（库内 created_at 同格式）。"""
    dt = datetime.now(UTC) - timedelta(days=n)
    dt = dt.replace(hour=hour, minute=0, second=0, microsecond=0)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def hours_ago(n: float) -> str:
    """n 小时前的 UTC 时间戳，先校正到当天固定时点再减（与 days_ago 同一策略）。

    先减再校正的话，UTC 00:00–03:00 运行本文件时「3 小时前」先落到昨天、
    校正时点后仍在昨天，daily_turns 的「今天」断言必然失败；先校正到当天
    6 点再减 n 小时，归属日期恒为今天。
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
    """直插一行 turn（usage 经 update_turn 白名单写入）。"""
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
    """直插一行 job（统计只关心 kind / created_at / wait_kind）。"""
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
    """空库：七组指标全零 / 空集，daily_turns 补零 7 天，tokens available=false。"""
    async with running_podium(podium_config) as pod:
        status, body = await get_stats(pod)
        assert status == 200
        assert body["turns_7d"] == {"count": 0, "prev_count": 0, "delta_pct": None}
        assert body["jobs_7d"] == {"count": 0, "formatter_count": 0}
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
    """七组指标逐一断言（构造数据覆盖两个 7 天窗口、30 天窗口、在途与等待）。"""
    async with running_podium(podium_config) as pod:
        store = pod.store
        sid_normal = await make_session(store, session_id="cs_normal")
        sid_waiting = await make_session(store, session_id="cs_waiting")
        sid_idle = await make_session(store, session_id="cs_idle")

        # ---- turn 行（created_at 决定窗口归属）----
        # 本 7 天窗口 6 条：2 条在途（running + pending，无 usage）+
        # 3 条 completed（2 条带 token）+ 1 条 failed（无 usage）+ 1 条仅用于挂 job 的 turn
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
        # 上一 7 天窗口 2 条（环比基数）
        await add_turn(store, session_id=sid_normal, created_at=days_ago(10))
        await add_turn(store, session_id=sid_normal, created_at=days_ago(12), status="cancelled")
        # 30 天窗口内但 14 天外：1 条带 token（tokens 计入、turns_7d 不计）
        await add_turn(
            store,
            session_id=sid_normal,
            created_at=days_ago(20),
            provider="opencode",
            usage={"input_tokens": 500, "output_tokens": 200},
        )
        # 30 天外：任何指标都不计入
        await add_turn(
            store,
            session_id=sid_normal,
            created_at=days_ago(40),
            usage={"input_tokens": 99999, "output_tokens": 99999},
        )

        # ---- job 行（7 天窗口 4 条，其中 formatter 2 行；8 天外 1 条不计）----
        t_jobs = await add_turn(store, session_id=sid_normal, created_at=days_ago(1))
        await add_job(store, turn_id=t_jobs, session_id=sid_normal, created_at=days_ago(1))
        # formatter 行：format_retry_count=5 重跑过 5 次仍是 1 行——
        # formatter_count 按行计数，不是 format_retry_count 求和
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

        # turns_7d：本窗口 6、上窗口 2、环比 (6-2)/2 = 200.0
        assert body["turns_7d"] == {"count": 6, "prev_count": 2, "delta_pct": 200.0}

        # jobs_7d：5 条（t_jobs 的 4 条 + waiting job 1 条；8 天外的不计），
        # formatter 按行计 2（不是 5+0 的求和）
        assert body["jobs_7d"] == {"count": 5, "formatter_count": 2}

        # tokens_30d：30 天窗口内 3 条带 token（40 天外的巨额不计）
        assert body["tokens_30d"] == {
            "input": 3500,
            "output": 1500,
            "total": 5000,
            "available": True,
        }

        # sessions：3 个会话；cs_waiting 在途（running）、cs_idle 在途（pending）
        # → active=2；cs_waiting 的 job 处于 waiting_human 且 wait_kind 非空 → waiting=1
        assert body["sessions"] == {"total": 3, "active": 2, "waiting": 1}

        # daily_turns：缺省 7 天、按天补零；构造的 turn 每天各落 1 条，只有 4 天前为空
        assert [(d["date"], d["count"]) for d in body["daily_turns"]] == [
            (
                (datetime.now(UTC) - timedelta(days=i)).date().isoformat(),
                0 if i == 4 else 1,
            )
            for i in range(6, -1, -1)
        ]

        # provider_share_30d：opencode 3500（含 20 天前那条的 700）、kimi 1500
        # （fake 不带 token 不出现）；占比四舍五入取整：3500/5000=70、1500/5000=30
        assert body["provider_share_30d"] == [
            {"provider": "opencode", "tokens": 3500, "pct": 70},
            {"provider": "kimi", "tokens": 1500, "pct": 30},
        ]

        # outcomes_30d：30 天窗口内 9 条，按状态全集分组、数量降序
        outcomes = {item["status"]: item for item in body["outcomes_30d"]}
        assert sum(item["count"] for item in body["outcomes_30d"]) == 9
        assert outcomes["completed"] == {"status": "completed", "count": 5, "pct": 56}
        assert outcomes["failed"]["count"] == 1
        assert outcomes["cancelled"]["count"] == 1
        assert outcomes["running"]["count"] == 1
        assert outcomes["pending"]["count"] == 1


@pytest.mark.asyncio
async def test_stats_daily_days_only_affects_daily_turns(podium_config) -> None:
    """daily_days=30：daily_turns 拉满 30 天补零；其余字段与缺省请求逐字段一致。"""
    async with running_podium(podium_config) as pod:
        store = pod.store
        sid = await make_session(store)
        # 15 天前 1 条：daily_days=7 时不在列表内，=30 时才出现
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
        # 其余六组指标不收 daily_days：两请求逐字段一致
        for key in (
            "turns_7d",
            "jobs_7d",
            "tokens_30d",
            "sessions",
            "provider_share_30d",
            "outcomes_30d",
        ):
            assert body30[key] == body7[key], key


@pytest.mark.asyncio
async def test_stats_daily_days_invalid(podium_config) -> None:
    """daily_days 只接受 7 / 30：其余值 400 bad_request。"""
    async with running_podium(podium_config) as pod:
        for query in ("?daily_days=14", "?daily_days=abc", "?daily_days=7.5"):
            status, body = await get_stats(pod, query)
            assert status == 400, query
            assert body["error"]["code"] == "bad_request"


@pytest.mark.asyncio
async def test_stats_tokens_unavailable_without_token_data(podium_config) -> None:
    """窗口内 turn 只有上下文占用键（used / size）时 tokens_30d.available=false。"""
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
        assert body["tokens_30d"] == {
            "input": 0,
            "output": 0,
            "total": 0,
            "available": False,
        }
        assert body["provider_share_30d"] == []

"""MetadataRefresher 测试：预热 / 巡检 / 翻转触发 / 退避 / collecting（Issue #184）。

不启 HTTP：直接构造 Store + Bus + MetadataService + MetadataRefresher，采集子进程
走 fake_baton（FAKE_STDOUT_BY_PROVIDER 按 provider 名注入单 provider 信封）。等待
手段统一用 wait_until 轮询（worker 是后台 task，断言的是落库 / 帧的最终效果）。
"""

import asyncio
import json
import time
from pathlib import Path

import pytest
import pytest_asyncio

from conftest import podium_config  # noqa: F401 - fixture
from podium.bus import Bus, Subscriber
from podium.db import Database
from podium.ids import now_ts
from podium.metadata_refresher import BACKOFF_SEQUENCE, MetadataRefresher
from podium.metadata_service import MetadataService
from podium.store import Store

FAKE_BATON = Path(__file__).parent / "fake_baton.py"


def envelope(provider: str, ok: bool = True) -> str:
    """单 provider 采集信封（baton metadata <provider> --json 的 stdout 形态）。"""
    entry = {"provider": provider, "ok": ok, "models": [{"id": f"{provider}/m", "name": "m"}]}
    return json.dumps({"baton_version": "1.0.0", "generated_at": now_ts(), "providers": [entry]})


class _FrameCapture(Subscriber):
    """server 作用域订阅者：捕帧用。"""

    def __init__(self) -> None:
        self.frames: list[dict] = []
        super().__init__(maxsize=100, on_overflow=lambda: None)

    def enqueue(self, frame: dict) -> bool:
        self.frames.append(frame)
        return True


@pytest_asyncio.fixture
async def store(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    yield store
    await db.close()


@pytest.fixture
def bus_with_capture():
    """真 Bus + server 作用域捕帧订阅者（已订阅）。"""
    bus = Bus()
    capture = _FrameCapture()
    bus.subscribe(subscriber=capture, server=True, sub_id="cap")
    return bus, capture


def set_fake_outputs(monkeypatch: pytest.MonkeyPatch, providers: list[str]) -> None:
    """注入 per-provider 信封输出（不在名单里的 provider 无输出 → 采集失败）。"""
    monkeypatch.setenv(
        "FAKE_STDOUT_BY_PROVIDER", json.dumps({name: envelope(name) for name in providers})
    )
    monkeypatch.setenv("FAKE_EXIT_CODE", "0")


async def wait_until(predicate, timeout: float = 5.0) -> None:
    """轮询等待后台 worker 的最终效果（同步谓词；超时抛 AssertionError）。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"wait_until 超时：条件在 {timeout:.1f} 秒内未成立")


def build_refresher(store: Store, bus: Bus, **kwargs) -> MetadataRefresher:
    service = MetadataService(store=store, baton_exec=str(FAKE_BATON), bus=bus)
    return MetadataRefresher(service=service, store=store, **kwargs)


async def upsert_row(store: Store, name: str, payload: dict, collected_at: str) -> None:
    await store.upsert_metadata_snapshots(
        [
            {
                "cache_key": name,
                "provider": name,
                "workdir": None,
                "payload": payload,
                "collected_at": collected_at,
            }
        ]
    )


# ---- 启动预热 + 巡检 ----


@pytest.mark.asyncio
async def test_patrol_collects_stale_rows_and_broadcasts(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus_with_capture
) -> None:
    """预热首轮：过期行排队采集 + 落库 + 逐 provider 广播 metadata_updated；新鲜行零 spawn。"""
    bus, capture = bus_with_capture
    # 预置：codex 行已过期（2 小时前）、kimi 行新鲜（刚刚）
    stale_ts = "2026-11-13T00:00:00.000Z"
    await upsert_row(store, "codex", {"provider": "codex", "ok": True}, stale_ts)
    await upsert_row(store, "kimi", {"provider": "kimi", "ok": True}, now_ts())
    set_fake_outputs(monkeypatch, ["codex", "kimi"])

    refresher = build_refresher(store, bus)
    refresher.start()
    try:
        await wait_until(lambda: len(capture.frames) >= 1)
        # 只有 codex 被重采（kimi 新鲜不排队）
        assert [f["provider"] for f in capture.frames] == ["codex"]
        frame = capture.frames[0]
        assert frame["frame"] == "metadata_updated"
        assert frame["ok"] is True
        # collecting 清空（任务完成）
        assert refresher.collecting() == []
        # 落库更新（collected_at 被刷新为新时间）
        rows = {name: ca for name, _payload, ca in await store.latest_metadata_entries()}
        assert rows["codex"] > stale_ts
    finally:
        await refresher.stop()


@pytest.mark.asyncio
async def test_patrol_without_known_names_is_noop(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus_with_capture
) -> None:
    """空库且无 Monitor 快照：预热轮无事可做（不抛错、不排队、不发帧）。"""
    bus, capture = bus_with_capture
    set_fake_outputs(monkeypatch, ["codex"])
    refresher = build_refresher(store, bus, patrol_enabled=False)
    refresher.start()
    try:
        due = await refresher._patrol_once()  # noqa: SLF001 - 直跑一轮巡检断言返回空
        assert due == []
        assert capture.frames == []
        assert refresher.collecting() == []
    finally:
        await refresher.stop()


# ---- 翻转触发（observe_snapshot） ----


@pytest.mark.asyncio
async def test_availability_flip_triggers_collection(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus_with_capture
) -> None:
    """observe_snapshot：首轮建基线不触发；翻转的 provider 立即排队采集。"""
    bus, capture = bus_with_capture
    set_fake_outputs(monkeypatch, ["codex", "kimi", "zcode"])
    refresher = build_refresher(store, bus, patrol_enabled=False)
    refresher.start()
    try:
        refresher.observe_snapshot({"codex": True, "kimi": True})  # 基线
        assert refresher.collecting() == []
        # 后装 zcode：翻转触发
        refresher.observe_snapshot({"codex": True, "kimi": True, "zcode": True})
        await wait_until(lambda: any(f["provider"] == "zcode" for f in capture.frames))
        # zcode 之外不重采
        assert [f["provider"] for f in capture.frames] == ["zcode"]
    finally:
        await refresher.stop()


# ---- request_all（手动强刷通道） ----


@pytest.mark.asyncio
async def test_request_all_falls_back_to_providers_list(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus_with_capture
) -> None:
    """库空且无快照时，request_all 现场 spawn providers list 兜底拿名单。"""
    bus, capture = bus_with_capture
    set_fake_outputs(monkeypatch, ["codex", "kimi"])
    monkeypatch.setenv(
        "FAKE_STDOUT", json.dumps({"providers": [{"name": "codex"}, {"name": "kimi"}]})
    )
    refresher = build_refresher(store, bus, patrol_enabled=False)
    refresher.start()
    try:
        queued = await refresher.request_all(force=True)
        assert queued == ["codex", "kimi"]
        await wait_until(lambda: len(capture.frames) == 2)
        assert refresher.collecting() == []
    finally:
        await refresher.stop()


# ---- 失败退避 ----


@pytest.mark.asyncio
async def test_failure_backoff_and_force_reset(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus_with_capture
) -> None:
    """采集失败：记退避（不发帧不落库）、巡检跳过未到期者；force 复位后可重试。"""
    bus, capture = bus_with_capture
    monkeypatch.setenv("FAKE_EXIT_CODE", "2")  # 无信封 → metadata_failed
    monkeypatch.setenv("FAKE_STDOUT_BY_PROVIDER", json.dumps({}))
    await upsert_row(store, "codex", {"provider": "codex", "ok": True}, "2026-11-13T00:00:00.000Z")
    refresher = build_refresher(store, bus, patrol_enabled=False)
    refresher.start()
    try:
        refresher.request(["codex"])
        await wait_until(lambda: refresher.collecting() == [] and "codex" in refresher._backoff)  # noqa: SLF001
        assert refresher._backoff["codex"][0] == 1  # noqa: SLF001 - 连续失败次数
        # 巡检轮跳过退避未到期的 provider
        assert await refresher._patrol_once() == []  # noqa: SLF001
        assert capture.frames == []
        # 连续失败按序列递增计数
        refresher.request(["codex"])
        await wait_until(lambda: refresher._backoff.get("codex", (0, 0.0))[0] == 2)  # noqa: SLF001
        # force 复位：退避清空、重新排队
        refresher.request(["codex"], force=True)
        assert "codex" not in refresher._backoff  # noqa: SLF001
        await wait_until(lambda: refresher._backoff.get("codex", (0, 0.0))[0] == 1)  # noqa: SLF001
        # 序列封顶值钉死（60 → 120 → 240 → 600）
        assert BACKOFF_SEQUENCE == (60.0, 120.0, 240.0, 600.0)
    finally:
        await refresher.stop()


# ---- 旧全量行清理 ----


@pytest.mark.asyncio
async def test_start_cleans_legacy_full_row(store: Store, bus_with_capture) -> None:
    """启动时删除旧全量行（cache_key=''），条目行保留。"""
    bus, _capture = bus_with_capture
    await store.upsert_metadata_snapshots(
        [
            {
                "cache_key": "",
                "provider": "",
                "workdir": None,
                "payload": {"providers": []},
                "collected_at": now_ts(),
            },
            {
                "cache_key": "codex",
                "provider": "codex",
                "workdir": None,
                "payload": {"provider": "codex", "ok": True},
                "collected_at": now_ts(),
            },
        ]
    )
    refresher = build_refresher(store, bus, patrol_enabled=False)
    refresher.start()
    try:
        # 清理是异步 create_task，轮询到全量行消失（同步读不需要缓存层）
        async def full_row_gone() -> bool:
            return await store.get_fresh_metadata_snapshot("", ttl=999999, now=now_ts()) is None

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if await full_row_gone():
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("旧全量行在 5 秒内未被清理")
        entries = {name for name, _payload, _ca in await store.latest_metadata_entries()}
        assert entries == {"codex"}
    finally:
        await refresher.stop()

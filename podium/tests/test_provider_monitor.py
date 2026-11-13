"""ProviderMonitor 测试：可用性探测、变化 diff、推送与快照失效（Issue #178）。

解析纯函数用穷举样本钉死；probe_once 的 diff / 推送 / 失效链路经 fake_baton
（FAKE_STDOUT 注入 providers list --json 快照）+ 真 Store + 真 Bus（server 作用域
订阅者捕帧）验证。
"""

import json
from pathlib import Path

import pytest
import pytest_asyncio

from conftest import podium_config  # noqa: F401 - fixture
from podium.bus import Bus, Subscriber
from podium.db import Database
from podium.provider_monitor import ProviderMonitor, parse_providers_snapshot
from podium.store import Store

FAKE_BATON = Path(__file__).parent / "fake_baton.py"

SNAPSHOT_ALL_OK = {
    "providers": [
        {"name": "codex", "available": True},
        {"name": "kimi", "available": True},
    ]
}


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
def bus():
    """真 Bus（用例在 fixture 或用例内订阅 server 作用域捕帧者）。"""
    return Bus()


@pytest.fixture
def capture(bus: Bus):
    """server 作用域捕帧订阅者（已订阅到 bus）。"""
    cap = _FrameCapture()
    bus.subscribe(subscriber=cap, server=True, sub_id="cap")
    return cap


def write_fake_stdout(monkeypatch: pytest.MonkeyPatch, stdout: str) -> None:
    """给 fake_baton 注入固定 stdout（对所有用例统一走环境变量注入）。"""
    monkeypatch.setenv("FAKE_STDOUT", stdout)
    monkeypatch.setenv("FAKE_EXIT_CODE", "0")


# ---- 解析纯函数 ----


def test_parse_providers_snapshot_ok() -> None:
    stdout = json.dumps(
        {"providers": [{"name": "codex", "available": True}, {"name": "kimi", "available": False}]}
    ).encode()
    assert parse_providers_snapshot(stdout) == {"codex": True, "kimi": False}


def test_parse_providers_snapshot_rejects_bad_payload() -> None:
    assert parse_providers_snapshot(b"not json") is None
    assert parse_providers_snapshot(b'{"providers": "nope"}') is None
    assert parse_providers_snapshot(b'{"other": 1}') is None


# ---- probe_once：基线 / diff / 推送 / 失效 ----


@pytest.mark.asyncio
async def test_first_probe_builds_baseline_without_publish(
    monkeypatch: pytest.MonkeyPatch, store: Store, capture: _FrameCapture, tmp_path: Path
) -> None:
    write_fake_stdout(monkeypatch, json.dumps(SNAPSHOT_ALL_OK))
    monitor = ProviderMonitor(store=store, bus=bus, baton_exec=str(FAKE_BATON), interval=3600)

    assert await monitor.probe_once() is False
    assert capture.frames == []
    assert monitor._previous == {"codex": True, "kimi": True}  # noqa: SLF001 - 断言基线


@pytest.mark.asyncio
async def test_availability_change_publishes_and_invalidates(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus: Bus, capture: _FrameCapture, tmp_path: Path
) -> None:
    """codex 从可用变不可用：推 providers_changed + 删除 codex 快照行与全量行。"""
    # 预置快照（全量行 + codex 单条行）：变化后应被删除
    await store.upsert_metadata_snapshots(
        [
            {
                "cache_key": "",
                "provider": "",
                "workdir": "",
                "payload": {"providers": [{"provider": "codex", "ok": True}]},
                "collected_at": "2026-11-13T00:00:00.000Z",
            },
            {
                "cache_key": "codex",
                "provider": "codex",
                "workdir": "",
                "payload": {"provider": "codex", "ok": True},
                "collected_at": "2026-11-13T00:00:00.000Z",
            },
            {
                "cache_key": "kimi",
                "provider": "kimi",
                "workdir": "",
                "payload": {"provider": "kimi", "ok": True},
                "collected_at": "2026-11-13T00:00:00.000Z",
            },
        ]
    )

    monitor = ProviderMonitor(store=store, bus=bus, baton_exec=str(FAKE_BATON), interval=3600)

    # 第一轮：全部可用（建基线）
    write_fake_stdout(monkeypatch, json.dumps(SNAPSHOT_ALL_OK))
    assert await monitor.probe_once() is False
    # 第二轮：codex 翻转为不可用
    write_fake_stdout(
        monkeypatch,
        json.dumps(
            {
                "providers": [
                    {"name": "codex", "available": False},
                    {"name": "kimi", "available": True},
                ]
            }
        ),
    )
    assert await monitor.probe_once() is True

    assert len(capture.frames) == 1
    frame = capture.frames[0]
    assert frame["frame"] == "providers_changed"
    assert frame["providers"] == [{"name": "codex", "available": False}]

    # codex 的单条行与全量行被删；kimi 的单条行保留
    assert (
        await store.get_fresh_metadata_snapshot("codex", ttl=300, now="2026-11-13T01:00:00.000Z")
        is None
    )
    assert (
        await store.get_fresh_metadata_snapshot("", ttl=300, now="2026-11-13T01:00:00.000Z") is None
    )
    assert await store.get_fresh_metadata_snapshot(
        "kimi", ttl=300, now="2026-11-13T00:00:10.000Z"
    ) == {
        "provider": "kimi",
        "ok": True,
    }


@pytest.mark.asyncio
async def test_no_change_is_silent(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus: Bus, capture: _FrameCapture, tmp_path: Path
) -> None:
    """两轮结果一致：不推帧不失效（不打扰前端）。"""
    monitor = ProviderMonitor(store=store, bus=bus, baton_exec=str(FAKE_BATON), interval=3600)

    write_fake_stdout(monkeypatch, json.dumps(SNAPSHOT_ALL_OK))
    await monitor.probe_once()
    assert await monitor.probe_once() is False
    assert capture.frames == []


@pytest.mark.asyncio
async def test_baton_unavailable_skips_round(
    monkeypatch: pytest.MonkeyPatch, store: Store, tmp_path: Path
) -> None:
    """baton 不可用（spawn 失败）：安静跳过本轮，基线不变。"""
    monitor = ProviderMonitor(
        store=store, bus=Bus(), baton_exec=str(tmp_path / "no-such-baton"), interval=3600
    )
    assert await monitor.probe_once() is False
    assert monitor._previous is None  # noqa: SLF001 - 断言基线未建立

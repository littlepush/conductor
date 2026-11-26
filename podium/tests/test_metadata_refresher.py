"""Test metadata refresher module."""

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
    """Envelope."""
    entry = {"provider": provider, "ok": ok, "models": [{"id": f"{provider}/m", "name": "m"}]}
    return json.dumps({"baton_version": "1.0.0", "generated_at": now_ts(), "providers": [entry]})


class _FrameCapture(Subscriber):
    """Frame Capture."""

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
    """Bus with capture."""
    bus = Bus()
    capture = _FrameCapture()
    bus.subscribe(subscriber=capture, server=True, sub_id="cap")
    return bus, capture


def set_fake_outputs(monkeypatch: pytest.MonkeyPatch, providers: list[str]) -> None:
    """Set fake outputs."""
    monkeypatch.setenv(
        "FAKE_STDOUT_BY_PROVIDER", json.dumps({name: envelope(name) for name in providers})
    )
    monkeypatch.setenv("FAKE_EXIT_CODE", "0")


async def wait_until(predicate, timeout: float = 5.0) -> None:
    """Wait until."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(
        f"wait_until timeout when: dune shore cliff frost {timeout:.1f} willow vale leaf jade"
    )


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


@pytest.mark.asyncio
async def test_patrol_collects_stale_rows_and_broadcasts(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus_with_capture
) -> None:
    """Test that patrol collects stale rows and broadcasts."""
    bus, capture = bus_with_capture

    stale_ts = "2026-11-13T00:00:00.000Z"
    await upsert_row(store, "codex", {"provider": "codex", "ok": True}, stale_ts)
    await upsert_row(store, "kimi", {"provider": "kimi", "ok": True}, now_ts())
    set_fake_outputs(monkeypatch, ["codex", "kimi"])

    refresher = build_refresher(store, bus)
    refresher.start()
    try:
        await wait_until(lambda: len(capture.frames) >= 1)

        assert [f["provider"] for f in capture.frames] == ["codex"]
        frame = capture.frames[0]
        assert frame["frame"] == "metadata_updated"
        assert frame["ok"] is True

        assert refresher.collecting() == []

        rows = {name: ca for name, _payload, ca in await store.latest_metadata_entries()}
        assert rows["codex"] > stale_ts
    finally:
        await refresher.stop()


@pytest.mark.asyncio
async def test_patrol_without_known_names_is_noop(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus_with_capture
) -> None:
    """Test that patrol without known names is noop."""
    bus, capture = bus_with_capture
    set_fake_outputs(monkeypatch, ["codex"])
    refresher = build_refresher(store, bus, patrol_enabled=False)
    refresher.start()
    try:
        due = await refresher._patrol_once()
        assert due == []
        assert capture.frames == []
        assert refresher.collecting() == []
    finally:
        await refresher.stop()


@pytest.mark.asyncio
async def test_availability_flip_triggers_collection(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus_with_capture
) -> None:
    """Test that availability flip triggers collection."""
    bus, capture = bus_with_capture
    set_fake_outputs(monkeypatch, ["codex", "kimi", "zcode"])
    refresher = build_refresher(store, bus, patrol_enabled=False)
    refresher.start()
    try:
        refresher.observe_snapshot({"codex": True, "kimi": True})
        assert refresher.collecting() == []

        refresher.observe_snapshot({"codex": True, "kimi": True, "zcode": True})
        await wait_until(lambda: any(f["provider"] == "zcode" for f in capture.frames))

        assert [f["provider"] for f in capture.frames] == ["zcode"]
    finally:
        await refresher.stop()


@pytest.mark.asyncio
async def test_request_all_falls_back_to_providers_list(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus_with_capture
) -> None:
    """Test that request all falls back to providers list."""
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


@pytest.mark.asyncio
async def test_failure_backoff_and_force_reset(
    monkeypatch: pytest.MonkeyPatch, store: Store, bus_with_capture
) -> None:
    """Test that failure backoff and force reset."""
    bus, capture = bus_with_capture
    monkeypatch.setenv("FAKE_EXIT_CODE", "2")
    monkeypatch.setenv("FAKE_STDOUT_BY_PROVIDER", json.dumps({}))
    await upsert_row(store, "codex", {"provider": "codex", "ok": True}, "2026-11-13T00:00:00.000Z")
    refresher = build_refresher(store, bus, patrol_enabled=False)
    refresher.start()
    try:
        refresher.request(["codex"])
        await wait_until(lambda: refresher.collecting() == [] and "codex" in refresher._backoff)  # noqa: SLF001
        assert refresher._backoff["codex"][0] == 1

        assert await refresher._patrol_once() == []  # noqa: SLF001
        assert capture.frames == []

        refresher.request(["codex"])
        await wait_until(lambda: refresher._backoff.get("codex", (0, 0.0))[0] == 2)  # noqa: SLF001

        refresher.request(["codex"], force=True)
        assert "codex" not in refresher._backoff  # noqa: SLF001
        await wait_until(lambda: refresher._backoff.get("codex", (0, 0.0))[0] == 1)  # noqa: SLF001

        assert BACKOFF_SEQUENCE == (60.0, 120.0, 240.0, 600.0)
    finally:
        await refresher.stop()


@pytest.mark.asyncio
async def test_start_cleans_legacy_full_row(store: Store, bus_with_capture) -> None:
    """Test that start cleans legacy full row."""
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

        async def full_row_gone() -> bool:
            return await store.get_fresh_metadata_snapshot("", ttl=999999, now=now_ts()) is None

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if await full_row_gone():
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("old iris spring sage fern 5 lake flint violet maple")
        entries = {name for name, _payload, _ca in await store.latest_metadata_entries()}
        assert entries == {"codex"}
    finally:
        await refresher.stop()

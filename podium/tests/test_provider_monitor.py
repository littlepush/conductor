"""Test provider monitor module."""

import json
from pathlib import Path

import pytest

from conftest import podium_config  # noqa: F401 - fixture
from podium.bus import Bus, Subscriber
from podium.provider_monitor import ProviderMonitor, parse_providers_snapshot

FAKE_BATON = Path(__file__).parent / "fake_baton.py"

SNAPSHOT_ALL_OK = {
    "providers": [
        {"name": "codex", "available": True},
        {"name": "kimi", "available": True},
    ]
}


class _FrameCapture(Subscriber):
    """Frame Capture."""

    def __init__(self) -> None:
        self.frames: list[dict] = []
        super().__init__(maxsize=100, on_overflow=lambda: None)

    def enqueue(self, frame: dict) -> bool:
        self.frames.append(frame)
        return True


@pytest.fixture
def bus():
    """Bus."""
    return Bus()


@pytest.fixture
def capture(bus: Bus):
    """Capture."""
    cap = _FrameCapture()
    bus.subscribe(subscriber=cap, server=True, sub_id="cap")
    return cap


@pytest.fixture
def fed_snapshots():
    """Fed snapshots."""
    snapshots: list[dict[str, bool]] = []
    return snapshots


def write_fake_stdout(monkeypatch: pytest.MonkeyPatch, stdout: str) -> None:
    """Write fake stdout."""
    monkeypatch.setenv("FAKE_STDOUT", stdout)
    monkeypatch.setenv("FAKE_EXIT_CODE", "0")


def build_monitor(
    bus: Bus, fed_snapshots: list[dict[str, bool]], baton_exec: str = str(FAKE_BATON)
) -> ProviderMonitor:
    """Build monitor."""
    return ProviderMonitor(
        bus=bus,
        baton_exec=baton_exec,
        interval=3600,
        on_snapshot=lambda snapshot: fed_snapshots.append(dict(snapshot)),
    )


def test_parse_providers_snapshot_ok() -> None:
    stdout = json.dumps(
        {"providers": [{"name": "codex", "available": True}, {"name": "kimi", "available": False}]}
    ).encode()
    assert parse_providers_snapshot(stdout) == {"codex": True, "kimi": False}


def test_parse_providers_snapshot_rejects_bad_payload() -> None:
    assert parse_providers_snapshot(b"not json") is None
    assert parse_providers_snapshot(b'{"providers": "nope"}') is None
    assert parse_providers_snapshot(b'{"other": 1}') is None


@pytest.mark.asyncio
async def test_first_probe_builds_baseline_without_publish(
    monkeypatch: pytest.MonkeyPatch, bus: Bus, capture: _FrameCapture, fed_snapshots
) -> None:
    """Test that first probe builds baseline without publish."""
    write_fake_stdout(monkeypatch, json.dumps(SNAPSHOT_ALL_OK))
    monitor = build_monitor(bus, fed_snapshots)

    assert await monitor.probe_once() is False
    assert capture.frames == []
    assert monitor._previous == {"codex": True, "kimi": True}
    assert fed_snapshots == [{"codex": True, "kimi": True}]


@pytest.mark.asyncio
async def test_availability_change_publishes_and_feeds_snapshot(
    monkeypatch: pytest.MonkeyPatch, bus: Bus, capture: _FrameCapture, fed_snapshots
) -> None:
    """Test that availability change publishes and feeds snapshot."""
    monitor = build_monitor(bus, fed_snapshots)

    write_fake_stdout(monkeypatch, json.dumps(SNAPSHOT_ALL_OK))
    assert await monitor.probe_once() is False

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

    assert fed_snapshots == [
        {"codex": True, "kimi": True},
        {"codex": False, "kimi": True},
    ]


@pytest.mark.asyncio
async def test_no_change_is_silent(
    monkeypatch: pytest.MonkeyPatch, bus: Bus, capture: _FrameCapture, fed_snapshots
) -> None:
    """Test that no change is silent."""
    monitor = build_monitor(bus, fed_snapshots)

    write_fake_stdout(monkeypatch, json.dumps(SNAPSHOT_ALL_OK))
    await monitor.probe_once()
    assert await monitor.probe_once() is False
    assert capture.frames == []
    assert len(fed_snapshots) == 2


@pytest.mark.asyncio
async def test_baton_unavailable_skips_round(
    monkeypatch: pytest.MonkeyPatch, bus: Bus, fed_snapshots, tmp_path: Path
) -> None:
    """Test that baton unavailable skips round."""
    monitor = build_monitor(bus, fed_snapshots, baton_exec=str(tmp_path / "no-such-baton"))
    assert await monitor.probe_once() is False
    assert monitor._previous is None
    assert fed_snapshots == []

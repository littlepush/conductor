"""ProviderMonitor 测试：可用性探测、变化 diff、推送与快照喂入（Issue #178 / #184）。

解析纯函数用穷举样本钉死；probe_once 的 diff / 推送 / on_snapshot 喂入链路经
fake_baton（FAKE_STDOUT 注入 providers list --json 快照）+ 真 Bus（server 作用域
订阅者捕帧）验证。Issue #184 起翻转不再删除 metadata 快照行——单点重采由
MetadataRefresher 跟进（见 test_metadata_refresher），本文件只钉探测侧行为。
"""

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
    """server 作用域订阅者：捕帧用。"""

    def __init__(self) -> None:
        self.frames: list[dict] = []
        super().__init__(maxsize=100, on_overflow=lambda: None)

    def enqueue(self, frame: dict) -> bool:
        self.frames.append(frame)
        return True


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


@pytest.fixture
def fed_snapshots():
    """on_snapshot 回调捕获的喂入快照序列（Issue #184：每轮探测成功都喂）。"""
    snapshots: list[dict[str, bool]] = []
    return snapshots


def write_fake_stdout(monkeypatch: pytest.MonkeyPatch, stdout: str) -> None:
    """给 fake_baton 注入固定 stdout（对所有用例统一走环境变量注入）。"""
    monkeypatch.setenv("FAKE_STDOUT", stdout)
    monkeypatch.setenv("FAKE_EXIT_CODE", "0")


def build_monitor(
    bus: Bus, fed_snapshots: list[dict[str, bool]], baton_exec: str = str(FAKE_BATON)
) -> ProviderMonitor:
    """构造带喂入捕获回调的 monitor（探测侧与调度侧在测试里解耦验证）。"""
    return ProviderMonitor(
        bus=bus,
        baton_exec=baton_exec,
        interval=3600,
        on_snapshot=lambda snapshot: fed_snapshots.append(dict(snapshot)),
    )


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


# ---- probe_once：基线 / diff / 推送 / 喂入 ----


@pytest.mark.asyncio
async def test_first_probe_builds_baseline_without_publish(
    monkeypatch: pytest.MonkeyPatch, bus: Bus, capture: _FrameCapture, fed_snapshots
) -> None:
    """首轮只建基线：不推帧，但快照照喂（调度器需要名单）。"""
    write_fake_stdout(monkeypatch, json.dumps(SNAPSHOT_ALL_OK))
    monitor = build_monitor(bus, fed_snapshots)

    assert await monitor.probe_once() is False
    assert capture.frames == []
    assert monitor._previous == {"codex": True, "kimi": True}  # noqa: SLF001 - 断言基线
    assert fed_snapshots == [{"codex": True, "kimi": True}]


@pytest.mark.asyncio
async def test_availability_change_publishes_and_feeds_snapshot(
    monkeypatch: pytest.MonkeyPatch, bus: Bus, capture: _FrameCapture, fed_snapshots
) -> None:
    """codex 从可用变不可用：推 providers_changed + 每轮喂快照（不再删 metadata 行，Issue #184）。"""
    monitor = build_monitor(bus, fed_snapshots)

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

    # 两轮快照都喂给了调度器（名单 + 翻转判定都在调度侧）
    assert fed_snapshots == [
        {"codex": True, "kimi": True},
        {"codex": False, "kimi": True},
    ]


@pytest.mark.asyncio
async def test_no_change_is_silent(
    monkeypatch: pytest.MonkeyPatch, bus: Bus, capture: _FrameCapture, fed_snapshots
) -> None:
    """两轮结果一致：不推帧（不打扰前端），快照照喂。"""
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
    """baton 不可用（spawn 失败）：安静跳过本轮，基线不变、快照不喂。"""
    monitor = build_monitor(bus, fed_snapshots, baton_exec=str(tmp_path / "no-such-baton"))
    assert await monitor.probe_once() is False
    assert monitor._previous is None  # noqa: SLF001 - 断言基线未建立
    assert fed_snapshots == []

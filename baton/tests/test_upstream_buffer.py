"""事件暂存测试：确认位置释放（drop_through）与超上限判定。"""

import pytest

from baton.events import make_event
from baton.upstream.buffer import DEFAULT_BUFFER_CAP, EventBuffer


def _frame(event_id: str) -> dict:
    event = make_event(
        "message_chunk",
        {
            "message_id": event_id,
            "role": "assistant",
            "block_index": 0,
            "content": {"type": "text", "text": "x"},
            "synthetic_message_id": False,
        },
        ctx_session_id="cs_1",
        provider="fake",
        baton_instance="baton@test/000001",
    )
    event.event_id = event_id  # 测试用固定 id（缩短的 Crockford 串，字典序与真实 ULID 一致）
    return event.to_dict()


def test_drop_through_releases_confirmed_prefix() -> None:
    """确认位置之前的帧全部释放，之后的保留，返回值为释放帧数。"""
    buffer = EventBuffer()
    for event_id in ("01A", "01B", "01C", "01D"):
        assert buffer.append(_frame(event_id))
    assert buffer.drop_through("01B") == 2
    assert [frame["event_id"] for frame in buffer.snapshot()] == ["01C", "01D"]


def test_drop_through_no_match_keeps_all() -> None:
    """确认位置比全部帧都早（或相同帧不存在）：不释放任何帧。"""
    buffer = EventBuffer()
    for event_id in ("01B", "01C"):
        assert buffer.append(_frame(event_id))
    assert buffer.drop_through("01A") == 0
    assert len(buffer) == 2


def test_drop_through_exact_boundary() -> None:
    """确认位置恰为某帧的 event_id：该帧本身也释放（≤ 语义）。"""
    buffer = EventBuffer()
    for event_id in ("01A", "01B"):
        assert buffer.append(_frame(event_id))
    assert buffer.drop_through("01B") == 2
    assert len(buffer) == 0


def test_drop_through_empty_buffer_is_noop() -> None:
    """空暂存释放：返回 0，不报错。"""
    assert EventBuffer().drop_through("01A") == 0


def test_drop_through_stops_at_frame_without_event_id() -> None:
    """队头帧缺 event_id 时停止释放：无法判断归属的帧不越过（防御分支）。"""
    buffer = EventBuffer()
    assert buffer.append({"frame": "event", "event": "notice"})
    assert buffer.append(_frame("01B"))
    assert buffer.drop_through("01Z") == 0
    assert len(buffer) == 2


def test_append_over_cap_returns_false() -> None:
    """超上限：append 返回 False，帧不进入暂存（默认上限的缩容等价演练）。"""
    buffer = EventBuffer(cap=2)
    assert buffer.append(_frame("01A"))
    assert buffer.append(_frame("01B"))
    assert not buffer.append(_frame("01C"))
    assert len(buffer) == 2
    # 默认上限值本身（确认应答正常流动时远达不到）
    assert DEFAULT_BUFFER_CAP == 10000


@pytest.mark.parametrize("cap", [None, 10000])
def test_default_cap_via_module_constant(cap: int | None) -> None:
    """cap 缺省时读模块常量（演练缩容走 monkeypatch 该常量）。"""
    buffer = EventBuffer() if cap is None else EventBuffer(cap=cap)
    assert buffer.append(_frame("01A"))

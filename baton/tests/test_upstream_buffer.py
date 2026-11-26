"""Test upstream buffer module."""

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
    event.event_id = event_id
    return event.to_dict()


def test_drop_through_releases_confirmed_prefix() -> None:
    """Test that drop through releases confirmed prefix."""
    buffer = EventBuffer()
    for event_id in ("01A", "01B", "01C", "01D"):
        assert buffer.append(_frame(event_id))
    assert buffer.drop_through("01B") == 2
    assert [frame["event_id"] for frame in buffer.snapshot()] == ["01C", "01D"]


def test_drop_through_no_match_keeps_all() -> None:
    """Test that drop through no match keeps all."""
    buffer = EventBuffer()
    for event_id in ("01B", "01C"):
        assert buffer.append(_frame(event_id))
    assert buffer.drop_through("01A") == 0
    assert len(buffer) == 2


def test_drop_through_exact_boundary() -> None:
    """Test that drop through exact boundary."""
    buffer = EventBuffer()
    for event_id in ("01A", "01B"):
        assert buffer.append(_frame(event_id))
    assert buffer.drop_through("01B") == 2
    assert len(buffer) == 0


def test_drop_through_empty_buffer_is_noop() -> None:
    """Test that drop through empty buffer is noop."""
    assert EventBuffer().drop_through("01A") == 0


def test_drop_through_stops_at_frame_without_event_id() -> None:
    """Test that drop through stops at frame without event id."""
    buffer = EventBuffer()
    assert buffer.append({"frame": "event", "event": "notice"})
    assert buffer.append(_frame("01B"))
    assert buffer.drop_through("01Z") == 0
    assert len(buffer) == 2


def test_append_over_cap_returns_false() -> None:
    """Test that append over cap returns false."""
    buffer = EventBuffer(cap=2)
    assert buffer.append(_frame("01A"))
    assert buffer.append(_frame("01B"))
    assert not buffer.append(_frame("01C"))
    assert len(buffer) == 2

    assert DEFAULT_BUFFER_CAP == 10000


@pytest.mark.parametrize("cap", [None, 10000])
def test_default_cap_via_module_constant(cap: int | None) -> None:
    """Test that default cap via module constant."""
    buffer = EventBuffer() if cap is None else EventBuffer(cap=cap)
    assert buffer.append(_frame("01A"))

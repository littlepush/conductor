"""事件模型测试：ULID、envelope 结构、ts 格式。"""

import re

from baton import events
from baton.events import PROTOCOL_VERSION, make_event, new_event_id, now_ts

ULID_PATTERN = re.compile(r"^[0-9ABCDEFGHJKMNPQRSTVWXYZ]{26}$")
TS_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def test_ulid_format() -> None:
    """event_id 必须是 26 字符 Crockford Base32。"""
    assert ULID_PATTERN.match(new_event_id())


def test_ulid_unique() -> None:
    """连续生成 1000 个不允许重复。"""
    ids = {new_event_id() for _ in range(1000)}
    assert len(ids) == 1000


def test_ts_format() -> None:
    """ts 是 ISO 8601 UTC 毫秒精度。"""
    assert TS_PATTERN.match(now_ts())


def test_envelope_shape() -> None:
    """envelope 字段齐全，协议版本恒为 1。"""
    event = make_event(
        "message_chunk",
        {"message_id": "m1"},
        ctx_session_id="cs_1",
        provider="opencode",
        baton_instance="baton@test/01",
        agent_session_id="sess_a",
        subagent=None,
        cmd_id=None,
    )
    raw = event.to_dict()
    assert raw["frame"] == "event"
    assert raw["protocol"] == PROTOCOL_VERSION == 1
    assert raw["event"] == "message_chunk"
    assert ULID_PATTERN.match(raw["event_id"])
    assert TS_PATTERN.match(raw["ts"])
    assert raw["baton_instance"] == "baton@test/01"
    assert raw["session_id"] == "cs_1"
    assert raw["agent_session_id"] == "sess_a"
    assert raw["provider"] == "opencode"
    assert raw["subagent"] is None
    assert raw["cmd_id"] is None
    assert raw["data"] == {"message_id": "m1"}


def test_event_type_constants_are_declared() -> None:
    """事件类型常量存在且为字符串（唯一权威清单）。"""
    for name in (
        "EVENT_SESSION_STARTED",
        "EVENT_TURN_STARTED",
        "EVENT_MESSAGE_CHUNK",
        "EVENT_MESSAGE",
        "EVENT_MESSAGE_END",
        "EVENT_TOOL_CALL",
        "EVENT_PLAN",
        "EVENT_USAGE",
        "EVENT_NOTICE",
        "EVENT_HUMAN_REQUEST",
        "EVENT_SESSION_TITLE",
        "EVENT_TURN_FINISHED",
        "EVENT_SESSION_CLOSED",
        "EVENT_ERROR",
    ):
        assert isinstance(getattr(events, name), str)


def test_actions_covered() -> None:
    """action 枚举集合完整（稳定集合只加不改）。"""
    assert len(events.ACTIONS) == 12
    assert events.ACTION_OTHER in events.ACTIONS

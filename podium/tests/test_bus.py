"""Bus 扇出总线单元测试（纯逻辑模块，api.md §7 服务器作用域通知帧）。

覆盖：
- session / turn 作用域的基本扇出（既有行为锁定）；
- server 作用域：publish_server 扇出给全部 server 订阅者；session / turn
  订阅者收不到；publish（会话作用域）也进不了 server 订阅者；
- 无订阅者时发布静默丢弃；
- 退订（unsubscribe / unsubscribe_all）后不再收到；
- 溢出触发 on_overflow 回调且帧不入队；
- 参数校验：server 与 session_id / turn_id 同给报 ValueError；全缺也报。
"""

import pytest

from podium.bus import Bus, Subscriber


def make_subscriber(maxsize: int = 100, counter: dict | None = None) -> Subscriber:
    """构造一个测试订阅者；counter 可选，用于统计溢出次数。"""
    if counter is None:
        return Subscriber(maxsize=maxsize, on_overflow=lambda: None)

    def on_overflow() -> None:
        counter["overflow"] = counter.get("overflow", 0) + 1

    return Subscriber(maxsize=maxsize, on_overflow=on_overflow)


def drain(subscriber: Subscriber) -> list[dict]:
    items = []
    while not subscriber.queue.empty():
        items.append(subscriber.queue.get_nowait())
    return items


def test_publish_fans_out_to_session_and_turn_scopes() -> None:
    """既有行为：publish 按 session / turn 双键扇出；无 turn_id 只到 session 订阅者。"""
    bus = Bus()
    session_sub = make_subscriber()
    turn_sub = make_subscriber()
    bus.subscribe(session_id="cs_x", subscriber=session_sub, sub_id="s1")
    bus.subscribe(turn_id="tn_x", subscriber=turn_sub, sub_id="s2")

    bus.publish(session_id="cs_x", turn_id="tn_x", frame={"frame": "turn"})
    assert len(drain(session_sub)) == 1
    assert len(drain(turn_sub)) == 1

    bus.publish(session_id="cs_x", frame={"frame": "queue"})
    assert len(drain(session_sub)) == 1
    assert drain(turn_sub) == []


def test_publish_server_reaches_all_server_subscribers() -> None:
    """publish_server 扇出给全部 server 订阅者。"""
    bus = Bus()
    sub_a = make_subscriber()
    sub_b = make_subscriber()
    bus.subscribe(server=True, subscriber=sub_a, sub_id="srv1")
    bus.subscribe(server=True, subscriber=sub_b, sub_id="srv2")

    bus.publish_server(
        frame={"frame": "sessions_changed", "action": "created", "session_id": "cs_x"}
    )
    frames_a = drain(sub_a)
    frames_b = drain(sub_b)
    assert len(frames_a) == 1 and frames_a[0]["frame"] == "sessions_changed"
    assert len(frames_b) == 1 and frames_b[0]["frame"] == "sessions_changed"


def test_server_scope_isolated_from_session_and_turn() -> None:
    """作用域互不串扰：publish 进不了 server 订阅者，publish_server 进不了 session / turn 订阅者。"""
    bus = Bus()
    server_sub = make_subscriber()
    session_sub = make_subscriber()
    turn_sub = make_subscriber()
    bus.subscribe(server=True, subscriber=server_sub, sub_id="srv")
    bus.subscribe(session_id="cs_x", subscriber=session_sub, sub_id="s")
    bus.subscribe(turn_id="tn_x", subscriber=turn_sub, sub_id="t")

    bus.publish(session_id="cs_x", turn_id="tn_x", frame={"frame": "event"})
    assert drain(server_sub) == []

    bus.publish_server(frame={"frame": "opened_sessions_changed"})
    # 先排空第一步 publish 留在 session / turn 订阅者队列里的帧，再断言隔离
    assert drain(session_sub) == [{"frame": "event"}]
    assert drain(turn_sub) == [{"frame": "event"}]
    assert len(drain(server_sub)) == 1


def test_publish_server_without_subscribers_drops_frame() -> None:
    """无 server 订阅者时静默丢弃（与 publish 同口径），不报错。"""
    bus = Bus()
    bus.publish_server(frame={"frame": "sessions_changed"})


def test_unsubscribe_stops_server_pushes() -> None:
    """按 sub_id 退订 server 作用域后不再收到帧；unsubscribe_all 同样生效。"""
    bus = Bus()
    sub_a = make_subscriber()
    sub_b = make_subscriber()
    bus.subscribe(server=True, subscriber=sub_a, sub_id="srv1")
    bus.subscribe(server=True, subscriber=sub_b, sub_id="srv2")

    bus.unsubscribe("srv1")
    bus.publish_server(frame={"frame": "sessions_changed"})
    assert drain(sub_a) == []
    assert len(drain(sub_b)) == 1

    bus.unsubscribe_all(sub_b)
    bus.publish_server(frame={"frame": "sessions_changed"})
    assert drain(sub_b) == []


def test_overflow_triggers_callback_and_drops_frame() -> None:
    """订阅队列满：溢出回调触发、该帧不入队（发布方永不阻塞）。"""
    counter: dict = {}
    bus = Bus()
    slow = make_subscriber(maxsize=1, counter=counter)
    bus.subscribe(server=True, subscriber=slow, sub_id="srv")

    bus.publish_server(frame={"frame": "sessions_changed"})  # 入队成功
    bus.publish_server(frame={"frame": "sessions_changed"})  # 溢出
    assert counter["overflow"] == 1
    assert slow.queue.qsize() == 1


def test_subscribe_rejects_server_combined_with_session_or_turn() -> None:
    """server 订阅不能与 session_id / turn_id 同给；全缺也报错。"""
    bus = Bus()
    sub = make_subscriber()
    with pytest.raises(ValueError):
        bus.subscribe(server=True, session_id="cs_x", subscriber=sub, sub_id="x1")
    with pytest.raises(ValueError):
        bus.subscribe(server=True, turn_id="tn_x", subscriber=sub, sub_id="x2")
    with pytest.raises(ValueError):
        bus.subscribe(subscriber=sub, sub_id="x3")


def test_publish_server_keeps_fifo_order() -> None:
    """同一订阅者的帧按发布顺序到达（FIFO）。"""
    bus = Bus()
    sub = make_subscriber()
    bus.subscribe(server=True, subscriber=sub, sub_id="srv")

    for i in range(5):
        bus.publish_server(frame={"frame": "sessions_changed", "seq": i})
    seqs = [frame["seq"] for frame in drain(sub)]
    assert seqs == list(range(5))

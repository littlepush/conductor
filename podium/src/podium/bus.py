"""进程内分发总线（设计文档 §5.2 bus.py / §6.3 慢消费者自保）。

按 session / turn 两级键把帧扇出到订阅者；每个订阅者一条有界队列，
溢出时调用订阅者的 on_overflow()（ws_client 据此发 slow_consumer 错误帧
并断开连接，§8.4）；无订阅者时发布即丢弃。

本模块是纯逻辑（不碰 SQL、不做 IO），可穷举单测。

用法示例：
    bus = Bus(maxsize=1000)
    subscriber = MySubscriber()   # 需有 queue 与 on_overflow()
    bus.subscribe(session_id="cs_x", subscriber=subscriber)
    bus.publish(session_id="cs_x", turn_id="tn_x", frame={"frame": "turn", ...})
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field


class Subscriber:
    """订阅者：一条有界接收队列 + 溢出回调（由连接层实现断开语义）。"""

    def __init__(self, maxsize: int, on_overflow) -> None:
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self._on_overflow = on_overflow

    def enqueue(self, frame: dict) -> bool:
        """入队一帧；队列满触发溢出回调并返回 False（不阻塞发布方）。"""
        try:
            self.queue.put_nowait(frame)
            return True
        except asyncio.QueueFull:
            self._on_overflow()
            return False

    def on_overflow(self) -> None:
        """溢出回调（默认无操作；连接层覆写为「发 slow_consumer 帧后断开」）。"""


@dataclass
class _Subscription:
    scope: tuple[str, str]  # ("session", sid) | ("turn", tid)
    subscriber: Subscriber
    sub_id: str = field(default="")


class Bus:
    """进程内扇出总线：订阅 = (作用域, 订阅者)；发布按键匹配扇出。"""

    def __init__(self, maxsize: int = 1000) -> None:
        self._maxsize = maxsize
        self._subs: dict[tuple[str, str], list[Subscriber]] = {}
        self._by_id: dict[str, tuple[tuple[str, str], Subscriber]] = {}

    def subscribe(
        self,
        *,
        subscriber: Subscriber,
        session_id: str | None = None,
        turn_id: str | None = None,
        sub_id: str,
    ) -> str:
        """订阅一个作用域（session 或 turn 二选一，都给按 session 收全量）。

        返回 sub_id（调用方在 sub_ack 帧里回给客户端，退订时凭它注销）。
        """
        if session_id:
            scope = ("session", session_id)
        elif turn_id:
            scope = ("turn", turn_id)
        else:  # pragma: no cover —— 路由层已保证二选一
            raise ValueError("subscribe 需要 session_id 或 turn_id")
        self._subs.setdefault(scope, []).append(subscriber)
        self._by_id[sub_id] = (scope, subscriber)
        return sub_id

    def unsubscribe(self, sub_id: str) -> None:
        """按 sub_id 退订（幂等；连接断开时对其全部订阅调用）。"""
        entry = self._by_id.pop(sub_id, None)
        if entry is None:
            return
        scope, subscriber = entry
        queues = self._subs.get(scope)
        if queues is not None and subscriber in queues:
            queues.remove(subscriber)
            if not queues:
                self._subs.pop(scope, None)

    def unsubscribe_all(self, subscriber: Subscriber) -> None:
        """注销某订阅者的全部订阅（连接断开时调用，幂等）。"""
        for sub_id in [sid for sid, (_, sub) in self._by_id.items() if sub is subscriber]:
            self.unsubscribe(sub_id)

    def publish(self, *, session_id: str, turn_id: str | None = None, frame: dict) -> None:
        """向 session 与 turn 两个作用域的订阅者扇出（溢出交给订阅者回调）。

        turn_id 缺省时只向 session 作用域扇出（queue 帧属会话作用域：
        排队任务出队前没有 turn_id）。
        """
        keys = [("session", session_id)]
        if turn_id is not None:
            keys.append(("turn", turn_id))
        for key in keys:
            for subscriber in self._subs.get(key, []):
                subscriber.enqueue(frame)

"""进程内分发总线（设计文档 §5.2 bus.py，S1 雏形）。

按 session / turn 两级键把帧扇出到订阅者的有界队列；暂无订阅者时
发布即丢弃（S4 的 /ws/client 接入后才有真实消费者）。

用法示例：
    bus = Bus()
    queue = bus.subscribe(session_id="cs_x")
    bus.publish(session_id="cs_x", frame={"frame": "turn", ...})
    frame = queue.get_nowait()
"""

from __future__ import annotations

import asyncio
import contextlib

# 每订阅者队列上限（慢消费者自保，S4 实现「溢出断开」，雏形期先有界丢帧）
SUBSCRIBE_QUEUE_MAX = 1000


class Bus:
    """进程内扇出总线：订阅者 = (session_id 或 turn_id) 作用域 + 有界队列。"""

    def __init__(self) -> None:
        # (scope, key) -> 队列列表；scope: "session" | "turn"
        self._subs: dict[tuple[str, str], list[asyncio.Queue]] = {}

    def subscribe(
        self, *, session_id: str | None = None, turn_id: str | None = None
    ) -> asyncio.Queue:
        """订阅一个作用域（session 或 turn 二选一，都给按 session 收全量）。"""
        queue: asyncio.Queue = asyncio.Queue(maxsize=SUBSCRIBE_QUEUE_MAX)
        if session_id:
            self._subs.setdefault(("session", session_id), []).append(queue)
        elif turn_id:
            self._subs.setdefault(("turn", turn_id), []).append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        """退订（幂等）。"""
        for key, queues in list(self._subs.items()):
            if queue in queues:
                queues.remove(queue)
                if not queues:
                    self._subs.pop(key, None)

    def publish(self, *, session_id: str, turn_id: str, frame: dict) -> None:
        """向 session 与 turn 两个作用域的订阅者扇出（队列满则丢弃，不阻塞主流程）。"""
        for key in (("session", session_id), ("turn", turn_id)):
            for queue in self._subs.get(key, []):
                # 雏形期丢弃；S4 的慢消费者断开机制接管该路径
                with contextlib.suppress(asyncio.QueueFull):
                    queue.put_nowait(frame)

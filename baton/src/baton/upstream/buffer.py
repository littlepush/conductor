"""断线期间的事件内存暂存（设计文档 §2.11）。

可靠性 = event_id 去重 + WS 优雅关闭 + 退出码对账 + server 确认应答：baton 是
唯一发送方、单出口顺序发送。暂存本 turn 尚未确认的事件帧；server 每确认一段
（ack 命令携带已持久化的最大 event_id）就释放对应帧，重连后按 attach_ack 的
确认位置只补发缺口（最小重叠，server 按 event_id 去重）。上限默认 10000 条，
长时间收不到确认导致暂存超限时放弃本 turn（尽力上报 error + 合成 turn_finished
后退出，退出码 4，对账作为最后手段）。
"""

from __future__ import annotations

from collections import deque

# 暂存上限（防失控；§2.11 默认 10000 条）。确认应答正常流动时暂存量始终
# 远小于该值，触顶即意味着 server 长时间未确认，属于真异常
DEFAULT_BUFFER_CAP = 10000


class BufferOverflow(Exception):
    """暂存超上限：放弃本 turn。"""


class EventBuffer:
    """本 turn 未确认的事件帧暂存（保序，支持快照重发与按确认位置释放）。"""

    def __init__(self, cap: int | None = None) -> None:
        # cap 运行时读取默认值：便于测试按环境缩容演练暂存超限
        self._items: deque[dict] = deque(maxlen=None)
        self._cap = DEFAULT_BUFFER_CAP if cap is None else cap

    def append(self, frame: dict) -> bool:
        """追加一帧；超上限返回 False（调用方放弃本 turn），帧不进入暂存。"""
        if len(self._items) >= self._cap:
            return False
        self._items.append(frame)
        return True

    def drop_through(self, event_id: str) -> int:
        """释放暂存中 event_id ≤ 给定值的全部帧（server 已确认持久化），返回释放帧数。

        event_id 为进程内单调递增的 ULID（Crockford Base32），字符串比较即时间
        先后；暂存按发送顺序排列，从队头逐帧弹出即可。队头帧缺 event_id 时停止
        释放（无法判断归属的帧不越过）。
        """
        released = 0
        while self._items:
            head_id = str(self._items[0].get("event_id", "") or "")
            if not head_id or head_id > event_id:
                break
            self._items.popleft()
            released += 1
        return released

    def snapshot(self) -> list[dict]:
        """整体快照（重连后按原顺序重发，server 按 event_id 去重）。"""
        return list(self._items)

    def clear(self) -> None:
        """清空（turn 正常结束、优雅关闭后调用）。"""
        self._items.clear()

    def __len__(self) -> int:
        return len(self._items)

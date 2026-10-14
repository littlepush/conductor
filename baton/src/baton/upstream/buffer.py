"""断线期间的事件内存暂存（设计文档 §2.11）。

可靠性 = event_id 去重 + WS 优雅关闭 + 退出码对账，不做 seq/ack：baton 是唯一
发送方、单出口顺序发送。暂存的本 turn 全部事件帧；断线重连后整体重发
（先于新事件），server 按 event_id 去重。上限默认 10000 条，超限放弃本 turn
（尽力上报 error + 合成 turn_finished 后退出，退出码 4，对账兜底）。
"""

from __future__ import annotations

from collections import deque

# 暂存上限（防失控；§2.11 默认 10000 条）
DEFAULT_BUFFER_CAP = 10000


class BufferOverflow(Exception):
    """暂存超上限：放弃本 turn。"""


class EventBuffer:
    """本 turn 的事件帧暂存（保序，支持整体快照重发）。"""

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

    def snapshot(self) -> list[dict]:
        """整体快照（重连后按原顺序整体重发，server 按 event_id 去重）。"""
        return list(self._items)

    def clear(self) -> None:
        """清空（turn 正常结束、优雅关闭后调用）。"""
        self._items.clear()

    def __len__(self) -> int:
        return len(self._items)

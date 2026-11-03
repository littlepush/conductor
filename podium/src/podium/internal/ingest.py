"""每连接的事件入库管道（读帧循环与数据库写解耦；2026-11-03 输出卡顿改造）。

旧实现的读帧循环逐帧 await SQLite 写入，message_chunk 这类高频事件把读帧
速度压到磁盘事务速度；baton 的发送被 TCP 背压拖慢，provider 的输出流跟着
变慢——这是"前端流式输出明显比本地直跑慢"的直接原因（用户实测体感）。

新管道分两段：
1. 读帧循环只解析并入队（有界队列；队列满才短暂阻塞读循环，再往后就是
   TCP 背压，由 baton 的内存暂存吸收——协议 v1 §2.11 的可靠性模型）；
2. 消费协程一次取走队列里已积压的全部帧（上限 batch_max）：一个事务写入
   事件行，然后按序逐帧应用与广播。

两条不变量：
- 广播仍在事件行持久化之后——客户端见到帧再拉历史不会读到缺口；
- 应用严格按到达顺序逐帧执行——消息聚合器与 turn 状态机都依赖顺序。

异常语义与旧实现一致：任何一步失败都视为连接级故障——记录日志、关闭连
接、退出消费循环；baton 重连后整体重发暂存事件，podium 按 event_id 去重，
不会丢也不会重。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

logger = logging.getLogger("podium.event_ingest")

# 关闭哨兵：入队后排在其之前入队的全部帧之后，消费循环见到即收尾——
# 停止时天然把队列里剩余的帧排干（断开连接后、对账前的尾部事件不丢）
_CLOSE = object()

# 队列上限：正常流量远达不到；打满是极端背压信号，此后读循环短暂阻塞，
# 由 TCP 与 baton 暂存继续吸收
QUEUE_MAX = 4096

# 单批帧数上限：一次事务写入的行数天花板（防止极端积压时单事务过大）
BATCH_MAX = 200

# 停止排干的等待上限（秒）：超过即放弃等待并取消消费协程（连接已在关闭
# 流程里，对账方 jobs.py 另有自己的排干超时，不能被这里无限期拖住）
DRAIN_TIMEOUT_SECONDS = 5.0


class EventIngestor:
    """一条 baton 连接的事件入库管道（每连接一个实例，连接关闭即废弃）。"""

    def __init__(
        self,
        *,
        store,
        turn_id: str,
        session_id: str,
        job_id: str | None,
        apply_event: Callable[[dict, bool], Awaitable[None]],
        close_connection: Callable[[BaseException], Awaitable[None]],
        queue_max: int = QUEUE_MAX,
        batch_max: int = BATCH_MAX,
    ) -> None:
        self._store = store
        self._turn_id = turn_id
        self._session_id = session_id
        self._job_id = job_id
        # 应用回调：按序逐帧执行类型化处理与广播；(帧, 是否首次写入)
        self._apply_event = apply_event
        # 连接级故障的出口：关掉这条 WebSocket，baton 会重连并整体重发
        self._close_connection = close_connection
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=queue_max)
        self._batch_max = batch_max
        self._task: asyncio.Task | None = None
        # 停止标志：哨兵放不进满队列时的收尾后备（消费循环每批之后检查）
        self._stop_requested = False
        # 消费协程死亡标志：put 的等待者靠它醒来并放弃（否则读帧循环会
        # 永久阻塞在满队列上，消费协程已经不在了）
        self._failed = asyncio.Event()

    # ---- 读帧循环一侧 ----

    async def put(self, message: dict) -> None:
        """入队一帧（队列满时等待——背压直接传导回读循环，语义与旧实现一致）。

        消费协程已死亡时立刻失败：管道已断，读帧循环应当随连接一起收场
        （baton 重连走全新连接），不能在没人消费的队列上永远等下去。
        """
        put_task = asyncio.get_running_loop().create_task(self._queue.put(message))
        failed_task = asyncio.get_running_loop().create_task(self._failed.wait())
        try:
            done, _pending = await asyncio.wait(
                {put_task, failed_task}, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            failed_task.cancel()
            if not put_task.done():
                put_task.cancel()
        if self._failed.is_set():
            raise ConnectionError("事件入库管道已失败，连接应当关闭")

    def start(self) -> None:
        """启动消费协程（attach 完成后调用）。"""
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop_and_drain(self) -> None:
        """停止并排干：哨兵入队后等待消费协程把剩余帧处理完（带超时上限）。

        连接关闭路径（ws 处理器的 finally）调用：turn 进程退出对账依赖
        "尾部事件先写库"（jobs.py 等连接分离后排干），这里保证排干发生在
        分离之前。
        """
        if self._task is None:
            return
        try:
            self._queue.put_nowait(_CLOSE)
        except asyncio.QueueFull:
            # 队列打满放不进哨兵：消费循环每批之后还会查 stop 标志，靠它收尾
            self._stop_requested = True
        try:
            await asyncio.wait_for(asyncio.shield(self._task), DRAIN_TIMEOUT_SECONDS)
        except TimeoutError:
            logger.warning("turn %s 事件入库排干超时，放弃等待", self._turn_id)
            self._task.cancel()
        except asyncio.CancelledError:
            raise
        self._task = None

    # ---- 消费协程 ----

    async def _run(self) -> None:
        while True:
            message = await self._queue.get()
            if message is _CLOSE or self._stop_requested:
                return
            batch = [message]
            while len(batch) < self._batch_max and not self._queue.empty():
                nxt = self._queue.get_nowait()
                if nxt is _CLOSE:
                    # 哨兵可能在批量取帧的窗口被取到：置停止标志、不入批，
                    # 本批处理完后收尾（stop_and_drain 的等待随之结束）
                    self._stop_requested = True
                    break
                batch.append(nxt)
            try:
                rows, valid = self._partition(batch)
                inserted = await self._store.insert_events_batch(rows) if rows else []
                for item, first_seen in zip(valid, inserted, strict=True):
                    await self._apply_event(item, first_seen)
            except asyncio.CancelledError:
                raise
            except BaseException as exc:  # 连接级故障：关连接，baton 重连整体重发
                logger.warning("turn %s 事件入库失败，关闭连接等待重发：%r", self._turn_id, exc)
                self._failed.set()  # 唤醒 put 的等待者（若有），读帧循环随之收场
                await self._close_connection(exc)
                return
            if self._stop_requested and self._queue.empty():
                return

    def _partition(self, batch: list[dict]) -> tuple[list[dict], list[dict]]:
        """帧列表 -> (待写行, 有效帧)。两个列表按下标一一对应（无效帧剔除）。"""
        rows: list[dict] = []
        valid: list[dict] = []
        for message in batch:
            row = self._event_row(message)
            if row is not None:
                rows.append(row)
                valid.append(message)
        return rows, valid

    def _event_row(self, message: dict) -> dict | None:
        """事件帧 -> 待写事件行；None = 帧缺 event_id（无效帧，记日志跳过）。"""
        event_id = str(message.get("event_id", ""))
        if not event_id:
            logger.warning(
                "turn %s 收到缺 event_id 的事件帧，跳过：%s", self._turn_id, message.get("event")
            )
            return None
        return {
            "event_id": event_id,
            "turn_id": self._turn_id,
            "session_id": self._session_id,
            "job_id": self._job_id,
            "event": str(message.get("event", "")),
            "ts": str(message.get("ts", "")),
            "payload": message,
        }

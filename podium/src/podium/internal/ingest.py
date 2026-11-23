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

写确认管道：批次写库提交之后，推进本 turn 的确认位置（已持久化的最大
event_id），并按调度策略让调用方向 baton 下发 ack 命令——闭合边界立即确认，
否则按最小间隔节流。baton 收到即释放对应暂存帧，重连时按 attach_ack 携带
的确认位置只补发缺口。ack 是尽力而为：下发失败不影响本管道的消费。

闭合 chunk 修剪：流式块（message_chunk）在所属消息闭合后由调用方删除——
正文已聚合进 messages 表，原始 chunk 行只剩存储成本。扫描批次时同步归组
（同一 message_id 的 chunk 归一组；message_id 切换 / message_end /
turn_finished 即闭合），闭合组的 event_id 经回调交给调用方，调用方以 ack
为闸门执行删除（只删 baton 已确认不会再重发的行，防止补发重复入库污染
聚合器）。换连接（重连）后旧连接未闭合分组的残留不追踪，量级为单条消息。

异常语义与旧实现一致：任何一步失败都视为连接级故障——记录日志、关闭连
接、退出消费循环；baton 重连后重发缺口事件，podium 按 event_id 去重，
不会丢也不会重。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from podium.ids import now_ts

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

# 两次确认之间的最小间隔（秒）：闭合边界立即确认，长时间无闭合边界时靠它
# 兜住节奏，避免病态的超长单条消息把确认位置钉死、baton 的暂存迟迟无法释放
ACK_MIN_INTERVAL = 1.0


class EventIngestor:
    """一条 baton 连接的事件入库管道（每连接一个实例，连接关闭即废弃）。"""

    def __init__(
        self,
        *,
        store,
        turn_id: str,
        session_id: str,
        job_id: str | None,
        execution_index: int | None = None,
        apply_event: Callable[[dict, bool], Awaitable[None]],
        close_connection: Callable[[BaseException], Awaitable[None]],
        queue_max: int = QUEUE_MAX,
        batch_max: int = BATCH_MAX,
        on_persisted: Callable[[str, bool, list[str]], Awaitable[None]] | None = None,
        ack_min_interval: float = ACK_MIN_INTERVAL,
    ) -> None:
        self._store = store
        self._turn_id = turn_id
        self._session_id = session_id
        self._job_id = job_id
        self._execution_index = execution_index
        # 应用回调：按序逐帧执行类型化处理与广播；(帧, 是否首次写入)
        self._apply_event = apply_event
        # 连接级故障的出口：关掉这条 WebSocket，baton 会重连并整体重发
        self._close_connection = close_connection
        # 写确认回调：(批次末帧 event_id, 是否下发 ack, 本批闭合消息的 chunk
        # event_id 列表)；None = 不做确认调度。下发失败由回调自行承担
        # （ack 是尽力而为），不向上传播
        self._on_persisted = on_persisted
        self._ack_min_interval = ack_min_interval
        # 前一条 message_chunk 的 message_id（闭合边界判定用，协议 §6）
        self._last_chunk_message_id: str | None = None
        # 当前打开消息的 chunk event_id 列表（闭合时整组交给调用方修剪）
        self._open_chunk_ids: list[str] = []
        # 上次下发 ack 的单调时钟（节流基线；None = 尚未确认过，首批立即确认）
        self._last_ack_time: float | None = None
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
            raise ConnectionError(
                "the event ingest pipeline has failed; the connection should be closed"
            )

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
            logger.warning(
                "turn %s: event ingest drain timed out, giving up the wait", self._turn_id
            )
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
                inserted = (
                    await self._store.insert_events_batch(
                        rows,
                        execution_index=self._execution_index,
                    )
                    if rows
                    else []
                )
                # 写确认紧跟事务提交：此刻"确认位置之前已全部持久化"成立
                await self._notify_persisted(valid)
                for item, first_seen in zip(valid, inserted, strict=True):
                    await self._apply_event(item, first_seen)
            except asyncio.CancelledError:
                raise
            except BaseException as exc:  # 连接级故障：关连接，baton 重连整体重发
                logger.warning(
                    "turn %s: event ingest failed, closing the connection to wait for a resend: %r",
                    self._turn_id,
                    exc,
                )
                self._failed.set()  # 唤醒 put 的等待者（若有），读帧循环随之收场
                await self._close_connection(exc)
                return
            if self._stop_requested and self._queue.empty():
                return

    # ---- 写确认调度 ----

    async def _notify_persisted(self, frames: list[dict]) -> None:
        """批次持久化后的确认推进：必要时经回调下发 ack（协议 §6 的确认应答）。

        ack 语义 = "该 event_id 及之前已持久化"。确认位置取批次末帧——同一事务
        写入，提交即整批成立。本批闭合消息的 chunk event_id 一并交给调用方
        （调用方以 ack 为闸门执行行删除，见模块说明）。
        """
        if self._on_persisted is None or not frames:
            return
        last_id = str(frames[-1].get("event_id", "")) or None
        if last_id is None:
            return
        had_closure, closed_chunk_ids = self._scan_batch(frames)
        should_ack = self._ack_due(had_closure)
        if should_ack:
            self._last_ack_time = time.monotonic()
        await self._on_persisted(last_id, should_ack, closed_chunk_ids)

    def _scan_batch(self, frames: list[dict]) -> tuple[bool, list[str]]:
        """扫一批帧，返回（是否出现闭合边界，本批闭合消息的 chunk event_id 列表）。

        闭合判定：同一 provider 会话内 message_chunk 的 message_id 发生变化，
        即前一条消息已经结束——与消息聚合器的切分判定同源。message /
        message_end / turn_finished 也会闭合当前打开的消息（聚合器在这三类
        事件上落库缓冲）。tool_call 等其他事件不闭合（chunk 与工具调用交错
        属于同一条消息的正常形态）。
        """
        had_closure = False
        closed_chunk_ids: list[str] = []
        for message in frames:
            event = str(message.get("event", ""))
            if event == "message_chunk":
                data = message.get("data") if isinstance(message.get("data"), dict) else {}
                message_id = data.get("message_id")
                if not isinstance(message_id, str) or not message_id:
                    continue
                if (
                    self._last_chunk_message_id is not None
                    and message_id != self._last_chunk_message_id
                ):
                    had_closure = True
                    closed_chunk_ids.extend(self._open_chunk_ids)
                    self._open_chunk_ids = []
                self._last_chunk_message_id = message_id
                event_id = str(message.get("event_id", ""))
                if event_id:
                    self._open_chunk_ids.append(event_id)
            elif event in ("message", "message_end", "turn_finished"):
                closed_chunk_ids.extend(self._open_chunk_ids)
                self._open_chunk_ids = []
                self._last_chunk_message_id = None
        return had_closure, closed_chunk_ids

    def _ack_due(self, had_closure: bool) -> bool:
        """确认调度：闭合边界立即确认；否则按最小间隔节流（首批也立即确认，
        baton 连上不久就能释放建连阶段的帧）。"""
        if had_closure or self._last_ack_time is None:
            return True
        return (time.monotonic() - self._last_ack_time) >= self._ack_min_interval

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
                "turn %s: received an event frame without event_id, skipping it: %s",
                self._turn_id,
                message.get("event"),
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
            "timing_at": now_ts(),
        }

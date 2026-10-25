"""queue_manager：排队队列生命周期的唯一管理方（设计文档 §4）。

排队任务是 queued_tasks 表里的一行「待发布的发布请求」：行在 = 在等，
出队与撤销都是删行。职责：入队、排空（优先标记 → 队首）、立刻执行
（抢占）、撤销、出队失败的显式收尾（经 store.create_failed_turn 构造
failed turn，不走正常发布路径）。

排空触发点：turn 终态钩子（简单 turn 在 TurnManager._finalize、编排 turn
在 Engine._finalize_turn，均经 drain_queue 取会话锁）、发布入口的空闲竞态
分支（publish_or_enqueue 锁内直接调 drain_locked）、启动排空（server 启动
序列，drain_startup_queues）。

抢占优先标记（preferred_next）是进程内内存态：单值覆盖实现「后点优先」；
出队（含失败转 failed turn 的删行场景）与撤销时清除；标记指向的行已不
存在时自动清除并回落队首。

用法示例：
    result = await manager.publish_or_enqueue(session_id=..., provider=...,
                                              workdir=..., prompt_blocks=[...])
    if isinstance(result, PublishEnqueued):
        ...  # 忙时入队：result.queue_id
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Any

from podium.bus import Bus
from podium.ids import new_queue_id, new_turn_id, now_ts
from podium.serializers import queued_task_to_api
from podium.store import Store

if TYPE_CHECKING:
    from podium.conductor.jobs import ActiveTurn
    from podium.turn_manager import TurnManager

logger = logging.getLogger("podium.queue")


class QueueManager:
    """排队队列管理：入队 / 排空 / 抢占 / 撤销 / 出队失败收尾。

    构造方式与 Engine 同款（TurnManager 创建并注入自身引用），避免循环导入；
    出队发布复用 TurnManager 的无锁内核（_open_turn_locked /
    _publish_orchestrated_locked），与直接发布走完全相同的登记与执行链路。
    """

    def __init__(self, store: Store, bus: Bus, manager: TurnManager) -> None:
        self._store = store
        self._bus = bus
        self._manager = manager
        # 抢占优先标记（会话 → queue_id；内存态，重启丢失后按 FIFO 排空）
        self._preferred_next: dict[str, str] = {}

    # ---- 优先标记 ----

    def preferred_next(self, session_id: str) -> str | None:
        """会话当前的抢占优先项（无则 None；测试与后续 API 层合并 preferred 用）。"""
        return self._preferred_next.get(session_id)

    def clear_preferred(self, session_id: str) -> None:
        """清除会话的优先标记（DELETE 会话级联时一并清理）。"""
        self._preferred_next.pop(session_id, None)

    # ---- 入队 ----

    async def enqueue(
        self,
        *,
        session_id: str,
        provider: str | None,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
        template_row: dict | None = None,
    ) -> str:
        """把一条发布请求写成排队行（调用方必须已持有会话锁），返回 queue_id。

        编排任务经 template_row 冻结模板快照（name / version / body_json 全文），
        简单任务三列全 NULL。入队即广播 queue{enqueue} 帧。
        """
        queue_id = new_queue_id()
        await self._store.insert_queued_task(
            queue_id=queue_id,
            session_id=session_id,
            provider=provider,
            agent=agent,
            thought_level=thought_level,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            created_at=now_ts(),
            template_name=template_row["name"] if template_row else None,
            template_version=template_row["version"] if template_row else None,
            template_json=template_row["body_json"] if template_row else None,
        )
        row = await self._store.get_queued_task(queue_id)
        assert row is not None
        item = queued_task_to_api(row)
        item["preferred"] = False
        await self._emit("enqueue", session_id, item=item)
        logger.info("session %s 入队排队任务 %s", session_id, queue_id)
        return queue_id

    # ---- 排空 ----

    async def drain_queue(self, session_id: str) -> bool:
        """排空入口（外部触发：终态钩子 / 启动排空）：取会话锁后排空一次。

        排空结束且会话空闲时顺手清掉锁字典条目（D13 防无限增长；出队发布
        会重建活跃映射，空闲判定不受影响）。
        """
        async with self._manager.session_lock(session_id):
            result = await self.drain_locked(session_id)
        self._manager._cleanup_lock_if_idle(session_id)
        return result

    async def drain_locked(self, session_id: str) -> bool:
        """会话锁内的排空（调用方必须已持有锁）：忙则不动；否则出队一项执行。

        会话忙（有在途 turn）时不动队列——调用方是终态钩子时在途登记尚未
        摘除的窗口由调用方顺序保证（终态落库 → 释放 → 钩子）。出队即删行
        并清除命中的优先标记（发布成败都算已出队）；发布失败经
        create_failed_turn 显式构造 failed turn 后继续尝试下一项（队列单调
        缩短，while 循环有界）。返回 True = 有排队项成功出队并开始执行。
        """
        while True:
            if await self._store.get_active_turn(session_id) is not None:
                return False
            item = await self._take_preferred_or_head(session_id)
            if item is None:
                return False
            queue_id = item["queue_id"]
            await self._store.delete_queued_task(queue_id)
            # 出队即清优先标记（含失败场景：删行即清，不依赖发布成败）
            if self._preferred_next.get(session_id) == queue_id:
                self._preferred_next.pop(session_id, None)
            turn_id = new_turn_id()
            # 先广播 dequeue 帧（带 turn_id 映射），订阅者随后收到新 turn 的
            # pending 帧（§4.10 帧顺序：终态帧 → dequeue 帧 → pending 帧）
            await self._emit("dequeue", session_id, queue_id=queue_id, turn_id=turn_id)
            try:
                await self._publish_dequeued(item, turn_id=turn_id)
            except Exception as exc:
                # 完整堆栈进日志（编程错误不能被吞成 dequeue_failed 后无从
                # 排查）；失败原因仍写入 failed turn 的 error_message
                logger.exception("排队任务 %s 出队发布失败", queue_id)
                await self._finalize_dequeue_failure(item, turn_id=turn_id, reason=str(exc))
                continue  # 队列已缩短，继续下一项
            return True

    async def _take_preferred_or_head(self, session_id: str) -> dict[str, Any] | None:
        """取本次出队的行：优先标记指向的行优先，否则队首。

        标记指向的行已不存在（撤销 / 级联删除后的残留）→ 自动清除标记并
        回落队首。
        """
        preferred = self._preferred_next.get(session_id)
        if preferred is not None:
            item = await self._store.get_queued_task(preferred)
            if item is not None:
                return item
            logger.info("session %s 的优先标记指向已不存在的行，回落队首", session_id)
            self._preferred_next.pop(session_id, None)
        return await self._store.get_head_queued_task(session_id)

    async def _publish_dequeued(self, item: dict[str, Any], *, turn_id: str) -> ActiveTurn:
        """以排队行存储的参数走正常发布流程（出队 = 删行 + 复用无锁内核）。

        编排任务用入队时冻结的模板快照（不再读 templates 表——模板被删或
        改版不影响已排队任务）；简单任务与直接发布同口径（含桥接糖化）。
        turn_id 由调用方预生成传入，保证 dequeue 帧先于 pending 帧到达。
        """
        session_id = item["session_id"]
        prompt_blocks = json.loads(item["prompt_json"])
        if item["template_name"] is not None:
            template_row = {
                "name": item["template_name"],
                "version": item["template_version"],
                "body_json": item["template_json"],
            }
            return await self._manager._publish_orchestrated_locked(
                session_id=session_id,
                workdir=item["workdir"],
                prompt_blocks=prompt_blocks,
                template_row=template_row,
                default_provider=item["provider"],
                turn_id=turn_id,
            )
        ctx = await self._manager._open_turn_locked(
            session_id=session_id,
            provider=item["provider"],
            workdir=item["workdir"],
            prompt_blocks=prompt_blocks,
            agent=item["agent"],
            thought_level=item["thought_level"],
            single_identity=f"__single__:{item['provider']}",
            turn_id=turn_id,
        )
        ctx.task = asyncio.get_running_loop().create_task(self._manager._run_turn(ctx))
        return ctx

    async def _finalize_dequeue_failure(
        self, item: dict[str, Any], *, turn_id: str, reason: str
    ) -> None:
        """出队发布失败的显式收尾（§4.7）：不经发布路径构造 failed turn。

        写 failed turn 行（error_code=dequeue_failed）+ 物化 user 消息，
        并广播该 turn 的 failed 帧——失败可见于历史而不是无声消失。
        """
        await self._store.create_failed_turn(
            turn_id=turn_id,
            session_id=item["session_id"],
            provider=item["provider"],
            agent=item["agent"],
            thought_level=item["thought_level"],
            workdir=item["workdir"],
            prompt_blocks=json.loads(item["prompt_json"]),
            error_code="dequeue_failed",
            error_message=reason,
            created_at=now_ts(),
        )
        row = await self._store.get_turn(turn_id)
        if row is not None:
            from podium.serializers import turn_to_api

            self._bus.publish(
                session_id=item["session_id"],
                turn_id=turn_id,
                frame={"frame": "turn", "turn_id": turn_id, "turn": turn_to_api(row)},
            )

    # ---- 立刻执行（抢占，§4.5） ----

    async def run_now(self, session_id: str, queue_id: str) -> dict[str, Any]:
        """立刻执行一个排队任务。

        空闲：删行 + 立即发布，返回 {"status": "pending", "turn_id"}；
        忙（常态）：锁内置优先标记（后点优先=覆盖，重复点击=幂等）→ 锁外
        对当前 turn 触发既有取消流程；当前 turn 终态后终态钩子按标记把该项
        优先出队，返回 {"status": "preempting", "preempting_turn_id"}。
        排队行保留到真正出队，期间仍可撤销。查无 / 不属于该会话返回
        {"status": "not_found"}（API 层转 404）。
        """
        async with self._manager.session_lock(session_id):
            item = await self._store.get_queued_task(queue_id)
            if item is None or item["session_id"] != session_id:
                return {"status": "not_found"}
            active = await self._store.get_active_turn(session_id)
            if active is None:
                # 空闲：出队即发布（语义与 drain 一致；出队前清掉指向本项的标记）
                if self._preferred_next.get(session_id) == queue_id:
                    self._preferred_next.pop(session_id, None)
                await self._store.delete_queued_task(queue_id)
                turn_id = new_turn_id()
                await self._emit("dequeue", session_id, queue_id=queue_id, turn_id=turn_id)
                try:
                    ctx = await self._publish_dequeued(item, turn_id=turn_id)
                except Exception as exc:
                    # 发布失败：turn 已按 dequeue_failed 显式收尾，队列可能已被
                    # 排空推进——如实返回 failed 形态，不给调用方失真的 pending
                    logger.exception("排队任务 %s 立刻执行失败", queue_id)
                    await self._finalize_dequeue_failure(item, turn_id=turn_id, reason=str(exc))
                    await self.drain_locked(session_id)
                    return {"status": "failed", "queue_id": queue_id, "turn_id": turn_id}
                return {"status": "pending", "queue_id": queue_id, "turn_id": ctx.turn_id}
            # 忙：置抢占优先标记（锁内置位；覆盖即后点优先，重复置位即幂等）
            self._preferred_next[session_id] = queue_id
            preempting_turn_id = active["turn_id"]
            await self._emit("prefer", session_id, queue_id=queue_id)
        # 取消动作在锁外执行（取消链路不取会话锁）；当前 turn 恰好自然终态时
        # 活跃映射已摘除，cancel 走 "none" 分支，无害（§4.5 竞态容忍）
        ctx = self._manager.active_turn_by_id(preempting_turn_id)
        if ctx is not None:
            await self._manager.cancel(ctx)
        return {
            "status": "preempting",
            "queue_id": queue_id,
            "preempting_turn_id": preempting_turn_id,
        }

    # ---- 撤销（§4.6） ----

    async def withdraw(self, session_id: str, queue_id: str) -> bool:
        """撤销一个排队任务：锁内删行；命中优先项时同时清除标记。

        返回 False = 行不存在或不属于该会话（已出队 / 查无，API 层转 404）。
        排队行从未产生 turn / 消息，撤销后历史中不留任何记录。
        """
        async with self._manager.session_lock(session_id):
            item = await self._store.get_queued_task(queue_id)
            if item is None or item["session_id"] != session_id:
                return False
            deleted = await self._store.delete_queued_task(queue_id)
            if not deleted:  # pragma: no cover —— 存在性已校验，竞态兜底
                return False
            if self._preferred_next.get(session_id) == queue_id:
                self._preferred_next.pop(session_id, None)
            await self._emit("withdraw", session_id, queue_id=queue_id)
            return True

    # ---- 帧广播 ----

    async def _emit(self, action: str, session_id: str, **extra: Any) -> None:
        """queue 帧广播（会话作用域：turn_id 不传即只扇出 session 订阅者）。"""
        frame: dict[str, Any] = {
            "frame": "queue",
            "session_id": session_id,
            "action": action,
            "queued_count": await self._store.count_queued_tasks(session_id),
        }
        frame.update(extra)
        self._bus.publish(session_id=session_id, turn_id=None, frame=frame)

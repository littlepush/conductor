"""metadata 后台增量调度（Issue #184）：预热 / 小时级巡检 / 事件触发 / 失败退避。

设计要点（与 api.md §6 / §7 对应）：

- 「什么时候采哪个 provider」只由本模块决定，采集执行统一走
  MetadataService.collect（单 provider 子进程 + 落库 + metadata_updated 帧）；
- 更新触发源四层互补：启动预热（立即一轮巡检）、可用性翻转事件
  （ProviderMonitor 每 30s 探测，经 observe_snapshot 喂入，翻转的 provider
  立即重采）、周期巡检（默认 1 小时，软 TTL 过期才排队——重启后数据仍新鲜
  则零 spawn）、手动强刷（request_all(force=True)，refresh=true 与
  REFRESH 按钮走这里，退避一并复位）；
- 失败退避：单点失败不落库不发帧（保留旧值），连续失败按 60→120→240→600
  秒拉长重试间隔（next_retry_at），巡检轮跳过未到期的；成功或手动强刷后
  复位。最坏恢复延迟约一个巡检周期；
- 巡检频率取小时级的理由：模型 / 技能清单的实际变化是小时级甚至天级事件
  （用户确认），秒级新鲜度交给翻转事件与手动强刷，常态运行的 spawn 次数
  压到每天个位数。

挂载在 server.py 的 lifespan（对齐 ProviderMonitor 先例）：workers 恒启动
（request 通道必须可用，测试关闭的只是巡检循环），shutdown cancel。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Iterable
from datetime import datetime

from podium.ids import now_ts
from podium.metadata_service import MetadataCollectError, MetadataService
from podium.store import Store

logger = logging.getLogger("podium.metadata_refresher")

# 巡检周期（1 小时兜底）：清单变化频率是小时级事件，短周期巡检只会白 spawn
REFRESH_INTERVAL_SECONDS = 3600.0
# 失败退避序列（秒）：60 → 120 → 240 → 600 封顶
BACKOFF_SEQUENCE = (60.0, 120.0, 240.0, 600.0)


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class MetadataRefresher:
    """采集调度循环：队列 + 并发 worker + 退避表；采集本身在 MetadataService。"""

    def __init__(
        self,
        *,
        service: MetadataService,
        store: Store,
        interval: float = REFRESH_INTERVAL_SECONDS,
        concurrency: int = 3,
        patrol_enabled: bool = True,
    ) -> None:
        self._service = service
        self._store = store
        self._interval = interval
        self._concurrency = concurrency
        self._patrol_enabled = patrol_enabled
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        # 已入队未完成（去重 + collecting 名单的同一份真相）
        self._pending: set[str] = set()
        # name -> (连续失败次数, next_retry_at monotonic)
        self._backoff: dict[str, tuple[int, float]] = {}
        # ProviderMonitor 喂入的最新可用性快照（None = 还没喂过）
        self._known: dict[str, bool] | None = None
        self._worker_tasks: list[asyncio.Task] = []
        self._patrol_task: asyncio.Task | None = None

    # ---- lifecycle ----

    def start(self) -> None:
        """启动 workers（恒起）与巡检循环（patrol_enabled 才起），并清理旧全量行。"""
        if self._worker_tasks:
            return
        # 旧全量行退役清理（Issue #184）：拼装读取不再走它，启动时幂等删除一次
        asyncio.get_running_loop().create_task(self._cleanup_legacy_rows())
        self._worker_tasks = [
            asyncio.create_task(self._worker()) for _ in range(max(1, self._concurrency))
        ]
        if self._patrol_enabled:
            self._patrol_task = asyncio.create_task(self._patrol_loop())

    async def stop(self) -> None:
        """停止全部后台任务并等待退出（server lifespan 的 shutdown 调用）。"""
        for task in self._worker_tasks:
            task.cancel()
        if self._patrol_task is not None:
            self._patrol_task.cancel()
        for task in [*self._worker_tasks, self._patrol_task]:
            if task is None:
                continue
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._worker_tasks = []
        self._patrol_task = None

    async def _cleanup_legacy_rows(self) -> None:
        try:
            await self._store.delete_full_metadata_row()
        except Exception:  # noqa: BLE001 - 清理失败不影响启动
            logger.warning(
                "failed to clean up the legacy full metadata row (ignored; will retry on next startup)",
                exc_info=True,
            )

    # ---- request 通道（api refresh=true / 翻转事件 / 巡检共用） ----

    def request(self, providers: Iterable[str], *, force: bool = False) -> None:
        """排队采集（去重）；force 一并复位该 provider 的退避状态。"""
        for name in providers:
            if force:
                self._backoff.pop(name, None)
            if name in self._pending:
                continue
            self._pending.add(name)
            self._queue.put_nowait(name)

    async def request_all(self, *, force: bool = False) -> list[str]:
        """对全部已知 provider 排队；返回实际排到的名单。

        名单 = Monitor 快照 ∪ 库里已有条目行；两者皆空（首装且探测未跑）时
        现场 spawn 一次 providers list 兜底（毫秒级本地探测）。
        """
        names = await self._known_names()
        if not names:
            with contextlib.suppress(MetadataCollectError):
                names = await self._service.list_provider_names()
        self.request(names, force=force)
        return sorted(set(names))

    def collecting(self) -> list[str]:
        """当前排队 + 在途的 provider 名单（全量接口的 collecting 字段）。"""
        return sorted(self._pending)

    def observe_snapshot(self, snapshot: dict[str, bool]) -> None:
        """ProviderMonitor 每轮探测后喂入的最新可用性快照；翻转的 provider 立即重采。

        首轮只建基线不触发（对齐 monitor 的先例：启动时前端各查询本来就会拉）。
        """
        previous = self._known
        self._known = dict(snapshot)
        if previous is None:
            return
        flipped = [name for name, available in snapshot.items() if previous.get(name) != available]
        if flipped:
            logger.info(
                "provider availability flipped, triggering single-provider re-collection: %s",
                ", ".join(flipped),
            )
            self.request(flipped)

    # ---- workers ----

    async def _worker(self) -> None:
        while True:
            name = await self._queue.get()
            try:
                await self._service.collect(name, refresh=True)
                self._backoff.pop(name, None)
            except asyncio.CancelledError:
                raise
            except MetadataCollectError as exc:
                self._record_failure(name, exc)
            except Exception:  # noqa: BLE001 - 单个 provider 的意外异常不允许打断 worker
                logger.warning(
                    "background metadata collection raised an exception (provider=%s)",
                    name,
                    exc_info=True,
                )
            finally:
                self._pending.discard(name)
                self._queue.task_done()

    def _record_failure(self, name: str, exc: MetadataCollectError) -> None:
        """失败记退避：不落库不发帧（保留旧值），拉长下次重试间隔。"""
        fails = self._backoff.get(name, (0, 0.0))[0] + 1
        delay = BACKOFF_SEQUENCE[min(fails - 1, len(BACKOFF_SEQUENCE) - 1)]
        self._backoff[name] = (fails, time.monotonic() + delay)
        logger.warning(
            "background metadata collection failed (provider=%s, attempt %d, retry allowed in %.0f s): %s",
            name,
            fails,
            delay,
            exc.message,
        )

    # ---- 巡检（预热 + 周期兜底） ----

    async def _patrol_loop(self) -> None:
        # 首轮立即跑（启动预热），之后按周期轮转；无过期行时零 spawn
        while True:
            try:
                await self._patrol_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 循环体不允许被单轮异常打断
                logger.warning(
                    "metadata patrol round raised an exception, skipping this round", exc_info=True
                )
            await asyncio.sleep(self._interval)

    async def _patrol_once(self) -> list[str]:
        """一轮巡检：对软 TTL 过期且不在退避中的 provider 排队重采。"""
        rows = await self._store.latest_metadata_entries()
        collected = {name: collected_at for name, _payload, collected_at in rows}
        names = set(collected) | set(self._known or {})
        if not names:
            return []
        now_dt = _parse_iso(now_ts())
        now_mono = time.monotonic()
        due: list[str] = []
        for name in sorted(names):
            _fails, until = self._backoff.get(name, (0, 0.0))
            if now_mono < until:
                continue
            collected_at = collected.get(name)
            # 无行（新装的 provider 还没采过）视为过期，必须排队
            if (
                collected_at is None
                or (now_dt - _parse_iso(collected_at)).total_seconds() > self._service.ttl
            ):
                due.append(name)
        if due:
            self.request(due)
        return due

    async def _known_names(self) -> list[str]:
        """已知 provider 名单：Monitor 快照 ∪ 库里已有条目行。"""
        rows = await self._store.latest_metadata_entries()
        names = {name for name, _payload, _collected_at in rows} | set(self._known or {})
        return sorted(names)

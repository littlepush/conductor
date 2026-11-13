"""Provider 可用性定期探测与变化推送（Issue #178）。

用户先装 Conductor、后装其他 provider 是常态：可用性不能「启动时采一次就
固化」。本模块起一个后台循环，每轮 spawn `<baton_exec> providers list --json`
（baton 侧纯本地探测：可执行文件四层解析 + 登录态探测，毫秒级，不 spawn
agent），与上一轮结果比较：

- 有变化（任一 provider 的 available 翻转）：
  ① 广播 server 作用域帧 `providers_changed {providers: [{name, available}]}`
     （客户端 serverEventSync 收到后失效 metadata 查询，provider 下拉自动
     重拉更新）；
  ② 失效该 metadata 快照（删除受影响 provider 的快照行 + 全量行），下一次
     fetchMetadata 强制重采能力清单；
- 无变化：什么都不做（不推帧不打扰前端）；
- 首轮只建基线不推帧（podium 启动时前端各查询本来就会拉一次）；
- baton 不可用（spawn 失败 / 输出无合法信封）：安静跳过本轮，记 warning。

挂载在 server.py 的 lifespan（对齐 _staging_cleanup_loop 先例）：
on_startup create_task，shutdown cancel。探测周期 PROVIDER_MONITOR_INTERVAL_SECONDS
默认 30 秒。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging

from podium.bus import Bus
from podium.store import Store

logger = logging.getLogger("podium.provider_monitor")

PROVIDER_MONITOR_INTERVAL_SECONDS = 30.0
# 单轮探测的子进程超时（providers list 是毫秒级本地探测，10 秒足够宽裕）
PROBE_TIMEOUT_SECONDS = 10.0


def parse_providers_snapshot(stdout: bytes) -> dict[str, bool] | None:
    """baton providers list --json 的 stdout → {provider 名: available}；无合法信封返回 None。"""
    try:
        envelope = json.loads(stdout.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    providers = envelope.get("providers") if isinstance(envelope, dict) else None
    if not isinstance(providers, list):
        return None
    snapshot: dict[str, bool] = {}
    for row in providers:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            continue
        snapshot[row["name"]] = bool(row.get("available"))
    return snapshot or None


class ProviderMonitor:
    """provider 可用性探测循环：spawn → diff → publish + invalidate。"""

    def __init__(
        self,
        *,
        store: Store,
        bus: Bus,
        baton_exec: str,
        interval: float = PROVIDER_MONITOR_INTERVAL_SECONDS,
    ) -> None:
        self._store = store
        self._bus = bus
        self._baton_exec = baton_exec
        self._interval = interval
        self._task: asyncio.Task | None = None
        # 上一轮的可用性快照（name → available）；None = 还没建基线
        self._previous: dict[str, bool] | None = None

    def start(self) -> None:
        """启动后台循环（server lifespan 的 on_startup 调用）。"""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """停止后台循环并等待退出（server lifespan 的 shutdown 调用）。"""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        # 首轮立即探测（建基线），之后按周期轮转
        while True:
            try:
                await self.probe_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 循环体不允许被单轮异常打断
                logger.warning("provider 探测轮异常，跳过本轮", exc_info=True)
            await asyncio.sleep(self._interval)

    async def probe_once(self) -> bool:
        """跑一轮探测；有变化时推帧并失效快照。返回本轮是否发现了变化。"""
        snapshot = await self._probe()
        if snapshot is None:
            logger.warning("provider 探测无合法输出（baton 不可用或输出异常），跳过本轮")
            return False
        previous = self._previous
        self._previous = snapshot
        if previous is None:
            # 首轮：只建基线（podium 启动时前端各查询本来就会拉一次）
            return False
        if snapshot == previous:
            return False

        changed = {
            name: available
            for name, available in snapshot.items()
            if previous.get(name) != available
        }
        # 失效受影响 provider 的 metadata 快照（能力清单重采才会带上新状态）
        for name in changed:
            await self._store.invalidate_metadata_snapshots(name)
        self._bus.publish_server(
            frame={
                "frame": "providers_changed",
                "providers": [
                    {"name": name, "available": available}
                    for name, available in sorted(changed.items())
                ],
            }
        )
        logger.info(
            "provider 可用性变化：%s（已广播 providers_changed 并失效 metadata 快照）",
            ", ".join(
                f"{name}={'可用' if available else '不可用'}"
                for name, available in sorted(changed.items())
            ),
        )
        return True

    async def _probe(self) -> dict[str, bool] | None:
        """spawn baton providers list --json 并解析；失败返回 None。"""
        try:
            proc = await asyncio.create_subprocess_exec(
                self._baton_exec,
                "providers",
                "list",
                "--json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            logger.warning("provider 探测无法启动 baton 子进程：%s", exc)
            return None
        try:
            stdout, _stderr = await asyncio.wait_for(proc.communicate(), PROBE_TIMEOUT_SECONDS)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            logger.warning("provider 探测超时（%.0f 秒），子进程已硬杀", PROBE_TIMEOUT_SECONDS)
            return None
        return parse_providers_snapshot(stdout)

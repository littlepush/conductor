"""Provider 可用性定期探测与变化推送（Issue #178；Issue #184 调整联动方式）。

用户先装 Conductor、后装其他 provider 是常态：可用性不能「启动时采一次就
固化」。本模块起一个后台循环，每轮 spawn `<baton_exec> providers list --json`
（baton 侧纯本地探测：可执行文件四层解析 + 登录态探测，毫秒级，不 spawn
agent），与上一轮结果比较：

- 每轮探测成功都把最新快照喂给 on_snapshot 回调（Issue #184：MetadataRefresher
  据此维护 provider 名单，翻转的 provider 由它单点重采——快照行不再删除，
  重采成功后 metadata_updated 帧自然补上能力清单）；
- 有变化（任一 provider 的 available 翻转）：广播 server 作用域帧
  `providers_changed {providers: [{name, available}]}`（客户端 serverEventSync
  收到后失效 metadata 查询，provider 下拉自动重拉更新）；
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
from collections.abc import Callable

from podium.bus import Bus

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
    """provider 可用性探测循环：spawn → diff → publish + 喂快照。"""

    def __init__(
        self,
        *,
        bus: Bus,
        baton_exec: str,
        interval: float = PROVIDER_MONITOR_INTERVAL_SECONDS,
        on_snapshot: Callable[[dict[str, bool]], None] | None = None,
    ) -> None:
        self._bus = bus
        self._baton_exec = baton_exec
        self._interval = interval
        self._on_snapshot = on_snapshot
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
                logger.warning(
                    "provider probe round raised an exception, skipping this round", exc_info=True
                )
            await asyncio.sleep(self._interval)

    async def probe_once(self) -> bool:
        """跑一轮探测；有变化时推帧。返回本轮是否发现了变化。"""
        snapshot = await self._probe()
        if snapshot is None:
            logger.warning(
                "provider probe returned no valid output (baton unavailable or bad output), skipping this round"
            )
            return False
        previous = self._previous
        self._previous = snapshot
        # 每轮都喂最新快照（Issue #184）：MetadataRefresher 维护名单 + 自行判断翻转
        if self._on_snapshot is not None:
            self._on_snapshot(snapshot)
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
            "provider availability changed: %s (providers_changed broadcast sent; the scheduler follows up with single-provider metadata re-collection)",
            ", ".join(
                f"{name}={'available' if available else 'unavailable'}"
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
            logger.warning("provider probe cannot start the baton subprocess: %s", exc)
            return None
        try:
            stdout, _stderr = await asyncio.wait_for(proc.communicate(), PROBE_TIMEOUT_SECONDS)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            logger.warning(
                "provider probe timed out (%.0f s); the subprocess was killed",
                PROBE_TIMEOUT_SECONDS,
            )
            return None
        return parse_providers_snapshot(stdout)

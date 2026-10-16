"""provider metadata 采集与缓存（设计文档 D10 / §6.6 / §7.1）。

- 采集：spawn `<baton_exec> metadata [provider] [--workdir <dir>] --json`，
  stdout 解析 JSON 信封（baton_version / generated_at / providers[]）；
- 兜底优先级（§6.6 从上到下）：信封合法 → 透传（退出码非 0 仅记日志，覆盖
  baton「单 provider 形态 exit 2 配 --json 输出完整信封」契约）；无信封且
  退出码非 0 → metadata_failed；超时硬杀（单 30s / 全量 120s）→
  metadata_timeout；baton 不可用 → metadata_unavailable；
- 缓存：metadata_snapshots 表，TTL 300s；cache_key 归一
  `"{provider|空}|{workdir 绝对路径}"`（全量形态 provider 列存空串，
  payload 存完整信封；单 provider 行 payload 存该条目）；refresh=true 跳过读；
- 并发合并：相同 cache_key 的并发采集只 spawn 一次（in-flight Future 合并）。

用法示例：
    service = MetadataService(store=store, baton_exec="baton")
    result = await service.collect(provider="opencode", workdir="/p")
    result.cache_status   # "hit" | "miss"
    result.envelope       # 信封 / 条目原样 dict
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime

from podium.ids import now_ts
from podium.store import Store

logger = logging.getLogger("podium.metadata")

TTL_SECONDS = 300
SINGLE_TIMEOUT_SECONDS = 30.0
ALL_TIMEOUT_SECONDS = 120.0


class MetadataCollectError(Exception):
    """采集失败（API 层转 502；code ∈ metadata_failed / metadata_timeout /
    metadata_unavailable，§8.1 错误码枚举）。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class CollectResult:
    """一次采集 / 命中的结果。"""

    cache_status: str  # "hit" | "miss"
    envelope: dict  # 信封或条目原样（透传给客户端）


def cache_key(provider: str | None, workdir: str | None) -> str:
    """归一 cache_key：`"{provider|空}|{workdir 绝对路径或空}"`（§7.1）。"""
    wd = os.path.abspath(os.path.expanduser(workdir)) if workdir else ""
    return f"{provider or ''}|{wd}"


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_envelope(stdout: bytes) -> dict | None:
    """stdout → 合法信封（dict 且 providers 为 list）；否则 None。"""
    try:
        envelope = json.loads(stdout.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(envelope, dict) or not isinstance(envelope.get("providers"), list):
        return None
    return envelope


class MetadataService:
    """metadata 采集编排：缓存命中 → in-flight 合并 → spawn → 落缓存。"""

    def __init__(
        self,
        store: Store,
        baton_exec: str,
        *,
        ttl: int = TTL_SECONDS,
        single_timeout: float = SINGLE_TIMEOUT_SECONDS,
        all_timeout: float = ALL_TIMEOUT_SECONDS,
    ) -> None:
        self._store = store
        self._baton_exec = baton_exec
        self.ttl = ttl
        self.single_timeout = single_timeout
        self.all_timeout = all_timeout
        self._inflight: dict[str, asyncio.Future] = {}

    async def collect(
        self, *, provider: str | None = None, workdir: str | None = None, refresh: bool = False
    ) -> CollectResult:
        """采集（或命中缓存）。失败抛 MetadataCollectError（API 层转 502）。"""
        key = cache_key(provider, workdir)
        if not refresh:
            payload = await self._store.get_fresh_metadata_snapshot(key, ttl=self.ttl, now=now_ts())
            if payload is not None:
                return CollectResult(cache_status="hit", envelope=payload)
        # 并发合并：相同 cache_key 的在途采集直接挂等（只 spawn 一次，D10）
        inflight = self._inflight.get(key)
        if inflight is not None:
            envelope = await inflight
            return CollectResult(cache_status="miss", envelope=envelope)
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._inflight[key] = future
        try:
            envelope = await self._spawn_collect(provider, workdir)
            await self._store_snapshots(provider, workdir, envelope)
            future.set_result(envelope)
            return CollectResult(cache_status="miss", envelope=envelope)
        except MetadataCollectError as exc:
            future.set_exception(exc)
            raise
        finally:
            self._inflight.pop(key, None)

    # ---- 采集子进程 ----

    def build_argv(self, provider: str | None, workdir: str | None) -> list[str]:
        """组装采集 argv：`metadata [provider] [--workdir <dir>] --json`（§2.2 契约）。"""
        argv = [self._baton_exec, "metadata"]
        if provider:
            argv.append(provider)
        if workdir:
            argv += ["--workdir", workdir]
        argv.append("--json")
        return argv

    async def _spawn_collect(self, provider: str | None, workdir: str | None) -> dict:
        try:
            proc = await asyncio.create_subprocess_exec(
                *self.build_argv(provider, workdir),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            raise MetadataCollectError(
                "metadata_unavailable", f"baton 不可用（无法启动采集子进程）：{exc}"
            ) from exc
        timeout = self.single_timeout if provider else self.all_timeout
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout)
        except TimeoutError:
            proc.kill()  # 硬杀
            await proc.wait()
            raise MetadataCollectError(
                "metadata_timeout",
                f"metadata 采集超时（{timeout:.0f} 秒），子进程已硬杀",
            ) from None
        envelope = parse_envelope(stdout)
        if envelope is None:
            stderr_tail = stderr.decode("utf-8", errors="replace").strip()[-2000:]
            raise MetadataCollectError(
                "metadata_failed",
                f"metadata 输出无合法信封（exit={proc.returncode}）"
                + (f"：{stderr_tail}" if stderr_tail else ""),
            )
        if proc.returncode != 0:
            # 信封合法 → 按信封透传，退出码仅记日志（§6.6 覆盖 baton 单形态 exit 2 契约）
            logger.warning(
                "metadata 采集退出码 %s（信封合法，按信封透传）：%s",
                proc.returncode,
                stderr.decode("utf-8", errors="replace").strip()[:500],
            )
        return envelope

    async def _store_snapshots(
        self, provider: str | None, workdir: str | None, envelope: dict
    ) -> None:
        """采集结果落缓存（§7.3）。

        全量形态（provider 为空）：写全量行（payload = 完整信封）+ 逐条目行；
        单 provider 形态：只写条目行（单条目信封不进全量行，避免全量请求
        命中残缺信封）。
        """
        wd_abs = os.path.abspath(os.path.expanduser(workdir)) if workdir else ""
        collected_at = now_ts()
        rows = []
        if provider is None:
            rows.append(
                {
                    "cache_key": cache_key(None, workdir),
                    "provider": "",
                    "workdir": wd_abs or None,
                    "payload": envelope,
                    "collected_at": collected_at,
                }
            )
        for entry in envelope.get("providers", []):
            if not isinstance(entry, dict) or not isinstance(entry.get("provider"), str):
                continue
            rows.append(
                {
                    "cache_key": cache_key(entry["provider"], workdir),
                    "provider": entry["provider"],
                    "workdir": wd_abs or None,
                    "payload": entry,
                    "collected_at": collected_at,
                }
            )
        await self._store.upsert_metadata_snapshots(rows)

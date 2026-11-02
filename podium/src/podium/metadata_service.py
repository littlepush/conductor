"""Provider metadata collection and caching (design doc D10 / §6.6 / §7.1).

- Collection: spawn `<baton_exec> metadata [provider] --json`, parse the JSON
  envelope on stdout (baton_version / generated_at / providers[]);
- Workdir is NOT part of collection (GitLab Issue #47): the provider / agent /
  model catalogs come from the account and the global config, not from a
  workdir — the spawn never passes --workdir (baton runs in its own neutral
  directory), so one collection result is shared globally;
- Fallback priority (§6.6 from top to bottom): a valid envelope -> pass through
  (a non-zero exit code is only logged, covering the baton contract of "the
  single-provider form exits 2 with --json while printing the full envelope");
  no envelope and a non-zero exit code -> metadata_failed; a timeout hard kill
  (15s single / 45s full) -> metadata_timeout; baton unavailable ->
  metadata_unavailable;
- Cache: the metadata_snapshots table, TTL 300s; the cache_key is the provider
  name (empty string for the full-volume form, which stores the full envelope
  in the payload; the single-provider row stores the entry in the payload);
  refresh=true skips the read;
- Concurrent merging: concurrent collections with the same cache_key only
  spawn once (in-flight Future merging).

Usage examples:
    service = MetadataService(store=store, baton_exec="baton")
    result = await service.collect(provider="opencode")
    result.cache_status   # "hit" | "miss"
    result.envelope       # the envelope / the entry as-is dict
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime

from podium.ids import now_ts
from podium.store import Store

logger = logging.getLogger("podium.metadata")

TTL_SECONDS = 300
# 超时收紧（GitLab Issue #46）：首次进入新 workdir 的空白草稿页会现场采集，
# 全量 120 秒太久——provider 下拉整段不可用窗口太长，前端已改为先用无 workdir
# 的缺省数据兜底，这里把上限压到 45 / 15 秒，失败快速暴露给前端提示。
SINGLE_TIMEOUT_SECONDS = 15.0
ALL_TIMEOUT_SECONDS = 45.0


class MetadataCollectError(Exception):
    """Collection failure (the API layer turns it into 502; code ∈ metadata_failed / metadata_timeout /
    metadata_unavailable, §8.1 error code enum)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class CollectResult:
    """The result of one collection / hit."""

    cache_status: str  # "hit" | "miss"
    envelope: dict  # the envelope or the entry as-is (passed through to the client)


def cache_key(provider: str | None) -> str:
    """The normalized cache_key: the provider name, empty string for the full-volume form.

    workdir is not part of the key (GitLab Issue #47): collection is
    workdir-independent, one global result is shared by everyone.
    """
    return provider or ""


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_envelope(stdout: bytes) -> dict | None:
    """stdout -> a valid envelope (a dict with providers as a list); otherwise None."""
    try:
        envelope = json.loads(stdout.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(envelope, dict) or not isinstance(envelope.get("providers"), list):
        return None
    return envelope


class MetadataService:
    """The metadata collection orchestration: cache hit -> in-flight merging -> spawn -> land in the cache."""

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

    async def collect(self, *, provider: str | None = None, refresh: bool = False) -> CollectResult:
        """Collect (or hit the cache). Failures raise MetadataCollectError (the API layer turns it into 502)."""
        key = cache_key(provider)
        if not refresh:
            payload = await self._store.get_fresh_metadata_snapshot(key, ttl=self.ttl, now=now_ts())
            if payload is not None:
                return CollectResult(cache_status="hit", envelope=payload)
        # Concurrent merging: an in-flight collection with the same cache_key is awaited directly (only one spawn, D10)
        inflight = self._inflight.get(key)
        if inflight is not None:
            envelope = await inflight
            return CollectResult(cache_status="miss", envelope=envelope)
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._inflight[key] = future
        try:
            envelope = await self._spawn_collect(provider)
            await self._store_snapshots(provider, envelope)
            future.set_result(envelope)
            return CollectResult(cache_status="miss", envelope=envelope)
        except MetadataCollectError as exc:
            future.set_exception(exc)
            raise
        finally:
            self._inflight.pop(key, None)

    # ---- collection subprocess ----

    def build_argv(self, provider: str | None) -> list[str]:
        """Assemble the collection argv: `metadata [provider] --json` (§2.2 contract).

        No --workdir (GitLab Issue #47): the catalogs do not depend on a
        workdir, baton runs in its own neutral directory.
        """
        argv = [self._baton_exec, "metadata"]
        if provider:
            argv.append(provider)
        argv.append("--json")
        return argv

    async def _spawn_collect(self, provider: str | None) -> dict:
        try:
            proc = await asyncio.create_subprocess_exec(
                *self.build_argv(provider),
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
            proc.kill()  # hard kill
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
            # A valid envelope -> pass through per the envelope, the exit code only logged (§6.6 covers the baton single-form exit 2 contract)
            logger.warning(
                "metadata collection exited with code %s (valid envelope, passing through per the envelope): %s",
                proc.returncode,
                stderr.decode("utf-8", errors="replace").strip()[:500],
            )
        return envelope

    async def _store_snapshots(self, provider: str | None, envelope: dict) -> None:
        """Land the collection result in the cache (§7.3).

        The full-volume form (provider empty): write the full-volume row
        (payload = the full envelope) + the per-entry rows; the single-provider
        form: only the entry row (a single-entry envelope does not enter the
        full-volume row, avoiding a full-volume request hitting an incomplete
        envelope). The workdir column is always empty: collection is
        workdir-independent (GitLab Issue #47).
        """
        collected_at = now_ts()
        rows = []
        if provider is None:
            rows.append(
                {
                    "cache_key": cache_key(None),
                    "provider": "",
                    "workdir": None,
                    "payload": envelope,
                    "collected_at": collected_at,
                }
            )
        for entry in envelope.get("providers", []):
            if not isinstance(entry, dict) or not isinstance(entry.get("provider"), str):
                continue
            rows.append(
                {
                    "cache_key": cache_key(entry["provider"]),
                    "provider": entry["provider"],
                    "workdir": None,
                    "payload": entry,
                    "collected_at": collected_at,
                }
            )
        await self._store.upsert_metadata_snapshots(rows)

"""Metadata refresher module."""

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


REFRESH_INTERVAL_SECONDS = 3600.0

BACKOFF_SEQUENCE = (60.0, 120.0, 240.0, 600.0)


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class MetadataRefresher:
    """Metadata Refresher."""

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

        self._pending: set[str] = set()

        self._backoff: dict[str, tuple[int, float]] = {}

        self._known: dict[str, bool] | None = None
        self._worker_tasks: list[asyncio.Task] = []
        self._patrol_task: asyncio.Task | None = None

    # ---- lifecycle ----

    def start(self) -> None:
        """Start."""
        if self._worker_tasks:
            return

        asyncio.get_running_loop().create_task(self._cleanup_legacy_rows())
        self._worker_tasks = [
            asyncio.create_task(self._worker()) for _ in range(max(1, self._concurrency))
        ]
        if self._patrol_enabled:
            self._patrol_task = asyncio.create_task(self._patrol_loop())

    async def stop(self) -> None:
        """Stop."""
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
        except Exception:
            logger.warning(
                "failed to clean up the legacy full metadata row (ignored; will retry on next startup)",
                exc_info=True,
            )

    def request(self, providers: Iterable[str], *, force: bool = False) -> None:
        """Request."""
        for name in providers:
            if force:
                self._backoff.pop(name, None)
            if name in self._pending:
                continue
            self._pending.add(name)
            self._queue.put_nowait(name)

    async def request_all(self, *, force: bool = False) -> list[str]:
        """Request all."""
        names = await self._known_names()
        if not names:
            with contextlib.suppress(MetadataCollectError):
                names = await self._service.list_provider_names()
        self.request(names, force=force)
        return sorted(set(names))

    def collecting(self) -> list[str]:
        """Collecting."""
        return sorted(self._pending)

    def observe_snapshot(self, snapshot: dict[str, bool]) -> None:
        """Observe snapshot."""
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
            except Exception:
                logger.warning(
                    "background metadata collection raised an exception (provider=%s)",
                    name,
                    exc_info=True,
                )
            finally:
                self._pending.discard(name)
                self._queue.task_done()

    def _record_failure(self, name: str, exc: MetadataCollectError) -> None:
        """Record failure."""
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

    async def _patrol_loop(self) -> None:

        while True:
            try:
                await self._patrol_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning(
                    "metadata patrol round raised an exception, skipping this round", exc_info=True
                )
            await asyncio.sleep(self._interval)

    async def _patrol_once(self) -> list[str]:
        """Patrol once."""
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

            if (
                collected_at is None
                or (now_dt - _parse_iso(collected_at)).total_seconds() > self._service.ttl
            ):
                due.append(name)
        if due:
            self.request(due)
        return due

    async def _known_names(self) -> list[str]:
        """Known names."""
        rows = await self._store.latest_metadata_entries()
        names = {name for name, _payload, _collected_at in rows} | set(self._known or {})
        return sorted(names)

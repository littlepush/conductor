"""Ingest module."""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from collections.abc import Awaitable, Callable

from podium.ids import now_ts
from podium.store import retry_on_database_locked

logger = logging.getLogger("podium.event_ingest")


_CLOSE = object()


QUEUE_MAX = 4096


BATCH_MAX = 200


DRAIN_TIMEOUT_SECONDS = 5.0


ACK_MIN_INTERVAL = 1.0


class EventIngestor:
    """Event Ingestor."""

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

        self._apply_event = apply_event

        self._close_connection = close_connection

        self._on_persisted = on_persisted
        self._ack_min_interval = ack_min_interval

        self._last_chunk_message_id: str | None = None

        self._open_chunk_ids: list[str] = []

        self._last_ack_time: float | None = None
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=queue_max)
        self._batch_max = batch_max
        self._task: asyncio.Task | None = None

        self._stop_requested = False

        self._failed = asyncio.Event()

    async def put(self, message: dict) -> None:
        """Put."""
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
        """Start."""
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop_and_drain(self) -> None:
        """Stop and drain."""
        if self._task is None:
            return
        try:
            self._queue.put_nowait(_CLOSE)
        except asyncio.QueueFull:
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

    async def _run(self) -> None:
        while True:
            message = await self._queue.get()
            if message is _CLOSE or self._stop_requested:
                return
            batch = [message]
            while len(batch) < self._batch_max and not self._queue.empty():
                nxt = self._queue.get_nowait()
                if nxt is _CLOSE:
                    self._stop_requested = True
                    break
                batch.append(nxt)
            try:
                rows, valid = self._partition(batch)
                # The batch write is one transaction that rolls back completely
                # on error, so a locked-database refusal is retried as a whole
                # before the connection is dropped for a resend (Issue #328).
                # The apply phase below is not retried: its callbacks reach
                # beyond the store and are not safe to re-run.
                inserted = (
                    await retry_on_database_locked(
                        functools.partial(
                            self._store.insert_events_batch,
                            rows,
                            execution_index=self._execution_index,
                        )
                    )
                    if rows
                    else []
                )

                await self._notify_persisted(valid)
                for item, first_seen in zip(valid, inserted, strict=True):
                    await self._apply_event(item, first_seen)
            except asyncio.CancelledError:
                raise
            except BaseException as exc:
                # sqlite_errorname separates SQLITE_BUSY (the busy-handler wait
                # was spent) from SQLITE_BUSY_SNAPSHOT (a stale read snapshot)
                # without reproducing the statement timing (Issue #328)
                sqlite_errorname = getattr(exc, "sqlite_errorname", None)
                suffix = f" (sqlite_errorname={sqlite_errorname})" if sqlite_errorname else ""
                logger.warning(
                    "turn %s: event ingest failed, closing the connection to wait for a resend: %r%s",
                    self._turn_id,
                    exc,
                    suffix,
                )
                self._failed.set()
                await self._close_connection(exc)
                return
            if self._stop_requested and self._queue.empty():
                return

    async def _notify_persisted(self, frames: list[dict]) -> None:
        """Notify persisted."""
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
        """Scan batch."""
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
        """Ack due."""
        if had_closure or self._last_ack_time is None:
            return True
        return (time.monotonic() - self._last_ack_time) >= self._ack_min_interval

    def _partition(self, batch: list[dict]) -> tuple[list[dict], list[dict]]:
        """Partition."""
        rows: list[dict] = []
        valid: list[dict] = []
        for message in batch:
            row = self._event_row(message)
            if row is not None:
                rows.append(row)
                valid.append(message)
        return rows, valid

    def _event_row(self, message: dict) -> dict | None:
        """Event row."""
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

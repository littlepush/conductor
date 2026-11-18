"""queue_manager: the single owner of the queued-task lifecycle (design doc §4).

A queued task is one row in the queued_tasks table — a "publish request waiting
to be published": the row existing = waiting; dequeue and withdrawal are both
row deletions. Responsibilities: enqueue, drain (preferred mark -> head), run
now (preemption), withdraw, and the explicit close-out of a failed dequeue (a
failed turn constructed via store.create_failed_turn, not through the normal
publish path).

Drain triggers: the turn terminal-state hook (simple turns in
TurnManager._finalize, orchestration turns in Engine._finalize_turn, both
taking the session lock via drain_queue), the idle race branch of the publish
entry (publish_or_enqueue calling drain_locked directly inside the lock), and
the startup drain (the server startup sequence, drain_startup_queues).

The preempt preferred mark (preferred_next) is an in-process memory state:
single-value overwrite implements "last click wins"; it is cleared on dequeue
(including the row-deletion scenario of a failure turned into a failed turn)
and on withdrawal; when the row it points at no longer exists, it clears
automatically and falls back to the head.

Usage examples:
    result = await manager.publish_or_enqueue(session_id=..., provider=...,
                                              workdir=..., prompt_blocks=[...])
    if isinstance(result, PublishEnqueued):
        ...  # enqueued while busy: result.queue_id
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Any

from podium.bus import Bus
from podium.conductor.input_protocol import (
    TURN_INPUT_SOURCE_LEGACY_UNKNOWN,
    TURN_INPUT_SOURCE_USER,
    template_declares_original_requirement,
)
from podium.conductor.resume import ResumeUnavailable
from podium.deep_json import loads_deep
from podium.ids import new_queue_id, new_turn_id, now_ts
from podium.serializers import queued_task_to_api
from podium.store import Store
from podium.turn_manager import ServerShuttingDown

if TYPE_CHECKING:
    from podium.conductor.jobs import ActiveTurn
    from podium.turn_manager import TurnManager

logger = logging.getLogger("podium.queue")


class QueueManager:
    """Queued-task management: enqueue / drain / preempt / withdraw / failed-dequeue close-out.

    Constructed the same way as Engine (created by TurnManager with a self
    reference injected) to avoid circular imports; a dequeue publish reuses the
    lock-free kernels of TurnManager (_open_turn_locked /
    _publish_orchestrated_locked), going through exactly the same registration
    and execution chain as a direct publish.
    """

    def __init__(self, store: Store, bus: Bus, manager: TurnManager) -> None:
        self._store = store
        self._bus = bus
        self._manager = manager
        # Preempt preferred mark (session -> queue_id; memory state, lost on restart, then drained by FIFO)
        self._preferred_next: dict[str, str] = {}

    # ---- preferred mark ----

    def preferred_next(self, session_id: str) -> str | None:
        """The session's current preempt-preferred item (None when absent; used by tests and a later API layer merging preferred)."""
        return self._preferred_next.get(session_id)

    def clear_preferred(self, session_id: str) -> None:
        """Clear the session's preferred mark (also cleaned up when the session is cascade-deleted)."""
        self._preferred_next.pop(session_id, None)

    # ---- enqueue ----

    async def enqueue(
        self,
        *,
        session_id: str,
        provider: str | None,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        template_row: dict | None = None,
        auto_choose_enabled: bool = False,
        input_source: str = TURN_INPUT_SOURCE_USER,
    ) -> str:
        """Write one publish request as a queued row (the caller must already hold the session lock); returns queue_id.

        Orchestration tasks freeze the template snapshot via template_row (the
        full name / version / body_json); simple tasks have all three columns
        NULL. Enqueueing immediately broadcasts the queue{enqueue} frame.
        """
        queue_id = new_queue_id()
        await self._store.insert_queued_task(
            queue_id=queue_id,
            session_id=session_id,
            provider=provider,
            agent=agent,
            thought_level=thought_level,
            model=model,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            created_at=now_ts(),
            template_name=template_row["name"] if template_row else None,
            template_json=template_row["body_json"] if template_row else None,
            auto_choose_enabled=auto_choose_enabled,
            input_source=input_source,
        )
        row = await self._store.get_queued_task(queue_id)
        assert row is not None
        item = queued_task_to_api(row)
        item["preferred"] = False
        await self._emit("enqueue", session_id, item=item)
        logger.info("session %s enqueued queued task %s", session_id, queue_id)
        return queue_id

    # ---- drain ----

    async def drain_queue(self, session_id: str) -> bool:
        """The drain entry (external triggers: terminal-state hook / startup drain): take the session lock and drain once.

        When the drain finishes and the session is idle, the lock dictionary
        entry is cleaned up on the way out (D13 prevents unbounded growth; a
        dequeue publish rebuilds the active map, the idle judgment is unaffected).
        """
        async with self._manager.session_lock(session_id):
            result = await self.drain_locked(session_id)
        self._manager._cleanup_lock_if_idle(session_id)
        return result

    async def drain_locked(self, session_id: str) -> bool:
        """The drain inside the session lock (the caller must already hold the lock): do nothing when busy; otherwise dequeue one item and execute it.

        When the session is busy (has an in-flight turn), the queue is left
        untouched — when the caller is the terminal-state hook, the window where
        the in-flight registration has not been removed yet is sealed by the
        caller's ordering (terminal-state write -> release -> hook). Dequeue
        deletes the row and clears the hit preferred mark (a dequeue counts as
        dequeued regardless of publish success); when the publish fails, a
        failed turn is constructed explicitly via create_failed_turn and the
        loop tries the next item (the queue shrinks monotonically, the while
        loop is bounded). Returns True = a queued item was successfully dequeued
        and started executing.

        The shutdown checkpoint at the kernel entry covers every drain path at
        once (the terminal-state hooks, the publish idle-race branch, the run-now
        failure branch): while shutting down no row is deleted and nothing is
        published — the queued rows stay as-is for the next startup drain.
        """
        if self._manager.shutting_down:
            return False
        while True:
            if await self._store.get_active_turn(session_id) is not None:
                return False
            item = await self._take_preferred_or_head(session_id)
            if item is None:
                return False
            queue_id = item["queue_id"]
            await self._store.delete_queued_task(queue_id)
            # Clear the preferred mark on dequeue (including the failure scenario: deletion clears it, independent of publish success)
            if self._preferred_next.get(session_id) == queue_id:
                self._preferred_next.pop(session_id, None)
            turn_id = new_turn_id()
            # Broadcast the dequeue frame first (carrying the turn_id mapping); subscribers then receive the new turn's
            # pending frame (§4.10 frame order: terminal-state frame -> dequeue frame -> pending frame)
            await self._emit("dequeue", session_id, queue_id=queue_id, turn_id=turn_id)
            try:
                await self._publish_dequeued(item, turn_id=turn_id)
            except Exception as exc:
                # The full stack goes into the log (a programming error must not be
                # swallowed into a dequeue_failed with no way to investigate); the
                # failure reason is still written into the failed turn's error_message
                logger.exception("queued task %s failed to publish on dequeue", queue_id)
                await self._finalize_dequeue_failure(
                    item,
                    turn_id=turn_id,
                    reason=str(exc),
                    resume_unavailable=isinstance(exc, ResumeUnavailable),
                )
                continue  # the queue has shrunk, keep going with the next item
            return True

    async def _take_preferred_or_head(self, session_id: str) -> dict[str, Any] | None:
        """Take the row to dequeue this round: the row the preferred mark points at wins, otherwise the head.

        When the row the mark points at no longer exists (a leftover after
        withdrawal / cascade deletion) -> clear the mark automatically and fall
        back to the head.
        """
        preferred = self._preferred_next.get(session_id)
        if preferred is not None:
            item = await self._store.get_queued_task(preferred)
            if item is not None:
                return item
            logger.info(
                "session %s preferred mark points at a row that no longer exists, falling back to the head",
                session_id,
            )
            self._preferred_next.pop(session_id, None)
        return await self._store.get_head_queued_task(session_id)

    async def _publish_dequeued(self, item: dict[str, Any], *, turn_id: str) -> ActiveTurn:
        """Run the normal publish flow with the parameters stored in the queued row (dequeue = row deletion + reusing the lock-free kernel).

        Orchestration tasks use the template snapshot frozen at enqueue time
        (the templates table is not read anymore — a template being deleted or
        revised does not affect already-queued tasks); simple tasks are of the
        same reading as a direct publish (including the bridge sugaring).
        turn_id is pre-generated and passed in by the caller, guaranteeing the
        dequeue frame arrives before the pending frame.
        """
        session_id = item["session_id"]
        prompt_blocks = json.loads(item["prompt_json"])
        input_source = item.get("input_source") or TURN_INPUT_SOURCE_LEGACY_UNKNOWN
        if item["template_name"] is not None:
            template_row = {
                "name": item["template_name"],
                "body_json": item["template_json"],
            }
            return await self._manager._publish_orchestrated_locked(
                session_id=session_id,
                workdir=item["workdir"],
                prompt_blocks=prompt_blocks,
                template_row=template_row,
                default_provider=item["provider"],
                turn_id=turn_id,
                auto_choose_enabled=bool(item["auto_choose_enabled"]),
                input_source=input_source,
            )
        ctx = await self._manager._open_turn_locked(
            session_id=session_id,
            provider=item["provider"],
            workdir=item["workdir"],
            prompt_blocks=prompt_blocks,
            agent=item["agent"],
            thought_level=item["thought_level"],
            model=item["model"],
            single_identity=f"__single__:{item['provider']}",
            turn_id=turn_id,
            input_source=input_source,
        )
        ctx.task = asyncio.get_running_loop().create_task(self._manager._run_turn(ctx))
        return ctx

    async def _finalize_dequeue_failure(
        self, item: dict[str, Any], *, turn_id: str, reason: str, resume_unavailable: bool = False
    ) -> None:
        """The explicit close-out of a failed dequeue publish (§4.7): construct a failed turn without going through the publish path.

        Write the failed turn row (error_code=dequeue_failed) + materialize the
        user message, and broadcast the turn's failed frame — the failure is
        visible in history instead of disappearing silently.
        """
        # Preserve the execution on refusal so later queue items cannot bypass its limit.
        previous = (
            await self._store.get_last_turn(item["session_id"]) if resume_unavailable else None
        )
        previous_template = (
            loads_deep(previous["template_json"])
            if previous is not None and previous.get("template_json")
            else None
        )
        await self._store.create_failed_turn(
            turn_id=turn_id,
            session_id=item["session_id"],
            provider=item["provider"],
            agent=item["agent"],
            thought_level=item["thought_level"],
            model=item["model"],
            workdir=item["workdir"],
            prompt_blocks=json.loads(item["prompt_json"]),
            error_code="resume_unavailable" if resume_unavailable else "dequeue_failed",
            error_message=reason,
            created_at=now_ts(),
            auto_choose_enabled=bool(item["auto_choose_enabled"]),
            template_name=previous["template_name"] if previous else None,
            template_json=previous["template_json"] if previous else None,
            resumed_from=previous["turn_id"] if previous else None,
            input_source=item.get("input_source") or TURN_INPUT_SOURCE_LEGACY_UNKNOWN,
            original_requirement_turn_id=(
                self._manager.original_requirement_turn_id(
                    previous=previous,
                    template_name=str(item["template_name"]),
                    turn_id=turn_id,
                )
                if item["template_name"] is not None
                else None
            ),
            create_original_requirement_artifact=(
                previous_template is None
                or not template_declares_original_requirement(previous_template)
            ),
        )
        row = await self._store.get_turn(turn_id)
        if row is not None:
            from podium.serializers import turn_to_api

            self._bus.publish(
                session_id=item["session_id"],
                turn_id=turn_id,
                frame={"frame": "turn", "turn_id": turn_id, "turn": turn_to_api(row)},
            )

    # ---- run now (preemption, §4.5) ----

    async def run_now(self, session_id: str, queue_id: str) -> dict[str, Any]:
        """Run one queued task right now.

        Idle: delete the row + publish immediately, returning {"status": "pending", "turn_id"};
        busy (the common case): set the preferred mark inside the lock (last
        click wins = overwrite, repeated clicks = idempotent) -> outside the
        lock, trigger the existing cancel flow on the current turn; after the
        current turn reaches its terminal state, the terminal-state hook dequeues
        the item per the mark first, returning {"status": "preempting", "preempting_turn_id"}.
        The queued row is kept until the actual dequeue and can still be withdrawn
        meanwhile. Not found / not belonging to the session returns
        {"status": "not_found"} (the API layer turns it into 404).

        The shutdown checkpoint at the entry rejects the call with
        ServerShuttingDown: the idle branch deletes the row and publishes (must
        not run while shutting down), and the busy branch is rejected uniformly.
        """
        if self._manager.shutting_down:
            raise ServerShuttingDown()
        async with self._manager.session_lock(session_id):
            item = await self._store.get_queued_task(queue_id)
            if item is None or item["session_id"] != session_id:
                return {"status": "not_found"}
            active = await self._store.get_active_turn(session_id)
            if active is None:
                # Shutdown re-check: the entry check above and this point are separated by
                # awaits (taking the lock, reading the row) — the marker may be set in between.
                # Deleting the row + publishing must be abandoned (the row stays, same semantics
                # as the entry interception)
                if self._manager.shutting_down:
                    raise ServerShuttingDown()
                # Idle: publish on dequeue (same semantics as drain; clear the mark pointing at this item before dequeuing)
                if self._preferred_next.get(session_id) == queue_id:
                    self._preferred_next.pop(session_id, None)
                await self._store.delete_queued_task(queue_id)
                turn_id = new_turn_id()
                await self._emit("dequeue", session_id, queue_id=queue_id, turn_id=turn_id)
                try:
                    ctx = await self._publish_dequeued(item, turn_id=turn_id)
                except Exception as exc:
                    # Publish failed: the turn has already been explicitly closed as
                    # dequeue_failed and the queue may have been advanced by the
                    # drain — report the failed shape faithfully instead of a
                    # misleading pending
                    logger.exception("queued task %s failed to run now", queue_id)
                    await self._finalize_dequeue_failure(
                        item,
                        turn_id=turn_id,
                        reason=str(exc),
                        resume_unavailable=isinstance(exc, ResumeUnavailable),
                    )
                    await self.drain_locked(session_id)
                    return {"status": "failed", "queue_id": queue_id, "turn_id": turn_id}
                return {"status": "pending", "queue_id": queue_id, "turn_id": ctx.turn_id}
            # Busy: set the preempt preferred mark (set inside the lock; overwrite = last click wins, repeated sets = idempotent)
            self._preferred_next[session_id] = queue_id
            preempting_turn_id = active["turn_id"]
            await self._emit("prefer", session_id, queue_id=queue_id)
        # The cancel action runs outside the lock (the cancel path does not take the session lock); when the current
        # turn happens to end naturally, the active map has already been removed and cancel takes the "none"
        # branch, which is harmless (§4.5 race tolerance)
        ctx = self._manager.active_turn_by_id(preempting_turn_id)
        if ctx is not None:
            await self._manager.cancel(ctx)
        return {
            "status": "preempting",
            "queue_id": queue_id,
            "preempting_turn_id": preempting_turn_id,
        }

    # ---- withdraw (§4.6) ----

    async def withdraw(self, session_id: str, queue_id: str) -> bool:
        """Withdraw one queued task: delete the row inside the lock; when the preferred item is hit, clear the mark at the same time.

        Returns False = the row does not exist or does not belong to the session (already dequeued / not found, the API layer turns it into 404).
        A queued row never produced a turn / message; after the withdrawal, no record remains in history.
        """
        async with self._manager.session_lock(session_id):
            item = await self._store.get_queued_task(queue_id)
            if item is None or item["session_id"] != session_id:
                return False
            deleted = await self._store.delete_queued_task(queue_id)
            if not deleted:  # pragma: no cover — existence already validated, race fallback
                return False
            if self._preferred_next.get(session_id) == queue_id:
                self._preferred_next.pop(session_id, None)
            await self._emit("withdraw", session_id, queue_id=queue_id)
            return True

    # ---- frame broadcast ----

    async def _emit(self, action: str, session_id: str, **extra: Any) -> None:
        """The queue frame broadcast (session scope: without turn_id it only fans out to session subscribers)."""
        frame: dict[str, Any] = {
            "frame": "queue",
            "session_id": session_id,
            "action": action,
            "queued_count": await self._store.count_queued_tasks(session_id),
        }
        frame.update(extra)
        self._bus.publish(session_id=session_id, turn_id=None, frame=frame)

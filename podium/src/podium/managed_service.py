"""Execution adapter for private managed operations."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from podium.api.turns import submit_human_input_value
from podium.ids import now_ts
from podium.managed_store import TERMINAL_STATES, ManagedConflict, ManagedStore, request_hash
from podium.metadata_service import MetadataCollectError
from podium.postgres_store import runtime_owner_scope
from podium.provider_auth import (
    ManagedProviderAuth,
    ProviderAuthError,
    ProviderAuthPreparation,
)
from podium.provider_checkpoint import ProviderCheckpointManager, ProviderStateError

logger = logging.getLogger("podium.managed")

BOOT_RECOVERY_INTERVAL_SECONDS = 1.0
_DATA_ROOT = Path("/data")


class ManagedWorkdirError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _prepare_managed_workdir(body: dict[str, Any], *, data_root: Path = _DATA_ROOT) -> str:
    """Create a private workdir or validate a shared workdir on managed storage."""

    kind = body.get("workspace_kind")
    raw_workdir = body.get("workdir")
    site_session_id = body.get("site_session_id")
    if kind not in {"private", "shared"} or not isinstance(raw_workdir, str):
        raise ManagedWorkdirError("workdir_invalid", "managed workdir declaration is invalid")
    if not isinstance(site_session_id, str):
        raise ManagedWorkdirError("workdir_invalid", "managed session identity is invalid")

    try:
        resolved_root = data_root.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ManagedWorkdirError("workdir_unavailable", "managed storage is unavailable") from exc
    if not resolved_root.is_dir():
        raise ManagedWorkdirError("workdir_unavailable", "managed storage is unavailable")

    requested = Path(raw_workdir)
    if kind == "private":
        expected = data_root / "sessions" / site_session_id / "workspace"
        if requested != expected:
            raise ManagedWorkdirError(
                "workdir_invalid", "private workdir does not match the managed session"
            )
        private_directories = (
            (data_root / "sessions", resolved_root / "sessions"),
            (
                data_root / "sessions" / site_session_id,
                resolved_root / "sessions" / site_session_id,
            ),
            (expected, resolved_root / "sessions" / site_session_id / "workspace"),
        )
        for directory, resolved_expected in private_directories:
            try:
                directory.mkdir(mode=0o700, exist_ok=True)
                resolved = directory.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise ManagedWorkdirError(
                    "workdir_unavailable", "private workdir could not be created"
                ) from exc
            if not resolved.is_dir() or resolved != resolved_expected:
                raise ManagedWorkdirError(
                    "workdir_invalid", "private workdir must not contain symbolic links"
                )
        return str(resolved_expected)

    try:
        resolved = requested.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ManagedWorkdirError(
            "workdir_unavailable", "shared workdir must be an existing directory"
        ) from exc
    if not resolved.is_dir():
        raise ManagedWorkdirError(
            "workdir_unavailable", "shared workdir must be an existing directory"
        )
    if resolved == resolved_root or resolved_root not in resolved.parents:
        raise ManagedWorkdirError(
            "workdir_invalid", "shared workdir resolves outside managed storage"
        )
    return str(resolved)


class ManagedService:
    """Connect durable managed admission to the existing turn executor."""

    def __init__(
        self,
        app,
        managed_store: ManagedStore,
        provider_state: ProviderCheckpointManager | None = None,
        provider_auth: ManagedProviderAuth | None = None,
    ) -> None:
        self.app = app
        self.store = managed_store
        self.provider_state = provider_state
        self.provider_auth = provider_auth
        self._tasks: dict[str, asyncio.Task] = {}
        self._operation_locks: dict[str, asyncio.Lock] = {}
        self._recovery_task: asyncio.Task | None = None

    async def recover(self) -> None:
        await self.store.recover_boot()
        self._recovery_task = asyncio.create_task(self._recover_confirmed_boots())

    async def _recover_confirmed_boots(self) -> None:
        while True:
            await asyncio.sleep(BOOT_RECOVERY_INTERVAL_SECONDS)
            try:
                await self.store.recover_boot()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("managed boot recovery check failed")

    async def close(self) -> None:
        if self._recovery_task is not None:
            self._recovery_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._recovery_task
        if self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        await self.store.close()

    async def put(
        self,
        operation_id: str,
        body: dict[str, Any],
        owner_epoch: int,
    ) -> tuple[dict[str, Any], bool]:
        row, created = await self.store.admit(operation_id, body, request_hash(body), owner_epoch)
        if row["state"] == "accepted" and not row["ever_spawned"]:
            self._schedule(operation_id, body, owner_epoch)
        elif (
            self.provider_state is not None
            and row["state"] == "checkpointing"
            and row.get("processes_reaped")
            and row.get("pending_result") is not None
        ):
            self._schedule_checkpoint(operation_id, owner_epoch)
        return row, created

    def _schedule(self, operation_id: str, body: dict[str, Any], owner_epoch: int) -> None:
        current = self._tasks.get(operation_id)
        if current is not None and not current.done():
            return
        task = asyncio.create_task(self._launch(operation_id, body, owner_epoch))
        self._tasks[operation_id] = task
        task.add_done_callback(lambda _task: self._task_done(operation_id))

    def _schedule_checkpoint(self, operation_id: str, owner_epoch: int) -> None:
        current = self._tasks.get(operation_id)
        if current is not None and not current.done():
            return
        task = asyncio.create_task(self._checkpoint_only(operation_id, owner_epoch))
        self._tasks[operation_id] = task
        task.add_done_callback(lambda _task: self._task_done(operation_id))

    def _operation_lock(self, operation_id: str) -> asyncio.Lock:
        return self._operation_locks.setdefault(operation_id, asyncio.Lock())

    def _task_done(self, operation_id: str) -> None:
        self._tasks.pop(operation_id, None)
        lock = self._operation_locks.get(operation_id)
        if lock is not None and not lock.locked():
            self._operation_locks.pop(operation_id, None)

    async def _local_session(self, body: dict[str, Any], session_id: str) -> str:
        from podium.appkeys import KEY_STORE

        local_store = self.app[KEY_STORE]
        if await local_store.get_session(session_id) is None:
            await local_store.insert_session(
                session_id=session_id,
                title=body["text"][:50],
                default_provider=body["provider"],
                default_workdir=body["workdir"],
                default_model=body["model"],
                created_at=now_ts(),
            )
        return session_id

    async def _agent_validation_error(
        self,
        body: dict[str, Any],
        auth: ProviderAuthPreparation | None = None,
        spawn_env: dict[str, str] | None = None,
    ) -> tuple[str, str] | None:
        agent = body.get("agent")
        if agent is None:
            return None
        from podium.appkeys import KEY_METADATA

        try:
            if auth is None:
                result = await self.app[KEY_METADATA].collect(body["provider"])
            else:
                isolated_env = auth.subprocess_environment(os.environ)
                isolated_env.update(spawn_env or {})
                result = await self.app[KEY_METADATA].collect_isolated(
                    body["provider"],
                    env=isolated_env,
                )
        except MetadataCollectError as exc:
            return "agent_metadata_unavailable", exc.message
        entry = result.envelope
        agents = entry.get("agents") if isinstance(entry, dict) else None
        if (
            not isinstance(entry, dict)
            or entry.get("ok") is not True
            or not isinstance(agents, list)
        ):
            return "agent_metadata_unavailable", "provider agent metadata is unavailable"
        found = any(
            isinstance(candidate, dict)
            and candidate.get("id") == agent
            and candidate.get("kind") == "primary"
            for candidate in agents
        )
        if found:
            return None
        return (
            "agent_not_found",
            f"agent is not an available primary agent of provider {body['provider']}",
        )

    async def _launch(self, operation_id: str, body: dict[str, Any], owner_epoch: int) -> None:
        site_session_id = body.get("site_session_id")
        if site_session_id is None:
            row = await self.store.get(operation_id)
            if row is None or row.get("site_session_id") is None:
                raise ManagedConflict("not_found", "managed session identity is missing")
            site_session_id = row["site_session_id"]
        with runtime_owner_scope(site_session_id, owner_epoch):
            await self._launch_owned(operation_id, body, owner_epoch)

    async def _launch_owned(
        self, operation_id: str, body: dict[str, Any], owner_epoch: int
    ) -> None:
        """Launch one operation while its owner identity is attached to Store writes."""

        from podium.appkeys import KEY_STORE, KEY_TURN_MANAGER

        try:
            row = await self.store.get(operation_id)
            if row is None or not row.get("session_id") or not row.get("turn_id"):
                raise ManagedConflict("not_found", "managed execution identity is missing")
            deadline = datetime.fromisoformat(body["deadline_at"].replace("Z", "+00:00"))
            if deadline <= datetime.now(UTC):
                await self.cancel(operation_id, "deadline_exceeded")
                return
            if "workspace_kind" in body:
                body = {**body, "workdir": _prepare_managed_workdir(body)}
            spawn_env: dict[str, str] = {}
            auth_preparation: ProviderAuthPreparation | None = None
            if self.provider_state is not None:
                await self.store.set_phase(operation_id, owner_epoch, "restoring")
                reference = await self.store.checkpoint_reference(operation_id, owner_epoch)
                restored = await self.provider_state.restore(
                    str(row["site_session_id"]),
                    body["provider_home"],
                    reference,
                )
                await self.store.restore_checkpoint_bindings(
                    operation_id,
                    owner_epoch,
                    generation=restored.generation,
                    manifest_sha256=reference.manifest_sha256,
                    bindings=restored.bindings,
                )
                spawn_env = self.provider_state.environment(str(row["site_session_id"]))
            if self.provider_auth is not None:
                auth_preparation = self.provider_auth.prepare(
                    provider_home=Path(body["provider_home"]),
                    workdir=Path(body["workdir"]),
                    provider=body["provider"],
                    model=body["model"],
                    llm=body.get("llm") if isinstance(body.get("llm"), dict) else {},
                )
                spawn_env.update(auth_preparation.environment)
            agent_error = await self._agent_validation_error(body, auth_preparation, spawn_env)
            if agent_error is not None:
                code, message = agent_error
                await self.store.update_operation(
                    operation_id,
                    row["owner_epoch"],
                    state="failed",
                    processes_reaped=True,
                    error_code=code,
                    error_message=message,
                )
                return
            if deadline <= datetime.now(UTC):
                await self.cancel(operation_id, "deadline_exceeded")
                return
            session_id = await self._local_session(body, row["session_id"])
            manager = self.app[KEY_TURN_MANAGER]
            local_store = self.app[KEY_STORE]
            if await local_store.get_turn(row["turn_id"]) is not None:
                await local_store.delete_unstarted_turn(row["turn_id"])
            ctx = await manager.open_turn(
                session_id=session_id,
                provider=body["provider"],
                workdir=body["workdir"],
                prompt_blocks=[{"type": "text", "text": body["text"]}],
                agent=body.get("agent"),
                thought_level=body.get("thought_level"),
                model=(
                    auth_preparation.runtime_model
                    if auth_preparation is not None
                    else body["model"]
                ),
                turn_id=row["turn_id"],
            )
            ctx.spawn_env = spawn_env
            if auth_preparation is not None:
                ctx.removed_environment = auth_preparation.removed_environment
            async with self._operation_lock(operation_id):
                if deadline <= datetime.now(UTC):
                    await self.store.cancel(operation_id, "deadline_exceeded")
                    await manager.cancel_unstarted_turn(ctx)
                    return
                try:
                    marked = await self.store.mark_spawned(operation_id, owner_epoch)
                except ManagedConflict as exc:
                    await manager.cancel_unstarted_turn(ctx)
                    if exc.code == "operation_cancelled":
                        await self.sync(operation_id)
                        return
                    raise
                if marked["state"] == "cancelled":
                    await manager.cancel_unstarted_turn(ctx)
                    return
                task = manager.start_turn(ctx)
            while not task.done():
                await self.sync(operation_id)
                remaining = (deadline - datetime.now(UTC)).total_seconds()
                if remaining <= 0:
                    await self.cancel(operation_id, "deadline_exceeded")
                    break
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(asyncio.shield(task), timeout=min(remaining, 0.1))
            await task
            staged = await self.sync(operation_id, processes_reaped=True)
            if (
                staged is not None
                and staged.get("state") == "checkpointing"
                and self.provider_state is not None
            ):
                await self._checkpoint_only(operation_id, owner_epoch)
        except ManagedWorkdirError as exc:
            logger.warning("managed operation %s workdir failed: %s", operation_id, exc)
            with contextlib.suppress(ManagedConflict):
                await self.store.update_operation(
                    operation_id,
                    owner_epoch,
                    state="failed",
                    processes_reaped=True,
                    error_code=exc.code,
                    error_message=str(exc),
                )
        except ProviderAuthError as exc:
            logger.warning(
                "managed operation %s provider authentication failed: %s", operation_id, exc
            )
            with contextlib.suppress(ManagedConflict):
                await self.store.update_operation(
                    operation_id,
                    owner_epoch,
                    state="failed",
                    processes_reaped=True,
                    error_code=exc.code,
                    error_message=str(exc),
                )
        except ProviderStateError as exc:
            logger.warning("managed operation %s provider state failed: %s", operation_id, exc)
            with contextlib.suppress(ManagedConflict):
                await self.store.update_operation(
                    operation_id,
                    owner_epoch,
                    state="incomplete",
                    processes_reaped=True,
                    error_code=exc.code,
                    error_message=str(exc),
                )
        except ManagedConflict as exc:
            if exc.code == "session_state_unavailable":
                with contextlib.suppress(ManagedConflict):
                    await self.store.update_operation(
                        operation_id,
                        owner_epoch,
                        state="incomplete",
                        processes_reaped=True,
                        error_code=exc.code,
                        error_message=str(exc),
                    )
            else:
                logger.info(
                    "managed operation %s stopped because its ownership changed", operation_id
                )
        except Exception as exc:
            logger.exception("managed operation %s failed before completion", operation_id)
            with contextlib.suppress(ManagedConflict):
                current = await self.store.get(operation_id)
                if current is not None and current.get("ever_spawned"):
                    await self.store.update_operation(
                        operation_id,
                        owner_epoch,
                        state="running",
                        processes_reaped=False,
                        error_code="provider_process_cleanup_failed",
                        error_message=str(exc),
                    )
                else:
                    await self.store.update_operation(
                        operation_id,
                        owner_epoch,
                        state="incomplete",
                        processes_reaped=True,
                        error_code="managed_launch_failed",
                        error_message=str(exc),
                    )

    async def _checkpoint_only(self, operation_id: str, owner_epoch: int) -> None:
        """Save local provider state without running the agent again."""

        if self.provider_state is None:
            return
        from podium.appkeys import KEY_STORE

        row = await self.store.get(operation_id)
        if (
            row is None
            or row.get("state") != "checkpointing"
            or not row.get("processes_reaped")
            or row.get("pending_result") is None
        ):
            return
        try:
            reference = await self.store.checkpoint_reference(operation_id, owner_epoch)
            bindings = await self.app[KEY_STORE].list_bindings(row["session_id"])
            artifact = await self.provider_state.save(
                site_session_id=str(row["site_session_id"]),
                task_id=operation_id,
                owner_epoch=owner_epoch,
                base_image_id=reference.base_image_id,
                provider_versions=reference.provider_versions,
                bindings=bindings,
            )
            with runtime_owner_scope(str(row["site_session_id"]), owner_epoch):
                await self.store.commit_checkpoint(
                    operation_id,
                    owner_epoch,
                    generation=artifact.generation,
                    manifest_sha256=artifact.manifest_sha256,
                    bindings=artifact.bindings,
                )
        except ProviderStateError as exc:
            await self.store.mark_checkpoint_failed(operation_id, owner_epoch, str(exc))
        except ManagedConflict as exc:
            if exc.code == "session_state_unavailable":
                with contextlib.suppress(ManagedConflict):
                    await self.store.mark_checkpoint_failed(operation_id, owner_epoch, str(exc))
            else:
                logger.info(
                    "managed operation %s checkpoint stopped because its ownership changed",
                    operation_id,
                )
        except Exception as exc:
            logger.exception("managed operation %s checkpoint failed", operation_id)
            with contextlib.suppress(ManagedConflict):
                await self.store.mark_checkpoint_failed(operation_id, owner_epoch, str(exc))

    async def sync(
        self, operation_id: str, *, processes_reaped: bool = False
    ) -> dict[str, Any] | None:
        """Copy the current local execution state into the shared operation row."""
        row = await self.store.get(operation_id)
        if row is None or row["state"] in TERMINAL_STATES or not row.get("turn_id"):
            return row
        with runtime_owner_scope(row["site_session_id"], row["owner_epoch"]):
            return await self._sync_owned(operation_id, row, processes_reaped=processes_reaped)

    async def _sync_owned(
        self, operation_id: str, row: dict[str, Any], *, processes_reaped: bool
    ) -> dict[str, Any] | None:
        """Read local execution state under its current managed owner."""

        from podium.appkeys import KEY_STORE

        if row["state"] == "checkpointing" and row.get("pending_result") is not None:
            if processes_reaped and not row.get("processes_reaped"):
                return await self.store.mark_checkpoint_processes_reaped(
                    operation_id,
                    row["owner_epoch"],
                )
            return row
        local_store = self.app[KEY_STORE]
        turn = await local_store.get_turn(row["turn_id"])
        if turn is None:
            return row
        waiting = await local_store.get_waiting_human_job(row["turn_id"])
        if waiting is not None:
            payload = json.loads(waiting["waiting_request_json"] or "{}")
            revision = (
                waiting.get("waiting_revision") or row.get("waiting_revision") or str(uuid4())
            )
            return await self.store.update_operation(
                operation_id,
                row["owner_epoch"],
                state="waiting_input",
                processes_reaped=False,
                waiting_revision=str(revision),
                waiting=payload,
            )
        status = turn["status"]
        if status in ("pending", "running"):
            return await self.store.update_operation(
                operation_id,
                row["owner_epoch"],
                state="running",
                processes_reaped=False,
            )
        state_map = {
            "completed": "completed",
            "cancelled": "cancelled",
            "incomplete": "incomplete",
            "failed": "failed",
            "error": "failed",
        }
        if not processes_reaped:
            return await self.store.get(operation_id)
        return await self.store.stage_result(
            operation_id,
            row["owner_epoch"],
            state=state_map.get(status, "failed"),
            response=turn.get("response_text"),
            error_code=(
                "deadline_exceeded"
                if status == "cancelled" and row.get("cancel_reason") == "deadline_exceeded"
                else turn.get("error_code")
            ),
            error_message=turn.get("error_message"),
            finished_at=turn.get("finished_at"),
        )

    async def get(self, operation_id: str) -> dict[str, Any] | None:
        """Read a shared operation without changing execution state."""
        return await self.store.get(operation_id)

    async def cancel(self, operation_id: str, reason: str) -> dict[str, Any]:
        from podium.appkeys import KEY_TURN_MANAGER

        async with self._operation_lock(operation_id):
            row, changed = await self.store.cancel(operation_id, reason)
            if changed and row.get("turn_id") and row["state"] not in TERMINAL_STATES:
                with runtime_owner_scope(row["site_session_id"], row["owner_epoch"]):
                    manager = self.app[KEY_TURN_MANAGER]
                    ctx = manager.active_turn_by_id(row["turn_id"])
                    if ctx is not None:
                        await manager.cancel(ctx)
                        synced = await self.sync(operation_id, processes_reaped=True)
                        if synced is not None:
                            row = synced
        return row

    async def answer(
        self,
        operation_id: str,
        answer_id: str,
        waiting_revision: str,
        answer: dict[str, Any],
        owner_epoch: int,
    ) -> dict[str, Any]:
        from podium.appkeys import KEY_STORE

        row = await self.sync(operation_id)
        if row is None:
            raise ManagedConflict("not_found", "operation not found")
        answer_result, delivery_token = await self.store.accept_answer(
            operation_id, answer_id, waiting_revision, answer, owner_epoch
        )
        if answer_result.get("accepted") is False:
            raise ManagedConflict(
                answer_result.get("code") or "answer_rejected",
                answer_result.get("message") or "the answer was rejected",
            )
        if delivery_token is None:
            current = await self.store.get(operation_id)
            assert current is not None
            return current
        delivery_finished = False
        try:
            with runtime_owner_scope(row["site_session_id"], owner_epoch):
                local_store = self.app[KEY_STORE]
                if await local_store.has_managed_answer_receipt(row["turn_id"], answer_id):
                    await self.store.finish_answer(
                        answer_id,
                        owner_epoch=owner_epoch,
                        delivery_token=delivery_token,
                        accepted=True,
                    )
                    delivery_finished = True
                    current = await self.sync(operation_id)
                    assert current is not None
                    return current
                waiting = await local_store.get_waiting_human_job(row["turn_id"])
                if waiting is None or waiting.get("waiting_revision") != waiting_revision:
                    await self.store.finish_answer(
                        answer_id,
                        owner_epoch=owner_epoch,
                        delivery_token=delivery_token,
                        accepted=False,
                        code="not_waiting",
                        message="the local turn is no longer waiting",
                    )
                    delivery_finished = True
                    raise ManagedConflict("not_waiting", "the local turn is no longer waiting")
                result = await submit_human_input_value(
                    self.app,
                    row["session_id"],
                    row["turn_id"],
                    answer,
                    managed_answer_id=answer_id,
                )
            if result.status >= 400:
                code = result.payload.get("error", {}).get("code", "answer_rejected")
                message = result.payload.get("error", {}).get("message", code)
                await self.store.finish_answer(
                    answer_id,
                    owner_epoch=owner_epoch,
                    delivery_token=delivery_token,
                    accepted=False,
                    code=code,
                    message=message,
                )
                delivery_finished = True
                raise ManagedConflict(code, message)
            await self.store.finish_answer(
                answer_id, owner_epoch=owner_epoch, delivery_token=delivery_token, accepted=True
            )
            delivery_finished = True
            await self.sync(operation_id)
        finally:
            if not delivery_finished:
                with contextlib.suppress(Exception):
                    await self.store.release_answer(
                        answer_id,
                        owner_epoch=owner_epoch,
                        delivery_token=delivery_token,
                    )
        current = await self.store.get(operation_id)
        assert current is not None
        return current

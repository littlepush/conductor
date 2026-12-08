from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from aiohttp import web

from podium.api.turns import HumanInputResult
from podium.appkeys import KEY_METADATA, KEY_STORE, KEY_TURN_MANAGER
from podium.managed_service import (
    ManagedService,
    ManagedWorkdirError,
    _prepare_managed_workdir,
)
from podium.managed_store import ManagedConflict
from podium.metadata_service import CollectResult, MetadataCollectError
from podium.provider_auth import ProviderAuthError, ProviderAuthPreparation
from podium.provider_checkpoint import (
    CheckpointArtifact,
    CheckpointReference,
    ProviderStateError,
    RestoreResult,
)


@dataclass
class FakeContext:
    turn_id: str
    session_id: str
    task: asyncio.Task | None = None
    stop_requested: bool = False
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)

    def request_stop(self, _cause=None) -> None:
        self.stop_requested = True
        self.stop_event.set()


class FakeLocalStore:
    def __init__(self) -> None:
        self.sessions: set[str] = set()
        self.turns: dict[str, dict] = {}
        self.waiting: dict | None = None
        self.waiting_calls = 0
        self.block_waiting_call: int | None = None
        self.waiting_blocked = asyncio.Event()
        self.release_waiting = asyncio.Event()
        self.managed_answer_receipts: set[str] = set()

    async def get_session(self, session_id):
        return {"session_id": session_id} if session_id in self.sessions else None

    async def insert_session(self, *, session_id, **_values):
        self.sessions.add(session_id)

    async def get_turn(self, turn_id):
        return self.turns.get(turn_id)

    async def delete_unstarted_turn(self, turn_id):
        self.turns.pop(turn_id, None)
        return True

    async def get_waiting_human_job(self, _turn_id):
        self.waiting_calls += 1
        if self.waiting_calls == self.block_waiting_call:
            self.waiting_blocked.set()
            await self.release_waiting.wait()
        return self.waiting

    async def has_managed_answer_receipt(self, _turn_id, answer_id):
        return answer_id in self.managed_answer_receipts

    async def list_bindings(self, _session_id):
        return [
            {
                "provider": "fake",
                "conversation": "main",
                "agent_session_id": "native-session",
            }
        ]


class FakeManager:
    def __init__(self, local_store: FakeLocalStore) -> None:
        self.local_store = local_store
        self.context: FakeContext | None = None
        self.spawned = False
        self.start_calls = 0

    async def open_turn(self, *, session_id, turn_id, **_values):
        self.local_store.turns[turn_id] = {"turn_id": turn_id, "status": "pending"}
        self.context = FakeContext(turn_id=turn_id, session_id=session_id)
        return self.context

    def start_turn(self, ctx: FakeContext):
        self.start_calls += 1

        async def run():
            if ctx.stop_requested:
                self.local_store.turns[ctx.turn_id]["status"] = "cancelled"
                return
            self.spawned = True
            self.local_store.turns[ctx.turn_id]["status"] = "running"
            await ctx.stop_event.wait()
            self.local_store.turns[ctx.turn_id]["status"] = "cancelled"

        ctx.task = asyncio.create_task(run())
        return ctx.task

    async def cancel_unstarted_turn(self, ctx: FakeContext):
        ctx.request_stop("cancel")
        self.local_store.turns[ctx.turn_id]["status"] = "cancelled"

    def active_turn_by_id(self, turn_id):
        return self.context if self.context and self.context.turn_id == turn_id else None

    async def cancel(self, ctx):
        ctx.request_stop("cancel")
        if ctx.task is not None:
            await ctx.task
        return "none"


class FakeManagedStore:
    def __init__(self, *, deadline_at: str) -> None:
        self.row = {
            "operation_id": str(uuid4()),
            "site_session_id": str(uuid4()),
            "session_id": "cs_managed_test",
            "turn_id": "tn_managed_test",
            "owner_epoch": 2,
            "state": "accepted",
            "ever_spawned": False,
            "processes_reaped": False,
            "deadline_at": deadline_at,
            "cancel_reason": None,
        }
        self.mark_hook = None
        self.expire_on_mark = False
        self.cancel_reasons: list[str] = []
        self.answer_results = [({"accepted": None}, "delivery-1")]
        self.finished_answers: list[tuple[str, bool]] = []
        self.released_answers: list[tuple[str, str]] = []
        self.finish_errors: list[BaseException] = []
        self.recovery_calls = 0
        self.restored_bindings: tuple[dict[str, str], ...] | None = None
        self.committed_generation: str | None = None

    async def get(self, _operation_id):
        return dict(self.row)

    async def mark_spawned(self, _operation_id, _owner_epoch):
        if self.mark_hook is not None:
            await self.mark_hook()
        if self.expire_on_mark:
            self.row.update(
                state="cancelled",
                processes_reaped=True,
                cancel_reason="deadline_exceeded",
                error_code="deadline_exceeded",
            )
            return dict(self.row)
        if self.row["state"] == "cancelled":
            raise ManagedConflict("operation_cancelled", "operation was cancelled")
        self.row.update(state="running", ever_spawned=True)
        return dict(self.row)

    async def update_operation(self, _operation_id, _owner_epoch, **values):
        self.row.update(values)
        return dict(self.row)

    async def set_phase(self, _operation_id, _owner_epoch, phase):
        self.row["phase"] = phase
        return dict(self.row)

    async def checkpoint_reference(self, _operation_id, _owner_epoch):
        return CheckpointReference(
            generation=None,
            manifest_sha256=None,
            bindings=(),
            base_image_id=str(uuid4()),
            provider_versions={"fake": "1.0"},
            has_prior_execution=False,
        )

    async def restore_checkpoint_bindings(
        self, _operation_id, _owner_epoch, *, bindings, **_values
    ):
        self.restored_bindings = bindings

    async def commit_checkpoint(
        self, _operation_id, _owner_epoch, *, generation, bindings, **_values
    ):
        pending = self.row["pending_result"]
        self.committed_generation = generation
        self.row.update(
            state=pending["state"],
            phase=None,
            checkpoint_generation=generation,
            pending_result=None,
            response=pending.get("response"),
            error_code=(pending.get("error") or {}).get("code"),
            error_message=(pending.get("error") or {}).get("message"),
        )
        return dict(self.row)

    async def mark_checkpoint_failed(self, _operation_id, _owner_epoch, message):
        self.row.update(
            state="checkpointing",
            phase="checkpointing",
            error_code="provider_state_checkpoint_failed",
            error_message=message,
        )
        return dict(self.row)

    async def mark_checkpoint_processes_reaped(self, _operation_id, _owner_epoch):
        self.row["processes_reaped"] = True
        return dict(self.row)

    async def stage_result(self, _operation_id, _owner_epoch, **values):
        self.row.update(
            state="checkpointing",
            processes_reaped=True,
            pending_result={
                "state": values["state"],
                "response": values.get("response"),
                "error": (
                    {
                        "code": values.get("error_code"),
                        "message": values.get("error_message"),
                    }
                    if values.get("error_code") is not None
                    or values.get("error_message") is not None
                    else None
                ),
                "finished_at": values.get("finished_at"),
            },
        )
        return dict(self.row)

    async def cancel(self, _operation_id, reason):
        self.cancel_reasons.append(reason)
        changed = self.row["state"] not in ("cancelled", "completed", "failed", "incomplete")
        if changed:
            self.row["cancel_reason"] = self.row["cancel_reason"] or reason
            if not self.row["ever_spawned"]:
                self.row.update(state="cancelled", processes_reaped=True)
        return dict(self.row), changed

    async def accept_answer(self, *_args):
        if self.answer_results:
            return self.answer_results.pop(0)
        return {"accepted": None}, None

    async def finish_answer(self, answer_id, *, accepted, **_values):
        if self.finish_errors:
            raise self.finish_errors.pop(0)
        self.finished_answers.append((answer_id, accepted))

    async def release_answer(self, answer_id, *, delivery_token, **_values):
        self.released_answers.append((answer_id, delivery_token))

    async def recover_boot(self):
        self.recovery_calls += 1
        return 0

    async def close(self):
        return None


def task_body(deadline_at: str) -> dict:
    return {
        "text": "run",
        "provider": "fake",
        "model": "test",
        "agent": None,
        "thought_level": None,
        "workdir": "/workspace",
        "provider_home": "/runtime/provider-home",
        "deadline_at": deadline_at,
    }


def test_private_managed_workdir_is_created(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    session_id = str(uuid4())
    workdir = data_root / "sessions" / session_id / "workspace"

    prepared = _prepare_managed_workdir(
        {
            "site_session_id": session_id,
            "workspace_kind": "private",
            "workdir": str(workdir),
        },
        data_root=data_root,
    )

    assert prepared == str(workdir)
    assert workdir.is_dir()


def test_private_managed_workdir_does_not_follow_symbolic_links(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    sessions = data_root / "sessions"
    sessions.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    session_id = str(uuid4())
    (sessions / session_id).symlink_to(outside, target_is_directory=True)

    with pytest.raises(ManagedWorkdirError, match="symbolic links"):
        _prepare_managed_workdir(
            {
                "site_session_id": session_id,
                "workspace_kind": "private",
                "workdir": str(sessions / session_id / "workspace"),
            },
            data_root=data_root,
        )

    assert not (outside / "workspace").exists()


def test_shared_managed_workdir_must_exist_inside_data(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    shared = data_root / "teams" / "alpha"
    shared.mkdir(parents=True)
    session_id = str(uuid4())
    body = {
        "site_session_id": session_id,
        "workspace_kind": "shared",
        "workdir": str(shared),
    }

    assert _prepare_managed_workdir(body, data_root=data_root) == str(shared)

    body["workdir"] = str(data_root / "teams" / "missing")
    with pytest.raises(ManagedWorkdirError, match="existing directory"):
        _prepare_managed_workdir(body, data_root=data_root)


def test_shared_managed_workdir_rejects_symbolic_link_escape(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    linked = data_root / "linked"
    linked.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ManagedWorkdirError, match="outside managed storage"):
        _prepare_managed_workdir(
            {
                "site_session_id": str(uuid4()),
                "workspace_kind": "shared",
                "workdir": str(linked),
            },
            data_root=data_root,
        )


class FakeMetadata:
    def __init__(
        self,
        entry=None,
        error: MetadataCollectError | None = None,
        delay: float = 0,
    ) -> None:
        self.entry = entry
        self.error = error
        self.delay = delay
        self.isolated_env: dict[str, str] | None = None

    async def collect(self, _provider):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return CollectResult(cache_status="hit", envelope=self.entry)

    async def collect_isolated(self, _provider, *, env):
        self.isolated_env = dict(env)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return CollectResult(cache_status="miss", envelope=self.entry)


def make_service(
    managed_store: FakeManagedStore, *, metadata=None, provider_state=None, provider_auth=None
):
    app = web.Application()
    local_store = FakeLocalStore()
    manager = FakeManager(local_store)
    app[KEY_STORE] = local_store
    app[KEY_TURN_MANAGER] = manager
    if metadata is not None:
        app[KEY_METADATA] = metadata
    return (
        ManagedService(
            app,
            managed_store,
            provider_state,
            provider_auth=provider_auth,
        ),
        local_store,
        manager,
    )


class FakeProviderState:
    def __init__(self) -> None:
        self.restored = False
        self.saved = False

    async def restore(self, _session_id, _provider_home, _reference):
        self.restored = True
        return RestoreResult(generation=None, bindings=())

    def environment(self, _session_id):
        return {
            "HOME": "/runtime/provider-home/home",
            "CODEX_HOME": "/runtime/provider-home/codex",
            "XDG_DATA_HOME": "/runtime/provider-home/xdg/data",
            "XDG_STATE_HOME": "/runtime/provider-home/xdg/state",
            "XDG_CONFIG_HOME": "/runtime/provider-home/xdg/config",
            "XDG_CACHE_HOME": "/runtime/provider-home/xdg/cache",
        }

    async def save(self, **_values):
        self.saved = True
        return CheckpointArtifact(
            generation=str(uuid4()),
            manifest_sha256="a" * 64,
            bindings=(
                {
                    "provider": "fake",
                    "conversation": "main",
                    "agent_session_id": "native-session",
                },
            ),
        )


class FakeProviderAuth:
    def prepare(self, **_values):
        return ProviderAuthPreparation(
            environment={"CONDUCTOR_LLM_API_KEY": "session-token"},
            removed_environment=frozenset({"PODIUM_MANAGED_DATABASE_URL"}),
            runtime_model="enterprise/runtime-model",
        )


class MissingProviderAuth:
    def prepare(self, **_values):
        raise ProviderAuthError("provider_auth_missing", "managed provider token is missing")


@pytest.mark.asyncio
async def test_managed_authentication_is_attached_to_one_turn_context():
    deadline = (datetime.now(UTC) + timedelta(milliseconds=30)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    service, _local, manager = make_service(
        managed_store,
        provider_state=FakeProviderState(),
        provider_auth=FakeProviderAuth(),
    )
    body = task_body(deadline)
    body["llm"] = {
        "endpoint_id": str(uuid4()),
        "revision": 1,
        "auth_mode": "token",
        "protocol": "openai_responses",
        "base_url": "https://llm.example.test/v1",
        "api_key": "session-token",
    }

    await service._launch(managed_store.row["operation_id"], body, 2)

    assert manager.context is not None
    assert manager.context.spawn_env["CONDUCTOR_LLM_API_KEY"] == "session-token"
    assert manager.context.removed_environment == frozenset({"PODIUM_MANAGED_DATABASE_URL"})


@pytest.mark.asyncio
async def test_agent_metadata_uses_the_session_token_environment(monkeypatch):
    monkeypatch.setenv("PODIUM_MANAGED_DATABASE_URL", "postgresql://private")
    deadline = (datetime.now(UTC) + timedelta(milliseconds=30)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    metadata = FakeMetadata(
        {
            "provider": "fake",
            "ok": True,
            "agents": [{"id": "build", "kind": "primary"}],
        }
    )
    service, _local, manager = make_service(
        managed_store,
        provider_state=FakeProviderState(),
        provider_auth=FakeProviderAuth(),
        metadata=metadata,
    )
    body = task_body(deadline)
    body["agent"] = "build"
    body["llm"] = {
        "endpoint_id": str(uuid4()),
        "revision": 1,
        "auth_mode": "token",
        "protocol": "openai_responses",
        "base_url": "https://llm.example.test/v1",
        "api_key": "session-token",
    }

    await service._launch(managed_store.row["operation_id"], body, 2)

    assert manager.start_calls == 1
    assert metadata.isolated_env is not None
    assert metadata.isolated_env["CONDUCTOR_LLM_API_KEY"] == "session-token"
    assert metadata.isolated_env["HOME"] == "/runtime/provider-home/home"
    assert "PODIUM_MANAGED_DATABASE_URL" not in metadata.isolated_env


@pytest.mark.asyncio
async def test_authentication_failure_finishes_without_starting_provider():
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    service, _local, manager = make_service(
        managed_store,
        provider_state=FakeProviderState(),
        provider_auth=MissingProviderAuth(),
    )
    body = task_body(deadline)
    body["llm"] = {
        "endpoint_id": str(uuid4()),
        "revision": 1,
        "auth_mode": "token",
        "protocol": "openai_responses",
        "base_url": "https://llm.example.test/v1",
    }

    await service._launch(managed_store.row["operation_id"], body, 2)

    assert manager.start_calls == 0
    assert managed_store.row["state"] == "failed"
    assert managed_store.row["processes_reaped"] is True
    assert managed_store.row["error_code"] == "provider_auth_missing"


@pytest.mark.asyncio
async def test_recovery_rechecks_old_boot_after_startup(monkeypatch):
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    service, _local, _manager = make_service(managed_store)
    monkeypatch.setattr("podium.managed_service.BOOT_RECOVERY_INTERVAL_SECONDS", 0.001)

    await service.recover()
    for _ in range(20):
        if managed_store.recovery_calls >= 2:
            break
        await asyncio.sleep(0.001)
    await service.close()

    assert managed_store.recovery_calls >= 2


@pytest.mark.asyncio
async def test_cancel_cannot_finish_between_spawn_marker_and_start():
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    service, _local, manager = make_service(managed_store)

    mark_entered = asyncio.Event()
    release_mark = asyncio.Event()

    async def pause_during_mark():
        mark_entered.set()
        await release_mark.wait()

    managed_store.mark_hook = pause_during_mark
    launch_task = asyncio.create_task(
        service._launch(managed_store.row["operation_id"], task_body(deadline), 2)
    )
    await mark_entered.wait()
    cancel_task = asyncio.create_task(
        service.cancel(managed_store.row["operation_id"], "user_cancelled")
    )
    await asyncio.sleep(0)

    assert cancel_task.done() is False
    assert manager.start_calls == 0

    release_mark.set()
    await cancel_task
    await launch_task

    assert manager.start_calls == 1
    assert managed_store.row["state"] == "checkpointing"
    assert managed_store.row["processes_reaped"] is True
    assert managed_store.row["pending_result"]["state"] == "cancelled"


@pytest.mark.asyncio
async def test_confirmed_cancel_never_enters_turn_runner():
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    managed_store.row.update(state="cancelled", processes_reaped=True)
    service, _local, manager = make_service(managed_store)

    await service._launch(managed_store.row["operation_id"], task_body(deadline), 2)

    assert manager.start_calls == 0
    assert manager.spawned is False


@pytest.mark.asyncio
async def test_terminal_turn_waits_for_process_reaping_before_staging_result():
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    managed_store.row.update(state="running", ever_spawned=True)
    service, local_store, _manager = make_service(managed_store)
    local_store.turns[managed_store.row["turn_id"]] = {
        "turn_id": managed_store.row["turn_id"],
        "status": "completed",
        "response_text": "done",
        "finished_at": datetime.now(UTC).isoformat(),
    }

    observed = await service.sync(managed_store.row["operation_id"])

    assert observed is not None
    assert observed["state"] == "running"
    assert observed["processes_reaped"] is False
    assert "pending_result" not in observed

    staged = await service.sync(managed_store.row["operation_id"], processes_reaped=True)

    assert staged is not None
    assert staged["state"] == "checkpointing"
    assert staged["processes_reaped"] is True
    assert staged["pending_result"]["state"] == "completed"


@pytest.mark.asyncio
async def test_trigger_staged_result_is_preserved_when_process_cleanup_finishes():
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    pending_result = {
        "state": "completed",
        "response": "done",
        "error": None,
        "finished_at": datetime.now(UTC).isoformat(),
        "turn": {"status": "completed"},
        "jobs": {"job-1": {"status": "incomplete"}},
    }
    managed_store.row.update(
        state="checkpointing",
        ever_spawned=True,
        processes_reaped=False,
        pending_result=pending_result,
    )
    service, _local_store, _manager = make_service(managed_store)

    observed = await service.sync(
        managed_store.row["operation_id"],
        processes_reaped=True,
    )

    assert observed is not None
    assert observed["state"] == "checkpointing"
    assert observed["processes_reaped"] is True
    assert observed["pending_result"] == pending_result


@pytest.mark.asyncio
async def test_managed_execution_restores_and_commits_provider_checkpoint():
    deadline = (datetime.now(UTC) + timedelta(milliseconds=30)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    provider_state = FakeProviderState()
    service, _local_store, manager = make_service(
        managed_store,
        provider_state=provider_state,
    )

    await service._launch(managed_store.row["operation_id"], task_body(deadline), 2)

    assert provider_state.restored is True
    assert provider_state.saved is True
    assert managed_store.restored_bindings == ()
    assert managed_store.committed_generation is not None
    assert managed_store.row["state"] == "cancelled"
    assert managed_store.row["checkpoint_generation"] == managed_store.committed_generation
    assert manager.context is not None
    assert manager.context.spawn_env == {
        "HOME": "/runtime/provider-home/home",
        "CODEX_HOME": "/runtime/provider-home/codex",
        "XDG_DATA_HOME": "/runtime/provider-home/xdg/data",
        "XDG_STATE_HOME": "/runtime/provider-home/xdg/state",
        "XDG_CONFIG_HOME": "/runtime/provider-home/xdg/config",
        "XDG_CACHE_HOME": "/runtime/provider-home/xdg/cache",
    }


@pytest.mark.asyncio
async def test_checkpoint_failure_keeps_pending_result_and_active_state():
    class FailingProviderState(FakeProviderState):
        async def save(self, **_values):
            raise ProviderStateError(
                "provider_state_checkpoint_failed",
                "shared storage is unavailable",
            )

    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    managed_store.row.update(
        state="checkpointing",
        phase="checkpointing",
        ever_spawned=True,
        processes_reaped=True,
        pending_result={
            "state": "completed",
            "response": "done",
            "error": None,
            "finished_at": datetime.now(UTC).isoformat(),
        },
    )
    service, _local_store, _manager = make_service(
        managed_store,
        provider_state=FailingProviderState(),
    )

    await service._checkpoint_only(managed_store.row["operation_id"], 2)

    assert managed_store.row["state"] == "checkpointing"
    assert managed_store.row["pending_result"]["state"] == "completed"
    assert managed_store.row["error_code"] == "provider_state_checkpoint_failed"


@pytest.mark.asyncio
async def test_missing_confirmed_state_blocks_execution_before_spawn():
    class MissingStateStore(FakeManagedStore):
        async def checkpoint_reference(self, _operation_id, _owner_epoch):
            raise ManagedConflict(
                "session_state_unavailable",
                "a prior execution has no confirmed provider checkpoint",
            )

    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = MissingStateStore(deadline_at=deadline)
    service, _local_store, manager = make_service(
        managed_store,
        provider_state=FakeProviderState(),
    )

    await service._launch(managed_store.row["operation_id"], task_body(deadline), 2)

    assert manager.start_calls == 0
    assert managed_store.row["state"] == "incomplete"
    assert managed_store.row["error_code"] == "session_state_unavailable"


@pytest.mark.asyncio
async def test_unknown_primary_agent_fails_before_turn_runner():
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    metadata = FakeMetadata(
        {
            "provider": "fake",
            "ok": True,
            "agents": [{"id": "review", "kind": "subagent"}],
        }
    )
    service, local_store, manager = make_service(managed_store, metadata=metadata)
    body = task_body(deadline)
    body["agent"] = "review"

    await service._launch(managed_store.row["operation_id"], body, 2)

    assert manager.start_calls == 0
    assert local_store.sessions == set()
    assert managed_store.row["state"] == "failed"
    assert managed_store.row["processes_reaped"] is True
    assert managed_store.row["error_code"] == "agent_not_found"


@pytest.mark.asyncio
async def test_agent_metadata_failure_is_recorded_before_turn_runner():
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    metadata = FakeMetadata(
        error=MetadataCollectError("metadata_unavailable", "metadata process failed")
    )
    service, local_store, manager = make_service(managed_store, metadata=metadata)
    body = task_body(deadline)
    body["agent"] = "build"

    await service._launch(managed_store.row["operation_id"], body, 2)

    assert manager.start_calls == 0
    assert local_store.sessions == set()
    assert managed_store.row["state"] == "failed"
    assert managed_store.row["processes_reaped"] is True
    assert managed_store.row["error_code"] == "agent_metadata_unavailable"


@pytest.mark.asyncio
async def test_primary_agent_id_reaches_turn_runner():
    deadline = (datetime.now(UTC) + timedelta(milliseconds=30)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    metadata = FakeMetadata(
        {
            "provider": "fake",
            "ok": True,
            "agents": [{"id": "build", "name": "Build", "kind": "primary"}],
        }
    )
    service, _local_store, manager = make_service(managed_store, metadata=metadata)
    body = task_body(deadline)
    body["agent"] = "build"

    await service._launch(managed_store.row["operation_id"], body, 2)

    assert manager.start_calls == 1
    assert manager.spawned is True
    assert managed_store.row.get("error_code") not in (
        "agent_not_found",
        "agent_metadata_unavailable",
    )


@pytest.mark.asyncio
async def test_deadline_during_agent_metadata_collection_prevents_start():
    deadline = (datetime.now(UTC) + timedelta(milliseconds=10)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    metadata = FakeMetadata(
        {
            "provider": "fake",
            "ok": True,
            "agents": [{"id": "build", "kind": "primary"}],
        },
        delay=0.02,
    )
    service, local_store, manager = make_service(managed_store, metadata=metadata)
    body = task_body(deadline)
    body["agent"] = "build"

    await service._launch(managed_store.row["operation_id"], body, 2)

    assert manager.start_calls == 0
    assert local_store.sessions == set()
    assert managed_store.row["state"] == "cancelled"
    assert managed_store.row["cancel_reason"] == "deadline_exceeded"


@pytest.mark.asyncio
async def test_deadline_at_spawn_marker_prevents_turn_runner():
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    managed_store.expire_on_mark = True
    service, _local_store, manager = make_service(managed_store)

    await service._launch(managed_store.row["operation_id"], task_body(deadline), 2)

    assert manager.start_calls == 0
    assert managed_store.row["state"] == "cancelled"
    assert managed_store.row["cancel_reason"] == "deadline_exceeded"


@pytest.mark.asyncio
async def test_managed_deadline_cancels_without_site_request():
    deadline = (datetime.now(UTC) + timedelta(milliseconds=30)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    service, _local, manager = make_service(managed_store)

    await service._launch(managed_store.row["operation_id"], task_body(deadline), 2)

    assert manager.spawned is True
    assert "deadline_exceeded" in managed_store.cancel_reasons
    assert managed_store.row["cancel_reason"] == "deadline_exceeded"


@pytest.mark.asyncio
async def test_new_answer_submits_once(monkeypatch):
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    managed_store.row.update(state="waiting_input", waiting_revision="wait-1")
    service, local_store, _manager = make_service(managed_store)
    local_store.turns[managed_store.row["turn_id"]] = {
        "turn_id": managed_store.row["turn_id"],
        "status": "running",
    }
    local_store.waiting = {
        "waiting_revision": "wait-1",
        "waiting_request_json": "{}",
    }
    submitted = 0

    async def submit(*_args, **kwargs):
        nonlocal submitted
        submitted += 1
        local_store.waiting = None
        local_store.managed_answer_receipts.add(kwargs["managed_answer_id"])
        return HumanInputResult(status=202, payload={"status": "accepted"})

    monkeypatch.setattr("podium.managed_service.submit_human_input_value", submit)
    answer_id = str(uuid4())
    await service.answer(managed_store.row["operation_id"], answer_id, "wait-1", {"text": "yes"}, 2)

    assert submitted == 1
    assert managed_store.finished_answers == [(answer_id, True)]


@pytest.mark.asyncio
async def test_pending_answer_duplicate_does_not_submit_twice(monkeypatch):
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    managed_store.row.update(state="waiting_input", waiting_revision="wait-1")
    service, local_store, _manager = make_service(managed_store)
    local_store.turns[managed_store.row["turn_id"]] = {
        "turn_id": managed_store.row["turn_id"],
        "status": "running",
    }
    local_store.waiting = {
        "waiting_revision": "wait-1",
        "waiting_request_json": "{}",
    }
    submit_entered = asyncio.Event()
    release_submit = asyncio.Event()
    submitted = 0

    async def submit(*_args, **kwargs):
        nonlocal submitted
        submitted += 1
        submit_entered.set()
        await release_submit.wait()
        local_store.waiting = None
        local_store.managed_answer_receipts.add(kwargs["managed_answer_id"])
        return HumanInputResult(status=202, payload={"status": "accepted"})

    monkeypatch.setattr("podium.managed_service.submit_human_input_value", submit)
    answer_id = str(uuid4())
    first = asyncio.create_task(
        service.answer(managed_store.row["operation_id"], answer_id, "wait-1", {"text": "yes"}, 2)
    )
    await submit_entered.wait()
    await service.answer(managed_store.row["operation_id"], answer_id, "wait-1", {"text": "yes"}, 2)
    release_submit.set()
    await first

    assert submitted == 1
    assert managed_store.finished_answers == [(answer_id, True)]


@pytest.mark.asyncio
async def test_interrupted_answer_delivery_can_retry_in_same_boot(monkeypatch):
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    managed_store.answer_results.append(({"accepted": None}, "delivery-2"))
    managed_store.row.update(state="waiting_input", waiting_revision="wait-1")
    service, local_store, _manager = make_service(managed_store)
    local_store.turns[managed_store.row["turn_id"]] = {
        "turn_id": managed_store.row["turn_id"],
        "status": "running",
    }
    local_store.waiting = {
        "waiting_revision": "wait-1",
        "waiting_request_json": "{}",
    }
    local_store.block_waiting_call = 2
    submitted = 0

    async def submit(*_args, **kwargs):
        nonlocal submitted
        submitted += 1
        local_store.waiting = None
        local_store.managed_answer_receipts.add(kwargs["managed_answer_id"])
        return HumanInputResult(status=202, payload={"status": "accepted"})

    monkeypatch.setattr("podium.managed_service.submit_human_input_value", submit)
    answer_id = str(uuid4())
    interrupted = asyncio.create_task(
        service.answer(managed_store.row["operation_id"], answer_id, "wait-1", {"text": "yes"}, 2)
    )
    await local_store.waiting_blocked.wait()
    interrupted.cancel()
    with pytest.raises(asyncio.CancelledError):
        await interrupted

    local_store.block_waiting_call = None
    await service.answer(managed_store.row["operation_id"], answer_id, "wait-1", {"text": "yes"}, 2)

    assert managed_store.released_answers == [(answer_id, "delivery-1")]
    assert submitted == 1
    assert managed_store.finished_answers == [(answer_id, True)]


@pytest.mark.asyncio
async def test_answer_retry_keeps_success_after_local_submit(monkeypatch):
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    managed_store.answer_results.append(({"accepted": None}, "delivery-2"))
    managed_store.finish_errors.append(asyncio.CancelledError())
    managed_store.row.update(state="waiting_input", waiting_revision="wait-1")
    service, local_store, _manager = make_service(managed_store)
    local_store.turns[managed_store.row["turn_id"]] = {
        "turn_id": managed_store.row["turn_id"],
        "status": "running",
    }
    local_store.waiting = {
        "waiting_revision": "wait-1",
        "waiting_request_json": "{}",
    }
    submitted = 0

    async def submit(*_args, **kwargs):
        nonlocal submitted
        submitted += 1
        local_store.waiting = None
        local_store.managed_answer_receipts.add(kwargs["managed_answer_id"])
        return HumanInputResult(status=202, payload={"status": "accepted"})

    monkeypatch.setattr("podium.managed_service.submit_human_input_value", submit)
    answer_id = str(uuid4())
    with pytest.raises(asyncio.CancelledError):
        await service.answer(
            managed_store.row["operation_id"], answer_id, "wait-1", {"text": "yes"}, 2
        )

    result = await service.answer(
        managed_store.row["operation_id"], answer_id, "wait-1", {"text": "yes"}, 2
    )

    assert result["state"] == "running"
    assert submitted == 1
    assert managed_store.released_answers == [(answer_id, "delivery-1")]
    assert managed_store.finished_answers == [(answer_id, True)]


@pytest.mark.asyncio
async def test_pending_answer_without_local_receipt_is_not_waiting():
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    managed_store.row.update(state="running", waiting_revision=None)
    service, local_store, _manager = make_service(managed_store)
    local_store.turns[managed_store.row["turn_id"]] = {
        "turn_id": managed_store.row["turn_id"],
        "status": "running",
    }
    answer_id = str(uuid4())

    with pytest.raises(ManagedConflict, match="no longer waiting") as rejected:
        await service.answer(
            managed_store.row["operation_id"], answer_id, "wait-1", {"text": "yes"}, 2
        )

    assert rejected.value.code == "not_waiting"
    assert managed_store.finished_answers == [(answer_id, False)]

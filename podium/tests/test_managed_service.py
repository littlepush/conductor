from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from aiohttp import web

from podium.api.turns import HumanInputResult
from podium.appkeys import KEY_STORE, KEY_TURN_MANAGER
from podium.managed_service import ManagedService
from podium.managed_store import ManagedConflict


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
        return self.waiting


class FakeManager:
    def __init__(self, local_store: FakeLocalStore) -> None:
        self.local_store = local_store
        self.context: FakeContext | None = None
        self.spawned = False

    async def open_turn(self, *, session_id, turn_id, **_values):
        self.local_store.turns[turn_id] = {"turn_id": turn_id, "status": "pending"}
        self.context = FakeContext(turn_id=turn_id, session_id=session_id)
        return self.context

    def start_turn(self, ctx: FakeContext):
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
        self.cancel_reasons: list[str] = []
        self.answer_result = ({"accepted": None}, False)
        self.finished_answers: list[tuple[str, bool]] = []

    async def get(self, _operation_id):
        return dict(self.row)

    async def mark_spawned(self, _operation_id, _owner_epoch):
        if self.mark_hook is not None:
            await self.mark_hook()
        if self.row["state"] == "cancelled":
            raise ManagedConflict("operation_cancelled", "operation was cancelled")
        self.row.update(state="running", ever_spawned=True)
        return dict(self.row)

    async def update_operation(self, _operation_id, _owner_epoch, **values):
        self.row.update(values)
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
        return self.answer_result

    async def finish_answer(self, answer_id, *, accepted, **_values):
        self.finished_answers.append((answer_id, accepted))

    async def recover_boot(self):
        return None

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
        "deadline_at": deadline_at,
    }


def make_service(managed_store: FakeManagedStore):
    app = web.Application()
    local_store = FakeLocalStore()
    manager = FakeManager(local_store)
    app[KEY_STORE] = local_store
    app[KEY_TURN_MANAGER] = manager
    return ManagedService(app, managed_store), local_store, manager


@pytest.mark.asyncio
async def test_cancel_between_turn_creation_and_spawn_does_not_start_process():
    deadline = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    managed_store = FakeManagedStore(deadline_at=deadline)
    service, _local, manager = make_service(managed_store)

    async def cancel_during_mark():
        await service.cancel(managed_store.row["operation_id"], "user_cancelled")

    managed_store.mark_hook = cancel_during_mark
    await service._launch(managed_store.row["operation_id"], task_body(deadline), 2)

    assert manager.spawned is False
    assert managed_store.row["state"] == "cancelled"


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
async def test_pending_answer_retry_submits_again(monkeypatch):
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

    async def submit(*_args, **_kwargs):
        nonlocal submitted
        submitted += 1
        local_store.waiting = None
        return HumanInputResult(status=202, payload={"status": "accepted"})

    monkeypatch.setattr("podium.managed_service.submit_human_input_value", submit)
    answer_id = str(uuid4())
    await service.answer(managed_store.row["operation_id"], answer_id, "wait-1", {"text": "yes"}, 2)

    assert submitted == 1
    assert managed_store.finished_answers == [(answer_id, True)]

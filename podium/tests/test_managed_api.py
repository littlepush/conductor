from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from podium.api import managed
from podium.appkeys import KEY_BATON_LIMITER, KEY_CONFIG, KEY_MANAGED_SERVICE
from podium.baton_limiter import BatonProcessLimiter
from podium.config import load_config
from podium.managed_store import ManagedConflict, ManagedIdentity
from podium.server import managed_mode_guard

ENTERPRISE_ID = uuid4()
INSTANCE_ID = uuid4()
BOOT_ID = uuid4()
SESSION_ID = uuid4()
TOKEN = "managed-test-token"


def task_body(*, session_id: UUID = SESSION_ID, seq: int = 1) -> dict:
    return {
        "site_session_id": str(session_id),
        "session_seq": seq,
        "podium_session_id": None,
        "text": "run the managed task",
        "provider": "codex",
        "model": "gpt-test",
        "agent": None,
        "thought_level": None,
        "workspace_kind": "shared",
        "workdir": "/workspace/project",
        "provider_home": f"/run/conductor/sessions/{session_id}/provider-home",
        "deadline_at": "2030-01-01T00:00:00Z",
        "llm": {
            "endpoint_id": str(uuid4()),
            "revision": 1,
            "auth_mode": "token",
            "protocol": "openai_responses",
            "base_url": "https://llm.example.test/v1",
            "api_key": "secret",
        },
    }


class FakeManagedService:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.active_sessions: dict[str, str] = {}
        self.sync_calls = 0
        self.store = SimpleNamespace(
            identity=ManagedIdentity(ENTERPRISE_ID, INSTANCE_ID, BOOT_ID),
            runtime_counts=self.runtime_counts,
        )

    def row(self, operation_id: str, body: dict | None = None, **values) -> dict:
        body = body or task_body()
        return {
            "operation_id": operation_id,
            "site_session_id": body["site_session_id"],
            "session_seq": body["session_seq"],
            "session_id": None,
            "turn_id": None,
            "state": "accepted",
            "owner_epoch": 4,
            "ever_spawned": False,
            "processes_reaped": False,
            "phase": None,
            "checkpoint_generation": None,
            "waiting_revision": None,
            "waiting": None,
            "response": None,
            "error_code": None,
            "error_message": None,
            "updated_at": datetime.now(UTC),
            **values,
        }

    async def put(self, operation_id: str, body: dict, owner_epoch: int):
        existing = self.rows.get(operation_id)
        if existing is not None:
            return existing, False
        active = self.active_sessions.get(body["site_session_id"])
        if active is not None:
            raise ManagedConflict("session_busy", "the session already has an active operation")
        row = self.row(operation_id, body, owner_epoch=owner_epoch)
        self.rows[operation_id] = row
        self.active_sessions[body["site_session_id"]] = operation_id
        return row, True

    async def sync(self, operation_id: str):
        self.sync_calls += 1
        return self.rows.get(operation_id)

    async def get(self, operation_id: str):
        return self.rows.get(operation_id)

    async def cancel(self, operation_id: str, reason: str):
        row = self.rows.get(operation_id)
        if row is None:
            row = self.row(
                operation_id,
                state="cancelled",
                processes_reaped=True,
                owner_epoch=4,
            )
            self.rows[operation_id] = row
        else:
            row.update(state="cancelled", processes_reaped=True)
            self.active_sessions.pop(str(row["site_session_id"]), None)
        return row

    async def answer(
        self,
        operation_id: str,
        answer_id: str,
        waiting_revision: str,
        answer: dict,
        owner_epoch: int,
    ):
        row = self.rows[operation_id]
        if owner_epoch != row["owner_epoch"]:
            raise ManagedConflict("stale_session_owner", "operation epoch changed")
        if row["state"] != "waiting_input" or waiting_revision != row["waiting_revision"]:
            raise ManagedConflict("not_waiting", "the waiting revision is no longer current")
        row.update(state="running", waiting_revision=None, waiting=None)
        return row

    async def runtime_counts(self):
        return {"admitted_turns": 1}


@asynccontextmanager
async def client_for(podium_config, service: FakeManagedService):
    config = replace(
        podium_config,
        managed_database_url="postgresql://unused",
        managed_enterprise_id=str(ENTERPRISE_ID),
        managed_instance_id=str(INSTANCE_ID),
        managed_boot_id=str(BOOT_ID),
        managed_token=TOKEN,
        auto_continue_restarted=False,
    )
    app = web.Application(middlewares=[managed_mode_guard])
    app[KEY_CONFIG] = config
    app[KEY_MANAGED_SERVICE] = service
    app[KEY_BATON_LIMITER] = BatonProcessLimiter(10)
    managed.register_routes(app)
    async with TestClient(TestServer(app)) as client:
        yield client


def headers(*, epoch: int | None = None, boot_id: UUID = BOOT_ID) -> dict[str, str]:
    result = {
        "Authorization": f"Bearer {TOKEN}",
        "X-Podium-Boot-ID": str(boot_id),
    }
    if epoch is not None:
        result["X-Podium-Session-Epoch"] = str(epoch)
    return result


@pytest.mark.asyncio
async def test_managed_put_is_idempotent_and_session_busy(podium_config):
    service = FakeManagedService()
    first_id = str(uuid4())
    async with client_for(podium_config, service) as client:
        first = await client.put(
            f"/api/managed/v1/tasks/{first_id}",
            json=task_body(),
            headers=headers(epoch=4),
        )
        assert first.status == 202
        replay = await client.put(
            f"/api/managed/v1/tasks/{first_id}",
            json=task_body(),
            headers=headers(epoch=4),
        )
        assert replay.status == 200

        busy = await client.put(
            f"/api/managed/v1/tasks/{uuid4()}",
            json=task_body(seq=2),
            headers=headers(epoch=4),
        )
        assert busy.status == 409
        assert (await busy.json())["error"]["code"] == "session_busy"


@pytest.mark.asyncio
async def test_managed_put_rejects_shared_or_other_provider_home(podium_config):
    service = FakeManagedService()
    body = task_body()
    body["provider_home"] = f"/data/provider-checkpoints/{SESSION_ID}"
    async with client_for(podium_config, service) as client:
        response = await client.put(
            f"/api/managed/v1/tasks/{uuid4()}",
            json=body,
            headers=headers(epoch=4),
        )
        payload = await response.json()

    assert response.status == 400
    assert "provider_home" in payload["error"]["message"]


@pytest.mark.asyncio
async def test_managed_put_requires_workspace_kind(podium_config):
    service = FakeManagedService()
    body = task_body()
    del body["workspace_kind"]
    async with client_for(podium_config, service) as client:
        response = await client.put(
            f"/api/managed/v1/tasks/{uuid4()}",
            json=body,
            headers=headers(epoch=4),
        )
        payload = await response.json()

    assert response.status == 400
    assert payload["error"]["message"] == "workspace_kind must be private or shared"
    assert service.rows == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("auth_mode", ["oauth", "account", "device_code"])
async def test_managed_put_rejects_account_authentication_before_admission(
    podium_config, auth_mode
):
    service = FakeManagedService()
    body = task_body()
    body["llm"]["auth_mode"] = auth_mode
    async with client_for(podium_config, service) as client:
        response = await client.put(
            f"/api/managed/v1/tasks/{uuid4()}",
            json=body,
            headers=headers(epoch=4),
        )
        payload = await response.json()

    assert response.status == 400
    assert payload["error"]["code"] == "unsupported_auth_mode"
    assert service.rows == {}


@pytest.mark.asyncio
async def test_cancel_before_put_blocks_delayed_admission(podium_config):
    service = FakeManagedService()
    operation_id = str(uuid4())
    async with client_for(podium_config, service) as client:
        cancelled = await client.delete(f"/api/managed/v1/tasks/{operation_id}", headers=headers())
        assert cancelled.status == 200
        assert (await cancelled.json())["state"] == "cancelled"

        delayed = await client.put(
            f"/api/managed/v1/tasks/{operation_id}",
            json=task_body(),
            headers=headers(epoch=4),
        )
        assert delayed.status == 200
        payload = await delayed.json()
        assert payload["state"] == "cancelled"
        assert payload["ever_spawned"] is False


@pytest.mark.asyncio
async def test_answer_checks_epoch_and_waiting_revision(podium_config):
    service = FakeManagedService()
    operation_id = str(uuid4())
    revision = str(uuid4())
    service.rows[operation_id] = service.row(
        operation_id,
        state="waiting_input",
        waiting_revision=revision,
        waiting={"kind": "question", "title": "Continue?"},
    )
    body = {
        "answer_id": str(uuid4()),
        "expected_waiting_revision": revision,
        "answer": {"text": "yes"},
    }
    async with client_for(podium_config, service) as client:
        stale_owner = await client.post(
            f"/api/managed/v1/tasks/{operation_id}/answers",
            json=body,
            headers=headers(epoch=3),
        )
        assert stale_owner.status == 409
        assert (await stale_owner.json())["error"]["code"] == "stale_session_owner"

        body["expected_waiting_revision"] = str(uuid4())
        stale_wait = await client.post(
            f"/api/managed/v1/tasks/{operation_id}/answers",
            json=body,
            headers=headers(epoch=4),
        )
        assert stale_wait.status == 409
        assert (await stale_wait.json())["error"]["code"] == "not_waiting"


@pytest.mark.asyncio
async def test_managed_auth_boot_and_public_write_guard(podium_config):
    service = FakeManagedService()
    async with client_for(podium_config, service) as client:
        unauthorized = await client.get(f"/api/managed/v1/tasks/{uuid4()}")
        assert unauthorized.status == 401
        restarted = await client.get(
            f"/api/managed/v1/tasks/{uuid4()}", headers=headers(boot_id=uuid4())
        )
        assert restarted.status == 409
        assert (await restarted.json())["error"]["code"] == "instance_restarted"

        blocked = await client.post("/api/sessions", json={})
        assert blocked.status == 403
        assert (await blocked.json())["error"]["code"] == "managed_mode_required"


@pytest.mark.asyncio
async def test_get_operation_is_read_only(podium_config):
    service = FakeManagedService()
    operation_id = str(uuid4())
    service.rows[operation_id] = service.row(operation_id)
    async with client_for(podium_config, service) as client:
        response = await client.get(f"/api/managed/v1/tasks/{operation_id}", headers=headers())
        assert response.status == 200
        assert (await response.json())["operation_id"] == operation_id
    assert service.sync_calls == 0


def test_managed_config_requires_complete_identity(tmp_path, monkeypatch):
    for name in (
        "PODIUM_MANAGED_DATABASE_URL",
        "PODIUM_MANAGED_ENTERPRISE_ID",
        "PODIUM_MANAGED_INSTANCE_ID",
        "PODIUM_MANAGED_BOOT_ID",
        "PODIUM_MANAGED_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PODIUM_MANAGED_DATABASE_URL", "postgresql://example.test/db")
    with pytest.raises(ValueError, match="managed mode requires all managed settings"):
        load_config(cli_home=str(tmp_path))

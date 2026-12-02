"""RemoteManager account, registration, persistence, and revocation tests."""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from podium.remote.credentials import (
    CredentialRecord,
    CredentialStoreError,
    FileCredentialStore,
)
from podium.remote.manager import RemoteError, RemoteManager

from .fake_conductor import (
    ACCOUNT_ID,
    DEVICE_ID,
    PAT,
    PAT_EXPIRES_AT,
    REVERSE_TOKEN,
    SERVICE_ID,
    FakeConductor,
    start_fake_conductor,
)

pytestmark = pytest.mark.asyncio


async def _wait_for(predicate, timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met in time")


def _manager(podium_config, home) -> RemoteManager:
    config = replace(podium_config, home=home)
    return RemoteManager(config, home=home, credential_store=FileCredentialStore(home))


def _set_fake_origin(manager: RemoteManager, port: int) -> str:
    origin = f"http://127.0.0.1:{port}"
    manager._settings.conductor_url = origin
    return origin


async def _login(manager: RemoteManager, fake: FakeConductor) -> None:
    await manager.begin_login("Test Podium")
    fake.approve(fake.issued_code)
    await _wait_for(lambda: manager.status()["account_status"] == "signed_in")


async def test_disabled_by_default_has_separate_account_and_connection_states(
    podium_config, tmp_path
) -> None:
    manager = _manager(podium_config, tmp_path)
    await manager.start()
    try:
        assert manager.status() == {
            "remote_enabled": False,
            "conductor_url": None,
            "account_email": None,
            "service_id": None,
            "account_status": "signed_out",
            "connection_status": "disabled",
        }
    finally:
        await manager.stop()


async def test_login_persists_only_pat_until_remote_is_enabled(podium_config, tmp_path) -> None:
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    manager = _manager(podium_config, tmp_path / "home")
    try:
        _set_fake_origin(manager, port)
        login = await manager.begin_login("Test Podium")
        assert login["verification_url"].startswith("https://conductor.fake/activate")
        assert manager.status()["account_status"] == "signing_in"
        fake.approve(fake.issued_code)
        await _wait_for(lambda: manager.status()["account_status"] == "signed_in")

        record = await manager._credentials.get()
        assert record is not None
        assert record.pat == PAT
        assert record.account_id == ACCOUNT_ID
        assert record.reverse_token is None
        assert record.service_id is None
        assert fake.state["registrations"] == []
        assert manager.status()["connection_status"] == "disabled"
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_login_runs_previously_saved_enabled_configuration(
    podium_config, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr("podium.remote.connector.RECONNECT_DELAYS_SECONDS", (0.05,))
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    manager = _manager(podium_config, tmp_path / "home")
    try:
        origin = _set_fake_origin(manager, port)
        manager._settings.remote_enabled = True
        manager._settings.save()
        saved_configuration = manager._settings.settings_path.read_bytes()
        configured = (
            manager._settings.remote_enabled,
            manager._settings.conductor_url,
        )

        await _login(manager, fake)
        await _wait_for(lambda: manager.status()["connection_status"] == "connected")

        assert len(fake.state["registrations"]) == 1
        assert (
            (
                manager._settings.remote_enabled,
                manager._settings.conductor_url,
            )
            == configured
            == (True, origin)
        )
        assert manager._settings.settings_path.read_bytes() == saved_configuration
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_enable_registers_reverse_token_and_connects(
    podium_config, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr("podium.remote.connector.RECONNECT_DELAYS_SECONDS", (0.05,))
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    manager = _manager(podium_config, tmp_path / "home")
    try:
        _set_fake_origin(manager, port)
        await _login(manager, fake)
        status = await manager.apply_remote_settings(True, None)
        assert status["remote_enabled"] is True
        assert status["service_id"] == SERVICE_ID
        await _wait_for(lambda: manager.status()["connection_status"] == "connected")

        record = await manager._credentials.get()
        assert record is not None
        assert record.reverse_token == REVERSE_TOKEN
        assert record.device_id == DEVICE_ID
        assert record.registration_key
        assert fake.state["registrations"][0]["registration_key"] == record.registration_key
        assert fake.state["registrations"][0]["device_name"] == "Test Podium"
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_registration_retry_reuses_key_and_service_id(podium_config, tmp_path) -> None:
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    manager = _manager(podium_config, tmp_path / "home")
    try:
        _set_fake_origin(manager, port)
        await _login(manager, fake)
        await manager._register_reverse_token("Test Podium")
        first = await manager._credentials.get()
        assert first is not None
        manager._record = replace(first, reverse_token=None, device_id=None, service_id=None)
        await manager._credentials.set(manager._record)

        await manager._register_reverse_token("Test Podium")
        second = await manager._credentials.get()
        assert second is not None
        assert second.registration_key == first.registration_key
        assert second.service_id == SERVICE_ID
        assert len(fake.state["registrations"]) == 2
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_restart_repairs_metadata_from_credentials_and_reconnects(
    podium_config, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr("podium.remote.connector.RECONNECT_DELAYS_SECONDS", (0.05,))
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    origin = f"http://127.0.0.1:{port}"
    store = FileCredentialStore(home)
    await store.set(
        CredentialRecord(
            origin=origin,
            account_id=ACCOUNT_ID,
            account_email="user@example.com",
            pat_expires_at=PAT_EXPIRES_AT,
            device_name="Recovered Podium",
            pat=PAT,
            reverse_token=REVERSE_TOKEN,
            registration_key="A" * 43,
            device_id=DEVICE_ID,
            service_id=SERVICE_ID,
        )
    )
    home.mkdir(parents=True, exist_ok=True)
    (home / "stand.json").write_text(
        json.dumps({"remote_enabled": True, "conductor_url": "https://wrong.example"}),
        encoding="utf-8",
    )
    manager = _manager(podium_config, home)
    try:
        await manager.start()
        await _wait_for(lambda: manager.status()["connection_status"] == "connected")
        saved_config = json.loads((home / "stand.json").read_text(encoding="utf-8"))
        saved_state = json.loads((home / "remote.json").read_text(encoding="utf-8"))
        assert saved_config["conductor_url"] == "https://wrong.example"
        assert saved_state["account_id"] == ACCOUNT_ID
        assert saved_state["service_id"] == SERVICE_ID
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_restart_registers_when_enabled_with_valid_pat(
    podium_config, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr("podium.remote.connector.RECONNECT_DELAYS_SECONDS", (0.05,))
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    origin = f"http://127.0.0.1:{port}"
    store = FileCredentialStore(home)
    await store.set(
        CredentialRecord(
            origin=origin,
            account_id=ACCOUNT_ID,
            account_email="user@example.com",
            pat_expires_at=PAT_EXPIRES_AT,
            device_name="Recovered Podium",
            pat=PAT,
            reverse_token=None,
            registration_key=None,
            device_id=None,
            service_id=None,
        )
    )
    manager = _manager(podium_config, home)
    manager._settings.remote_enabled = True
    manager._settings.conductor_url = origin
    manager._settings.save()
    try:
        await manager.start()
        await _wait_for(lambda: manager.status()["connection_status"] == "connected")
        assert len(fake.state["registrations"]) == 1
        assert manager.status()["remote_enabled"] is True
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_reverse_token_401_keeps_account_and_requires_explicit_enable(
    podium_config, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr("podium.remote.connector.RECONNECT_DELAYS_SECONDS", (0.05,))
    fake = FakeConductor(reverse_token="different-token")
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    manager = _manager(podium_config, home)
    origin = _set_fake_origin(manager, port)
    manager._settings.remote_enabled = True
    manager._record = CredentialRecord(
        origin=origin,
        account_id=ACCOUNT_ID,
        account_email="user@example.com",
        pat_expires_at=PAT_EXPIRES_AT,
        device_name="Test Podium",
        pat=PAT,
        reverse_token=REVERSE_TOKEN,
        registration_key="A" * 43,
        device_id=DEVICE_ID,
        service_id=SERVICE_ID,
    )
    await manager._credentials.set(manager._record)
    try:
        await manager._start_connector_if_registered()
        await _wait_for(lambda: manager.status()["connection_status"] == "login_required")
        record = await manager._credentials.get()
        assert record is not None
        assert record.reverse_token is None
        assert record.account_id == ACCOUNT_ID
        assert manager.status()["account_status"] == "signed_in"
        assert manager.status()["remote_enabled"] is True

        await manager.stop()
        manager = _manager(podium_config, home)
        await manager.start()
        await asyncio.sleep(0.1)
        assert fake.state["registrations"] == []

        await manager.apply_remote_settings(True, None)
        await _wait_for(lambda: manager.status()["connection_status"] == "connected")
        assert len(fake.state["registrations"]) == 1
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_sign_out_revokes_device_and_pat_then_clears_local_state(
    podium_config, tmp_path
) -> None:
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    manager = _manager(podium_config, tmp_path / "home")
    try:
        _set_fake_origin(manager, port)
        await _login(manager, fake)
        await manager.apply_remote_settings(True, None)
        await manager.sign_out()
        assert fake.state["device_deleted"] is True
        assert fake.state["pat_revoked"] is True
        assert await manager._credentials.get() is None
        assert manager.status()["account_status"] == "signed_out"
        assert manager.status()["remote_enabled"] is False
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_sign_out_settings_failure_keeps_credentials_for_retry(
    podium_config, tmp_path, monkeypatch
) -> None:
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    manager = _manager(podium_config, tmp_path / "home")
    try:
        _set_fake_origin(manager, port)
        await _login(manager, fake)
        manager._settings.remote_enabled = True
        manager._settings.save()
        real_save = manager._settings.save_configuration

        def fail_save() -> None:
            raise OSError("injected settings failure")

        monkeypatch.setattr(manager._settings, "save_configuration", fail_save)
        with pytest.raises(RemoteError) as excinfo:
            await manager.sign_out()
        assert excinfo.value.code == "storage_error"
        assert await manager._credentials.get() is not None
        interrupted = json.loads(manager._settings.settings_path.read_text(encoding="utf-8"))
        assert interrupted["remote_enabled"] is True

        monkeypatch.setattr(manager._settings, "save_configuration", real_save)
        await manager.sign_out()
        assert await manager._credentials.get() is None
        assert manager.status()["account_status"] == "signed_out"
        assert manager.status()["remote_enabled"] is False
        completed = json.loads(manager._settings.settings_path.read_text(encoding="utf-8"))
        assert completed["remote_enabled"] is False
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_expired_pat_without_reverse_token_can_clear_local_account(
    podium_config, tmp_path
) -> None:
    home = tmp_path / "home"
    manager = _manager(podium_config, home)
    manager._settings.remote_enabled = True
    manager._settings.conductor_url = "https://conductor.example"
    manager._record = CredentialRecord(
        origin="https://conductor.example",
        account_id=ACCOUNT_ID,
        account_email="user@example.com",
        pat_expires_at="2000-01-01T00:00:00.000Z",
        device_name="Test Podium",
        pat=PAT,
        reverse_token=None,
        registration_key="A" * 43,
        device_id=DEVICE_ID,
        service_id=SERVICE_ID,
    )
    await manager._credentials.set(manager._record)
    try:
        await manager.sign_out()
        assert await manager._credentials.get() is None
        assert manager.status()["account_status"] == "signed_out"
        assert manager.status()["remote_enabled"] is False
    finally:
        await manager.stop()


class FailingStore(FileCredentialStore):
    """A file store that can fail the next write."""

    fail_next = False

    async def set(self, record: CredentialRecord) -> None:
        if self.fail_next:
            self.fail_next = False
            raise CredentialStoreError("injected write failure")
        await super().set(record)


class BlockingStore(FileCredentialStore):
    """A file store that pauses the next credential write."""

    def __init__(self, home) -> None:
        super().__init__(home)
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.block_next = True

    async def set(self, record: CredentialRecord) -> None:
        if self.block_next:
            self.block_next = False
            self.entered.set()
            await self.release.wait()
        await super().set(record)


async def test_pat_write_failure_revokes_new_pat_and_stays_signed_out(
    podium_config, tmp_path
) -> None:
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    store = FailingStore(home)
    manager = RemoteManager(replace(podium_config, home=home), home=home, credential_store=store)
    try:
        _set_fake_origin(manager, port)
        await manager.begin_login("Test Podium")
        store.fail_next = True
        fake.approve(fake.issued_code)
        await _wait_for(lambda: manager.pending_login() is None)
        assert fake.state["pat_revoked"] is True
        assert manager.status()["account_status"] == "signed_out"
        assert await store.get() is None
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_settings_write_failure_does_not_enable_connection(
    podium_config, tmp_path, monkeypatch
) -> None:
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    manager = _manager(podium_config, tmp_path / "home")
    try:
        _set_fake_origin(manager, port)
        await _login(manager, fake)
        real_save = manager._settings.save_configuration

        def fail_save() -> None:
            raise OSError("injected settings failure")

        monkeypatch.setattr(manager._settings, "save_configuration", fail_save)
        with pytest.raises(RemoteError) as excinfo:
            await manager.apply_remote_settings(True, None)
        assert excinfo.value.status == 500
        assert manager.status()["remote_enabled"] is False
        assert manager.status()["service_id"] is None
        assert fake.state["registrations"] == []
        monkeypatch.setattr(manager._settings, "save_configuration", real_save)
        await manager.apply_remote_settings(True, None)
        assert manager.status()["remote_enabled"] is True
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_running_service_validates_then_saves_complete_configuration(
    podium_config, tmp_path
) -> None:
    manager = _manager(podium_config, tmp_path / "home")
    await manager.start()
    try:
        complete = {
            "host": "127.0.0.2",
            "port": 4199,
            "remote_enabled": True,
            "conductor_url": "https://conductor.example",
        }
        status = await manager.apply_remote_settings(
            True,
            "https://conductor.example",
            complete_configuration=complete,
        )
        assert status["remote_enabled"] is True
        assert json.loads(manager._settings.settings_path.read_text(encoding="utf-8")) == complete

        with pytest.raises(RemoteError) as excinfo:
            await manager.apply_remote_settings(
                False,
                "https://conductor.example",
                complete_configuration=complete,
            )
        assert excinfo.value.status == 400
        assert manager.status()["remote_enabled"] is True
    finally:
        await manager.stop()


async def test_account_origin_conflict_preserves_complete_configuration(
    podium_config, tmp_path
) -> None:
    home = tmp_path / "home"
    manager = _manager(podium_config, home)
    original = {
        "host": "127.0.0.1",
        "port": 4099,
        "remote_enabled": True,
        "conductor_url": "https://old.example",
    }
    home.mkdir(parents=True)
    manager._settings.settings_path.write_text(json.dumps(original), encoding="utf-8")
    manager._record = CredentialRecord(
        origin="https://old.example",
        account_id=ACCOUNT_ID,
        account_email="user@example.com",
        pat_expires_at=PAT_EXPIRES_AT,
        device_name="Test Podium",
        pat=PAT,
    )

    replacement = {
        **original,
        "remote_enabled": False,
        "conductor_url": "https://new.example",
    }
    with pytest.raises(RemoteError) as excinfo:
        await manager.apply_remote_settings(
            False,
            "https://new.example",
            complete_configuration=replacement,
        )

    assert excinfo.value.status == 409
    assert json.loads(manager._settings.settings_path.read_text(encoding="utf-8")) == original


@pytest.mark.parametrize(
    "invalid_fields",
    [
        {"port": 0},
        {"auth_user": "user", "auth_password": None},
    ],
)
async def test_invalid_complete_configuration_preserves_previous_file(
    podium_config, tmp_path, invalid_fields
) -> None:
    home = tmp_path / "home"
    manager = _manager(podium_config, home)
    original = {
        "host": "127.0.0.1",
        "port": 4099,
        "remote_enabled": False,
        "conductor_url": None,
    }
    home.mkdir(parents=True)
    manager._settings.settings_path.write_text(json.dumps(original), encoding="utf-8")
    replacement = {**original, **invalid_fields}

    with pytest.raises(RemoteError) as excinfo:
        await manager.apply_remote_settings(
            False,
            None,
            complete_configuration=replacement,
        )

    assert excinfo.value.status == 400
    assert json.loads(manager._settings.settings_path.read_text(encoding="utf-8")) == original


async def test_disable_queued_during_login_prevents_registration(podium_config, tmp_path) -> None:
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    store = BlockingStore(home)
    manager = RemoteManager(replace(podium_config, home=home), home=home, credential_store=store)
    try:
        _set_fake_origin(manager, port)
        manager._settings.remote_enabled = True
        manager._settings.save_configuration()
        await manager.begin_login("Test Podium")
        fake.approve(fake.issued_code)
        await asyncio.wait_for(store.entered.wait(), timeout=5)

        disable = asyncio.create_task(
            manager.apply_remote_settings(
                False,
                None,
            )
        )
        await asyncio.sleep(0)
        store.release.set()
        await disable
        await _wait_for(lambda: manager.pending_login() is None)

        assert manager.status()["remote_enabled"] is False
        assert manager.status()["connection_status"] == "disabled"
        assert fake.state["registrations"] == []
        assert fake.state["hellos"] == []
    finally:
        store.release.set()
        await manager.stop()
        await runner.cleanup()


async def test_second_login_while_pending_conflicts(podium_config, tmp_path) -> None:
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    manager = _manager(podium_config, tmp_path / "home")
    try:
        _set_fake_origin(manager, port)
        await manager.begin_login("First")
        with pytest.raises(RemoteError) as excinfo:
            await manager.begin_login("Second")
        assert excinfo.value.status == 409
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_expired_code_stops_before_poll_and_allows_new_login(podium_config, tmp_path) -> None:
    past = (datetime.now(UTC) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    fake = FakeConductor(code_expires_at=past)
    port, runner = await start_fake_conductor(fake)
    manager = _manager(podium_config, tmp_path / "home")
    try:
        _set_fake_origin(manager, port)
        await manager.begin_login("Test Podium")
        await _wait_for(lambda: manager.pending_login() is None)
        assert fake.state["poll_attempts"] == 0
        fake.code_expires_at = PAT_EXPIRES_AT
        await manager.begin_login("Test Podium again")
        assert manager.pending_login() is not None
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_inflight_poll_is_cut_off_at_expiry(podium_config, tmp_path) -> None:
    soon = (datetime.now(UTC) + timedelta(seconds=0.2)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    fake = FakeConductor(poll_interval=0.05, code_expires_at=soon, poll_delay=1.0)
    port, runner = await start_fake_conductor(fake)
    manager = _manager(podium_config, tmp_path / "home")
    try:
        _set_fake_origin(manager, port)
        await manager.begin_login("Test Podium")
        await _wait_for(lambda: manager.pending_login() is None)
        assert fake.state["poll_attempts"] == 1
    finally:
        await manager.stop()
        await runner.cleanup()

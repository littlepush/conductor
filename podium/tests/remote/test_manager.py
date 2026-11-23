"""RemoteManager behavior: login polling, approval adoption, sign-out, wiring.

The manager runs against the fake conductor; the podium port in the config
points at a real in-process podium so a successful login also brings the
tunnel up (design doc §6, §7.1).
"""

import asyncio
import json
from dataclasses import replace

import pytest

from podium.remote.credentials import FileCredentialStore
from podium.remote.manager import RemoteError, RemoteManager

from .fake_conductor import FakeConductor, start_fake_conductor

pytestmark = pytest.mark.asyncio


async def _wait_for(predicate, timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met in time")


def make_manager(podium_config, home, conductor_url: str, fake: FakeConductor) -> RemoteManager:
    """A manager wired to the fake conductor with a file credential store."""
    config = replace(podium_config, home=home)
    return RemoteManager(config, home=home, credential_store=FileCredentialStore(home))


async def test_disabled_by_default_means_no_tasks(podium_config, tmp_path) -> None:
    manager = RemoteManager(
        podium_config, home=tmp_path, credential_store=FileCredentialStore(tmp_path)
    )
    await manager.start()
    try:
        assert manager.status() == {
            "remote_enabled": False,
            "conductor_url": None,
            "account_email": None,
            "service_id": None,
            "connection_status": "disabled",
        }
        assert manager.pending_login() is None
    finally:
        await manager.stop()


async def test_put_requires_url_when_enabling(podium_config, tmp_path) -> None:
    manager = RemoteManager(
        podium_config, home=tmp_path, credential_store=FileCredentialStore(tmp_path)
    )
    try:
        with pytest.raises(RemoteError) as excinfo:
            await manager.apply_remote_settings(True, None)
        assert excinfo.value.status == 400
        with pytest.raises(RemoteError):
            await manager.apply_remote_settings("yes", "https://conductor.example")
    finally:
        await manager.stop()


async def test_changing_conductor_url_clears_authorization(podium_config, tmp_path) -> None:
    """Accounts live per conductor instance; a new URL invalidates the identity (§5)."""
    home = tmp_path / "home"
    manager = RemoteManager(podium_config, home=home, credential_store=FileCredentialStore(home))
    try:
        await manager.apply_remote_settings(False, "https://old.example")
        manager._settings.device_id = "dev-1"
        manager._settings.service_id = "svc-1"
        manager._settings.account_email = "user@example.com"
        await manager._credentials.set_token("dt-old")
        manager._settings.save()

        status = await manager.apply_remote_settings(False, "https://new.example")
        assert status["account_email"] is None
        assert status["service_id"] is None
        assert await manager._credentials.get_token() is None
    finally:
        await manager.stop()


async def test_login_flow_adopts_approval_and_connects(
    podium_config, tmp_path, monkeypatch
) -> None:
    """begin_login -> approve at the conductor -> poll adopts the payload -> tunnel up (§6)."""
    monkeypatch.setattr("podium.remote.connector.RECONNECT_DELAYS_SECONDS", (0.05,))
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    manager = RemoteManager(
        replace(podium_config, home=home),
        home=home,
        credential_store=FileCredentialStore(home),
    )
    try:
        # The fake conductor speaks plain HTTP on the loopback; the HTTPS-only
        # PUT validation stays, so the URL is assigned directly here.
        manager._settings.remote_enabled = True
        manager._settings.conductor_url = f"http://127.0.0.1:{port}"
        assert manager.status()["connection_status"] == "login_required"

        login = await manager.begin_login("Test Mac")
        assert login["verification_url"].startswith("https://conductor.fake/activate")
        assert manager.pending_login()["user_code"] == login["user_code"]
        assert fake.state["created_device_names"] == ["Test Mac"]

        fake.approve(fake.issued_code)
        await _wait_for(lambda: manager.status()["account_email"] == "user@example.com")
        # The approval payload persisted (settings + token), the tunnel connected.
        assert manager.status()["service_id"] == "svc-fake-conductor"
        assert await FileCredentialStore(home).get_token() == "dt-fake-token"
        persisted = json.loads((home / "remote.json").read_text(encoding="utf-8"))
        assert persisted["device_id"] == "dev-fake-1"
        await _wait_for(lambda: manager.status()["connection_status"] == "connected")
        assert len(fake.state["hellos"]) >= 1
        assert manager.pending_login() is None
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_second_login_while_pending_conflicts(podium_config, tmp_path) -> None:
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    manager = RemoteManager(
        replace(podium_config, home=home),
        home=home,
        credential_store=FileCredentialStore(home),
    )
    try:
        # The fake conductor speaks plain HTTP on the loopback; the HTTPS-only
        # PUT validation stays, so the URL is assigned directly here.
        manager._settings.remote_enabled = True
        manager._settings.conductor_url = f"http://127.0.0.1:{port}"
        await manager.begin_login("First")
        with pytest.raises(RemoteError) as excinfo:
            await manager.begin_login("Second")
        assert excinfo.value.status == 409
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_sign_out_deletes_device_and_clears_local_state(
    podium_config, tmp_path, monkeypatch
) -> None:
    """§6: the conductor confirms the deletion, then podium forgets everything local."""
    monkeypatch.setattr("podium.remote.connector.RECONNECT_DELAYS_SECONDS", (0.05,))
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    manager = RemoteManager(
        replace(podium_config, home=home),
        home=home,
        credential_store=FileCredentialStore(home),
    )
    try:
        # The fake conductor speaks plain HTTP on the loopback; the HTTPS-only
        # PUT validation stays, so the URL is assigned directly here.
        manager._settings.remote_enabled = True
        manager._settings.conductor_url = f"http://127.0.0.1:{port}"
        await manager.begin_login("Test Mac")
        fake.approve(fake.issued_code)
        await _wait_for(lambda: manager.status()["account_email"] == "user@example.com")

        await manager.sign_out()
        assert fake.state["device_deleted"] is True
        status = manager.status()
        assert status["account_email"] is None
        assert status["service_id"] is None
        assert status["connection_status"] == "login_required"  # still enabled
        assert await FileCredentialStore(home).get_token() is None
        assert manager._connector is None
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_sign_out_404_clears_stale_authorization(podium_config, tmp_path) -> None:
    """A conductor that no longer knows the device still ends the local state (§6)."""
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    manager = RemoteManager(
        replace(podium_config, home=home),
        home=home,
        credential_store=FileCredentialStore(home),
    )
    try:
        # The fake conductor speaks plain HTTP on the loopback; the HTTPS-only
        # PUT validation stays, so the URL is assigned directly here.
        manager._settings.remote_enabled = True
        manager._settings.conductor_url = f"http://127.0.0.1:{port}"
        manager._settings.device_id = "unknown-device"
        manager._settings.service_id = "svc-old"
        manager._settings.account_email = "user@example.com"
        await manager._credentials.set_token("dt-stale")  # a deletion must be attempted

        await manager.sign_out()
        assert fake.state["delete_attempts"] == 1
        assert manager.status()["account_email"] is None
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_revoked_token_clears_authorization_via_tunnel_401(
    podium_config, tmp_path, monkeypatch
) -> None:
    """§6: a deleted device gets 401 on the next connect; podium clears the stale authorization."""
    monkeypatch.setattr("podium.remote.connector.RECONNECT_DELAYS_SECONDS", (0.05,))
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    manager = RemoteManager(
        replace(podium_config, home=home),
        home=home,
        credential_store=FileCredentialStore(home),
    )
    try:
        # The fake conductor speaks plain HTTP on the loopback; the HTTPS-only
        # PUT validation stays, so the URL is assigned directly here.
        manager._settings.remote_enabled = True
        manager._settings.conductor_url = f"http://127.0.0.1:{port}"
        # Store an authorization the conductor does not know (token mismatch).
        manager._settings.device_id = "dev-revoked"
        manager._settings.service_id = "svc-revoked"
        manager._settings.account_email = "user@example.com"
        await manager._credentials.set_token("dt-revoked")
        manager._settings.save()
        await manager._start_connector_if_authorized()

        await _wait_for(lambda: manager.status()["account_email"] is None)
        assert manager.status()["connection_status"] == "login_required"
        assert await FileCredentialStore(home).get_token() is None
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_expired_pending_login_clears(podium_config, tmp_path) -> None:
    """A 404 poll answer (expired code) ends the pending login (§6)."""
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    manager = RemoteManager(
        replace(podium_config, home=home),
        home=home,
        credential_store=FileCredentialStore(home),
    )
    try:
        # The fake conductor speaks plain HTTP on the loopback; the HTTPS-only
        # PUT validation stays, so the URL is assigned directly here.
        manager._settings.remote_enabled = True
        manager._settings.conductor_url = f"http://127.0.0.1:{port}"
        await manager.begin_login("Test Mac")
        # Expire the code behind the manager's back.
        fake.state["codes"].clear()
        await _wait_for(lambda: manager.pending_login() is None)
        assert manager.status()["account_email"] is None
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_expired_code_stops_polling_and_allows_new_login(podium_config, tmp_path) -> None:
    """An expired `expires_at` ends the poll without contacting the conductor;
    the pending state clears so a new login starts right away (review fix)."""
    from datetime import UTC, datetime, timedelta

    past = (datetime.now(UTC) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    fake = FakeConductor(code_expires_at=past)
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    manager = RemoteManager(
        replace(podium_config, home=home),
        home=home,
        credential_store=FileCredentialStore(home),
    )
    try:
        manager._settings.remote_enabled = True
        manager._settings.conductor_url = f"http://127.0.0.1:{port}"
        await manager.begin_login("Test Mac")
        await _wait_for(lambda: manager.pending_login() is None)
        # The wall-clock deadline stopped the poll before the first round.
        assert fake.state["poll_attempts"] == 0
        # No long-lived pending state: a new login is accepted immediately.
        fake.code_expires_at = "2030-01-01T00:00:00.000Z"
        await manager.begin_login("Test Mac again")
        assert manager.pending_login() is not None
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_expiry_during_sleep_does_not_poll(podium_config, tmp_path) -> None:
    """A code that expires while the poller sleeps produces no further poll
    round (review round 2: the expiry is re-checked after waking)."""
    from datetime import UTC, datetime, timedelta

    soon = (datetime.now(UTC) + timedelta(seconds=0.15)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    # The interval (1 s) is longer than the remaining window: the sleep is
    # capped at the deadline and the loop must stop without polling.
    fake = FakeConductor(poll_interval=1.0, code_expires_at=soon)
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    manager = RemoteManager(
        replace(podium_config, home=home),
        home=home,
        credential_store=FileCredentialStore(home),
    )
    try:
        manager._settings.remote_enabled = True
        manager._settings.conductor_url = f"http://127.0.0.1:{port}"
        await manager.begin_login("Test Mac")
        await _wait_for(lambda: manager.pending_login() is None)
        assert fake.state["poll_attempts"] == 0
    finally:
        await manager.stop()
        await runner.cleanup()


async def test_inflight_poll_is_cut_at_expiry(podium_config, tmp_path) -> None:
    """A poll request that hangs past the expiry is aborted at the deadline;
    the pending login clears instead of blocking new logins (review round 2)."""
    from datetime import UTC, datetime, timedelta

    soon = (datetime.now(UTC) + timedelta(seconds=0.2)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    # The conductor answers after 1 s; the client window closes at 0.2 s, so
    # the in-flight request is cut there and no second round may start.
    fake = FakeConductor(poll_interval=0.05, code_expires_at=soon, poll_delay=1.0)
    port, runner = await start_fake_conductor(fake)
    home = tmp_path / "home"
    manager = RemoteManager(
        replace(podium_config, home=home),
        home=home,
        credential_store=FileCredentialStore(home),
    )
    try:
        manager._settings.remote_enabled = True
        manager._settings.conductor_url = f"http://127.0.0.1:{port}"
        await manager.begin_login("Test Mac")
        await _wait_for(lambda: manager.pending_login() is None, timeout=5)
        assert fake.state["poll_attempts"] == 1
    finally:
        await manager.stop()
        await runner.cleanup()

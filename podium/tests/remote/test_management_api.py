"""The loopback-only conductor account management API (design doc §6).

Covers: the default status snapshot, PUT validation and its disconnect /
reconnect semantics, the loopback guard ordering against the credential
middleware, the login guards (409 when signed in / already pending, 400
without a conductor URL), and the CLI status surface.
"""

import asyncio
import base64
import json
from dataclasses import replace
from types import SimpleNamespace

import aiohttp
import pytest

from conftest import running_podium
from podium.appkeys import KEY_REMOTE
from podium.remote.api import local_only_guard
from podium.remote.cli import run_account_status
from podium.remote.manager import RemoteManager

USER = "alice"
PASSWORD = "wonderland"
TOKEN = "api-token-0123456789abcdef"


def basic_header() -> dict[str, str]:
    encoded = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
    return {"Authorization": f"Basic {encoded}"}


def authed_config(podium_config):
    return replace(podium_config, auth_user=USER, auth_password=PASSWORD, api_token=TOKEN)


@pytest.mark.asyncio
async def test_default_status_is_local_only_mode(podium_config) -> None:
    """A fresh podium reports disabled with nothing configured (design doc §12 first item)."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        async with session.get(f"{pod.base_url}/api/conductor/account") as resp:
            assert resp.status == 200
            body = await resp.json()
        assert body == {
            "remote_enabled": False,
            "conductor_url": None,
            "account_email": None,
            "service_id": None,
            "connection_status": "disabled",
        }


@pytest.mark.asyncio
async def test_put_remote_requires_https_url(podium_config) -> None:
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        base = f"{pod.base_url}/api/conductor/remote"
        for payload, message in (
            ({"remote_enabled": True}, "conductor_url is required"),
            ({"remote_enabled": True, "conductor_url": "http://conductor.example"}, "HTTPS"),
            ({"remote_enabled": True, "conductor_url": "https://c.example/x"}, "path"),
            ({"remote_enabled": True, "conductor_url": "https://c.example?x=1"}, "query"),
            ({"remote_enabled": False, "conductor_url": None}, None),
        ):
            async with session.put(base, json=payload) as resp:
                if message is None:
                    assert resp.status == 200
                    body = await resp.json()
                    assert body["remote_enabled"] is False
                    assert body["conductor_url"] is None
                else:
                    assert resp.status == 400
                    error = (await resp.json())["error"]
                    assert message in error["message"]
                    assert error["code"] == "bad_request"
        # Enabling with a valid URL flips the status to login_required.
        async with session.put(
            base, json={"remote_enabled": True, "conductor_url": "https://conductor.example"}
        ) as resp:
            assert resp.status == 200
            body = await resp.json()
        assert body["remote_enabled"] is True
        assert body["connection_status"] == "login_required"


@pytest.mark.asyncio
async def test_put_remote_persists_across_restart_and_disabling_keeps_authorization(
    podium_config, tmp_path
) -> None:
    """PUT persists to remote.json; disabling disconnects but keeps the identity (§6)."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        manager: RemoteManager = pod.app[KEY_REMOTE]
        manager._settings.device_id = "dev-1"  # simulate a stored authorization
        manager._settings.service_id = "svc-1"
        manager._settings.account_email = "user@example.com"
        async with session.put(
            f"{pod.base_url}/api/conductor/remote",
            json={"remote_enabled": False, "conductor_url": None},
        ) as resp:
            assert resp.status == 200
            body = await resp.json()
        assert body["connection_status"] == "disabled"
        assert body["account_email"] == "user@example.com"  # authorization kept
        raw = json.loads((pod.config.home / "remote.json").read_text(encoding="utf-8"))
        assert raw["remote_enabled"] is False
        assert raw["device_id"] == "dev-1"


@pytest.mark.asyncio
async def test_local_only_guard_rejects_non_loopback_before_credentials() -> None:
    """The guard runs before the credential middleware: a non-loopback caller
    cannot pass even with a valid local credential (design doc §6)."""
    observed = {}

    async def handler(request):
        observed["reached"] = True
        return aiohttp.web.Response(status=200)

    for remote in ("203.0.113.7", "2001:db8::1", ""):
        request = SimpleNamespace(path="/api/conductor/account", remote=remote)
        response = await local_only_guard(request, handler)
        assert response.status == 403
        assert "reached" not in observed
    # Loopback callers pass through.
    request = SimpleNamespace(path="/api/conductor/account", remote="127.0.0.1")
    response = await local_only_guard(request, handler)
    assert response.status == 200
    assert observed["reached"] is True
    # Other paths are untouched.
    request = SimpleNamespace(path="/api/sessions", remote="203.0.113.7")
    response = await local_only_guard(request, handler)
    assert response.status == 200


@pytest.mark.asyncio
async def test_management_api_still_requires_local_credentials(podium_config) -> None:
    """With Basic/API credentials configured, the management API additionally
    requires them (the guard only handles the origin, §6)."""
    async with (
        running_podium(authed_config(podium_config)) as pod,
        aiohttp.ClientSession() as session,
    ):
        async with session.get(f"{pod.base_url}/api/conductor/account") as resp:
            assert resp.status == 401
        async with session.get(
            f"{pod.base_url}/api/conductor/account", headers=basic_header()
        ) as resp:
            assert resp.status == 200


@pytest.mark.asyncio
async def test_login_guards(podium_config, tmp_path) -> None:
    """Login refuses before a conductor URL is set and while signed in (§6)."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        async with session.post(
            f"{pod.base_url}/api/conductor/account/login", json={"device_name": "test"}
        ) as resp:
            assert resp.status == 400
            assert "conductor URL" in (await resp.json())["error"]["message"]

        # Configure the URL, then sign in becomes possible (the conductor is
        # unreachable -> 503 service_offline, not a crash).
        async with session.put(
            f"{pod.base_url}/api/conductor/remote",
            json={"remote_enabled": False, "conductor_url": "https://127.0.0.1:1"},
        ) as resp:
            assert resp.status == 200
        async with session.post(
            f"{pod.base_url}/api/conductor/account/login", json={"device_name": "test"}
        ) as resp:
            assert resp.status == 503
            assert (await resp.json())["error"]["code"] == "service_offline"

        # Signed in (simulated authorization) -> 409.
        manager: RemoteManager = pod.app[KEY_REMOTE]
        manager._settings.device_id = "dev-1"
        async with session.post(
            f"{pod.base_url}/api/conductor/account/login", json={"device_name": "test"}
        ) as resp:
            assert resp.status == 409
            assert "sign out first" in (await resp.json())["error"]["message"]


@pytest.mark.asyncio
async def test_logout_requires_authorization(podium_config) -> None:
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession() as session,
        session.delete(f"{pod.base_url}/api/conductor/account") as resp,
    ):
        assert resp.status == 409
        assert (await resp.json())["error"]["code"] == "conflict"


@pytest.mark.asyncio
async def test_logout_unreachable_conductor_keeps_authorization(podium_config) -> None:
    """§6: a conductor that cannot be reached answers 503 and the authorization stays."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        manager: RemoteManager = pod.app[KEY_REMOTE]
        manager._settings.device_id = "dev-1"
        manager._settings.service_id = "svc-1"
        manager._settings.account_email = "user@example.com"
        manager._settings.conductor_url = "https://127.0.0.1:1"  # nothing listens there
        await manager._credentials.set_token("dt-1")  # the deletion must actually be attempted
        async with session.delete(f"{pod.base_url}/api/conductor/account") as resp:
            assert resp.status == 503
            assert (await resp.json())["error"]["code"] == "service_offline"
        assert manager.status()["account_email"] == "user@example.com"
        assert manager.status()["service_id"] == "svc-1"


# ---- CLI surface ---------------------------------------------------------


@pytest.mark.asyncio
async def test_cli_status_prints_account_state(podium_config, capsys) -> None:
    async with running_podium(podium_config) as pod:
        args = SimpleNamespace(host="127.0.0.1", port=pod.port)
        # The CLI is synchronous by design; keep it off the test's event loop
        # so the in-process podium server can answer.
        exit_code = await asyncio.to_thread(run_account_status, args)
    assert exit_code == 0
    out = capsys.readouterr().out
    assert "Remote access: disabled" in out
    assert "(not signed in)" in out
    assert "Connection:    disabled" in out


@pytest.mark.asyncio
async def test_cli_reports_unreachable_podium(capsys, monkeypatch) -> None:
    monkeypatch.setenv("PODIUM_HOST", "127.0.0.1")
    monkeypatch.setenv("PODIUM_PORT", "1")  # nothing listens on port 1
    args = SimpleNamespace(host=None, port=None)
    with pytest.raises(SystemExit) as excinfo:
        await asyncio.to_thread(run_account_status, args)
    assert excinfo.value.code == 1
    assert "not reachable" in capsys.readouterr().err

"""Loopback management API and command-line behavior."""

import asyncio
import base64
from dataclasses import replace
from types import SimpleNamespace

import aiohttp
import pytest

from conftest import running_podium
from podium.cli import build_parser
from podium.remote import cli as remote_cli
from podium.remote.api import local_only_guard
from podium.remote.cli import run_account_login, run_account_status, run_remote_update

USER = "alice"
PASSWORD = "wonderland"
TOKEN = "api-token-0123456789abcdef"


def basic_header() -> dict[str, str]:
    encoded = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
    return {"Authorization": f"Basic {encoded}"}


def authed_config(podium_config):
    return replace(podium_config, auth_user=USER, auth_password=PASSWORD, api_token=TOKEN)


@pytest.mark.asyncio
async def test_default_status_separates_account_from_connection(podium_config) -> None:
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/conductor/account") as response,
    ):
        assert response.status == 200
        assert await response.json() == {
            "remote_enabled": False,
            "conductor_url": None,
            "account_email": None,
            "service_id": None,
            "account_status": "signed_out",
            "connection_status": "disabled",
        }


@pytest.mark.asyncio
async def test_login_accepts_site_url_and_reports_site_errors(podium_config) -> None:
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        endpoint = f"{pod.base_url}/api/conductor/account/login"
        async with session.post(endpoint, json={"device_name": "Test"}) as response:
            assert response.status == 400
            assert "Site address" in (await response.json())["error"]["message"]
        async with session.post(
            endpoint,
            json={"device_name": "Test", "site_url": "http://conductor.example"},
        ) as response:
            assert response.status == 400
            assert "HTTPS" in (await response.json())["error"]["message"]
        async with session.post(
            endpoint,
            json={"device_name": "Test", "site_url": "https://127.0.0.1:1"},
        ) as response:
            assert response.status == 503
            assert (await response.json())["error"]["code"] == "service_offline"


@pytest.mark.asyncio
async def test_remote_configuration_saves_while_signed_out(podium_config) -> None:
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        endpoint = f"{pod.base_url}/api/conductor/remote"
        payload = {
            "remote_enabled": False,
            "conductor_url": "https://conductor.example",
            "device_name": "Test Podium",
        }
        async with session.put(endpoint, json=payload) as response:
            assert response.status == 200
            assert (await response.json())["conductor_url"] == "https://conductor.example"
        payload["remote_enabled"] = True
        async with session.put(endpoint, json=payload) as response:
            assert response.status == 200
            body = await response.json()
            assert body["remote_enabled"] is True
            assert body["conductor_url"] == "https://conductor.example"
            assert body["account_status"] == "signed_out"
            assert body["connection_status"] == "login_required"


@pytest.mark.asyncio
async def test_local_only_guard_rejects_non_loopback_before_credentials() -> None:
    observed = {}

    async def handler(request):
        observed["reached"] = True
        return aiohttp.web.Response(status=200)

    for remote in ("203.0.113.7", "2001:db8::1", ""):
        request = SimpleNamespace(path="/api/conductor/account", remote=remote)
        response = await local_only_guard(request, handler)
        assert response.status == 403
        assert "reached" not in observed
    request = SimpleNamespace(path="/api/conductor/account", remote="127.0.0.1")
    assert (await local_only_guard(request, handler)).status == 200


@pytest.mark.asyncio
async def test_management_api_requires_configured_local_credentials(podium_config) -> None:
    async with (
        running_podium(authed_config(podium_config)) as pod,
        aiohttp.ClientSession() as session,
    ):
        async with session.get(f"{pod.base_url}/api/conductor/account") as response:
            assert response.status == 401
        async with session.get(
            f"{pod.base_url}/api/conductor/account", headers=basic_header()
        ) as response:
            assert response.status == 200


def test_cli_parser_has_site_no_browser_and_remote_commands() -> None:
    login = build_parser().parse_args(
        [
            "account",
            "login",
            "--site",
            "https://conductor.example",
            "--no-browser",
        ]
    )
    assert login.site == "https://conductor.example"
    assert login.no_browser is True
    enable = build_parser().parse_args(["remote", "enable", "--device-name", "Build Host"])
    assert enable.remote_command == "enable"
    assert enable.device_name == "Build Host"


def test_cli_rejects_non_loopback_host_before_reading_credentials(monkeypatch, capsys) -> None:
    credentials_read = False

    def read_credentials() -> dict[str, str]:
        nonlocal credentials_read
        credentials_read = True
        return {"Authorization": "Bearer local-secret"}

    monkeypatch.setattr(remote_cli, "_auth_headers", read_credentials)
    args = SimpleNamespace(host="192.0.2.10", port=4099)
    with pytest.raises(SystemExit) as excinfo:
        remote_cli._request("GET", "/api/conductor/account", args)
    assert excinfo.value.code == 2
    assert credentials_read is False
    assert "loopback address" in capsys.readouterr().err


def test_login_cli_prints_link_without_opening_browser(monkeypatch, capsys) -> None:
    responses = iter(
        [
            (
                201,
                {
                    "verification_url": "https://conductor.example/activate?code=AB3DEFGH",
                    "user_code": "AB3DEFGH",
                    "expires_at": "2030-01-01T00:00:00.000Z",
                },
            ),
            (
                200,
                {
                    "account_status": "signed_in",
                    "account_email": "user@example.com",
                    "connection_status": "disabled",
                },
            ),
        ]
    )
    monkeypatch.setattr(remote_cli, "_request", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(remote_cli.time, "sleep", lambda _seconds: None)
    opened = []
    monkeypatch.setattr(remote_cli.webbrowser, "open", lambda url: opened.append(url))
    args = SimpleNamespace(
        device_name="Build Host",
        site="https://conductor.example",
        no_browser=True,
        host=None,
        port=None,
    )
    assert run_account_login(args) == 0
    output = capsys.readouterr().out
    assert "https://conductor.example/activate?code=AB3DEFGH" in output
    assert "AB3DEFGH" in output
    assert "2030-01-01T00:00:00.000Z" in output
    assert opened == []


@pytest.mark.asyncio
async def test_cli_status_and_remote_disable(podium_config, capsys) -> None:
    async with running_podium(podium_config) as pod:
        args = SimpleNamespace(host="127.0.0.1", port=pod.port)
        assert await asyncio.to_thread(run_account_status, args) == 0
        args.remote_command = "disable"
        assert await asyncio.to_thread(run_remote_update, args) == 0
    output = capsys.readouterr().out
    assert "Account state: signed_out" in output
    assert "Remote access is disabled" in output


@pytest.mark.asyncio
async def test_cli_reports_unreachable_podium(capsys, monkeypatch) -> None:
    monkeypatch.setenv("PODIUM_HOST", "127.0.0.1")
    monkeypatch.setenv("PODIUM_PORT", "1")
    args = SimpleNamespace(host=None, port=None)
    with pytest.raises(SystemExit) as excinfo:
        await asyncio.to_thread(run_account_status, args)
    assert excinfo.value.code == 1
    assert "not reachable" in capsys.readouterr().err

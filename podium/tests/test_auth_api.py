"""External API auth matrix tests (D5 / §8.1, design doc §10 S2).

Covers: Basic right/wrong, Bearer right/wrong, ?token= query parameter, pass-through when no credentials
are configured, health never authed, the 401 shape with the WWW-Authenticate hint, and that internal
endpoints still accept only the turn token after external credentials are configured (the double layer is
unaffected by external credentials).
"""

import base64
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_session, running_podium

USER = "alice"
PASSWORD = "wonderland"
TOKEN = "api-token-0123456789abcdef"


def basic_header(user: str, password: str) -> dict[str, str]:
    """Build a Basic auth header (aiohttp.BasicAuth is deprecated; manual encoding is equivalent)."""
    encoded = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {encoded}"}


def authed_config(podium_config):
    """A config with both Basic and an API token configured."""
    return replace(podium_config, auth_user=USER, auth_password=PASSWORD, api_token=TOKEN)


@pytest.mark.asyncio
async def test_no_credentials_all_pass(podium_config) -> None:
    """With no credentials configured, all external requests pass (including writes)."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        async with session.get(f"{pod.base_url}/api/sessions") as resp:
            assert resp.status == 200
        async with session.post(f"{pod.base_url}/api/sessions", json={}) as resp:
            assert (
                resp.status == 400
            )  # parameter validation error, not 401 (the request reached the business layer)


@pytest.mark.asyncio
async def test_health_never_authenticated(podium_config) -> None:
    """health is never authed: it passes even with credentials configured; wrong credentials still answer 200."""
    async with (
        running_podium(authed_config(podium_config)) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/health") as resp,
    ):
        assert resp.status == 200
        async with session.get(
            f"{pod.base_url}/api/health",
            headers={"Authorization": "Bearer wrong"},
        ) as resp:
            assert resp.status == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"headers": basic_header(USER, PASSWORD)}, 200),  # Basic correct
        ({"headers": basic_header(USER, "wrong")}, 401),  # Basic wrong password
        ({"headers": basic_header("mallory", PASSWORD)}, 401),  # Basic wrong username
        ({"headers": {"Authorization": f"Bearer {TOKEN}"}}, 200),  # Bearer correct
        ({"headers": {"Authorization": "Bearer wrong"}}, 401),  # Bearer wrong
        ({"headers": {"Authorization": "Basic !not-base64!"}}, 401),  # Basic malformed
        ({}, 401),  # no credentials
        (
            {"params": {"token": TOKEN}},
            200,
        ),  # ?token= query parameter (same origin as the WebSocket case)
        ({"params": {"token": "wrong"}}, 401),  # ?token= wrong
    ],
)
async def test_auth_matrix(podium_config, kwargs, expected) -> None:
    """Auth matrix: Basic / Bearer / query token / no credentials; any single pass admits the request."""
    async with (
        running_podium(authed_config(podium_config)) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/sessions", **kwargs) as resp,
    ):
        assert resp.status == expected


@pytest.mark.asyncio
async def test_401_shape_and_www_authenticate(podium_config) -> None:
    """Unified 401 error shape; with Basic configured it carries the WWW-Authenticate hint."""
    async with (
        running_podium(authed_config(podium_config)) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/sessions") as resp,
    ):
        assert resp.status == 401
        body = await resp.json()
        assert body["error"]["code"] == "unauthorized"
        assert resp.headers.get("WWW-Authenticate", "").startswith("Basic ")
    # only a token without Basic -> no WWW-Authenticate
    token_only = replace(podium_config, api_token=TOKEN)
    async with (
        running_podium(token_only) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/sessions") as resp,
    ):
        assert resp.status == 401
        assert "WWW-Authenticate" not in resp.headers


@pytest.mark.asyncio
async def test_basic_only_and_token_only_configs(podium_config) -> None:
    """Basic-only (an invalid token still passes) and token-only (invalid Basic still passes) take effect independently."""
    basic_only = replace(podium_config, auth_user=USER, auth_password=PASSWORD)
    async with running_podium(basic_only) as pod, aiohttp.ClientSession() as session:
        async with session.get(
            f"{pod.base_url}/api/sessions", headers=basic_header(USER, PASSWORD)
        ) as resp:
            assert resp.status == 200
        async with session.get(
            f"{pod.base_url}/api/sessions",
            headers={"Authorization": f"Bearer {TOKEN}"},
        ) as resp:
            assert resp.status == 401  # no token configured -> Bearer does not pass

    token_only = replace(podium_config, api_token=TOKEN)
    async with running_podium(token_only) as pod, aiohttp.ClientSession() as session:
        async with session.get(
            f"{pod.base_url}/api/sessions",
            headers={"Authorization": f"Bearer {TOKEN}"},
        ) as resp:
            assert resp.status == 200
        async with session.get(
            f"{pod.base_url}/api/sessions", headers=basic_header(USER, PASSWORD)
        ) as resp:
            assert resp.status == 401  # no Basic configured -> Basic does not pass


@pytest.mark.asyncio
async def test_internal_endpoints_unaffected_by_external_credentials(podium_config) -> None:
    """With external credentials configured, internal endpoints still accept only the turn token (the D15/D16 double layer is unaffected)."""
    async with running_podium(authed_config(podium_config)) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        url = f"{pod.base_url}/sessions/{session_id}/providers/fake/binding"
        async with aiohttp.ClientSession() as session:
            # external credentials (Basic / external token) do not count as the internal token -> 401
            async with session.get(url, headers=basic_header(USER, PASSWORD)) as resp:
                assert resp.status == 401
            async with session.get(url, headers={"Authorization": f"Bearer {TOKEN}"}) as resp:
                assert resp.status == 401
            # turn token -> admitted
            async with session.get(url, headers={"Authorization": f"Bearer {ctx.token}"}) as resp:
                assert (
                    resp.status == 404
                )  # auth passed (the business layer finds no binding -> 404)

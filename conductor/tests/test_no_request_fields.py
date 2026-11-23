"""The no-request-fields guard (design doc §6): endpoints whose contract row
lists no request fields accept an absent body or an empty JSON object and
answer 400 to anything else — an attached field is an unlisted field.
"""

from __future__ import annotations

import pytest
from aiohttp.test_utils import TestClient

from conftest import (
    PASSWORD,
    bearer_headers,
    cookie_headers,
    cookie_origin_headers,
    register_user,
    run_device_authorization,
    start_device_authorization,
)


@pytest.mark.asyncio
async def test_logout_rejects_a_request_body(client: TestClient) -> None:
    """An attached field on the body-less logout endpoint answers 400."""
    cookie = (await register_user(client))[2]
    response = await client.post(
        "/api/conductor/logout",
        json={"unexpected": "field"},
        headers=cookie_origin_headers(cookie),
    )
    assert response.status == 400
    assert (await response.json())["error"]["code"] == "bad_request"


@pytest.mark.asyncio
async def test_logout_accepts_an_empty_object_body(client: TestClient) -> None:
    """`{}` carries no fields, so the request still signs the session out."""
    cookie = (await register_user(client))[2]
    response = await client.post(
        "/api/conductor/logout", json={}, headers=cookie_origin_headers(cookie)
    )
    assert response.status == 204


@pytest.mark.asyncio
async def test_me_and_services_reject_request_bodies(client: TestClient) -> None:
    """GET endpoints with no contract fields refuse an attached body with 400."""
    cookie = (await register_user(client))[2]
    for path in ("/api/conductor/me", "/api/conductor/services"):
        response = await client.get(path, json={"unexpected": True}, headers=cookie_headers(cookie))
        assert response.status == 400
        assert (await response.json())["error"]["code"] == "bad_request"


@pytest.mark.asyncio
async def test_app_token_revocation_rejects_a_request_body(client: TestClient) -> None:
    """The body guard runs before the revocation: 400, and the token survives."""
    await register_user(client)
    response = await client.post(
        "/api/conductor/app-tokens", json={"email": "user@example.com", "password": PASSWORD}
    )
    assert response.status == 201
    token = (await response.json())["token"]

    rejected = await client.delete(
        "/api/conductor/app-tokens/current",
        json={"unexpected": True},
        headers=bearer_headers(token),
    )
    assert rejected.status == 400
    assert (await rejected.json())["error"]["code"] == "bad_request"

    revoked = await client.delete(
        "/api/conductor/app-tokens/current", headers=bearer_headers(token)
    )
    assert revoked.status == 204


@pytest.mark.asyncio
async def test_device_code_info_rejects_a_request_body(client: TestClient) -> None:
    """The confirmation-page read is a body-less GET; an attached field answers 400."""
    cookie = (await register_user(client))[2]
    _, created = await start_device_authorization(client)
    response = await client.get(
        f"/api/conductor/device-codes/{created['user_code']}",
        json={"unexpected": True},
        headers=cookie_headers(cookie),
    )
    assert response.status == 400
    assert (await response.json())["error"]["code"] == "bad_request"


@pytest.mark.asyncio
async def test_delete_device_rejects_a_request_body(client: TestClient) -> None:
    """A body on the device deletion endpoint answers 400 and deletes nothing."""
    cookie = (await register_user(client))[2]
    payload = await run_device_authorization(client, cookie, device_name="Guard MacBook")
    response = await client.delete(
        f"/api/conductor/devices/{payload['device_id']}",
        json={"unexpected": True},
        headers=cookie_origin_headers(cookie),
    )
    assert response.status == 400
    assert (await response.json())["error"]["code"] == "bad_request"

    listing = await client.get("/api/conductor/services", headers=cookie_headers(cookie))
    assert len((await listing.json())["items"]) == 1  # the service is untouched

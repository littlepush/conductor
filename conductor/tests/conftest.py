"""conductor service test fixtures and account helpers.

- service_config: an isolated Config on a temporary data directory with a
  fixed public origin so Origin checks are deterministic;
- client: an in-process aiohttp TestClient running the real app (real SQLite
  database, real rate-limit transactions);
- account helpers: register/login through the public API, extract the session
  cookie, build Cookie/Bearer/Origin headers, and run the full device
  authorization journey.

Usage examples:
    async def test_me(client):
        status, body, cookie = await register_user(client)
        assert status == 201
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import aiohttp
import pytest
import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer

from conductor_service.config import Config
from conductor_service.keys import KEY_CONFIG
from conductor_service.server import create_app

PUBLIC_URL = "https://conductor.example"
PASSWORD = "correct-horse-battery"

# Fixed storage format of design doc §5: YYYY-MM-DDTHH:MM:SS.sssZ.
TIMESTAMP_RE = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$"


@pytest.fixture
def service_config(tmp_path) -> Config:
    """A config with a temporary data directory and a deterministic public origin."""
    return Config(host="127.0.0.1", port=0, home=tmp_path, public_url=PUBLIC_URL)


@pytest_asyncio.fixture
async def client(service_config) -> AsyncIterator[TestClient]:
    """The real app in one process: real SQLite file, real middlewares."""
    async with TestClient(TestServer(create_app(service_config))) as test_client:
        yield test_client


async def register_user(
    client: TestClient,
    email: str = "user@example.com",
    password: str = PASSWORD,
    *,
    with_origin: bool = True,
) -> tuple[int, dict, str | None]:
    """Register an account; returns (status, body, session cookie value)."""
    headers = {"Origin": PUBLIC_URL} if with_origin else None
    response = await client.post(
        "/api/conductor/register", json={"email": email, "password": password}, headers=headers
    )
    body = await response.json()
    return response.status, body, session_cookie(response)


async def login_user(
    client: TestClient, email: str = "user@example.com", password: str = PASSWORD
) -> tuple[int, dict, str | None]:
    """Log in through the public API; returns (status, body, session cookie value)."""
    response = await client.post(
        "/api/conductor/login",
        json={"email": email, "password": password},
        headers={"Origin": PUBLIC_URL},
    )
    body = await response.json()
    return response.status, body, session_cookie(response)


def session_cookie(response: aiohttp.ClientResponse) -> str | None:
    """The conductor_session value of a Set-Cookie header (None when not set)."""
    for raw in response.headers.getall("Set-Cookie", []):
        first = raw.split(";", 1)[0]
        name, _, value = first.partition("=")
        if name.strip() == "conductor_session":
            return value
    return None


def cookie_headers(token: str) -> dict[str, str]:
    """Plain Cookie header (GET requests need no Origin)."""
    return {"Cookie": f"conductor_session={token}"}


def cookie_origin_headers(token: str) -> dict[str, str]:
    """Cookie + Origin headers for state-changing browser requests."""
    return {"Cookie": f"conductor_session={token}", "Origin": PUBLIC_URL}


def bearer_headers(token: str) -> dict[str, str]:
    """The iOS / podium bearer credential header."""
    return {"Authorization": f"Bearer {token}"}


async def start_device_authorization(
    client: TestClient, device_name: str = "Study MacBook"
) -> tuple[int, dict]:
    """Ask for a device code pair through the public API."""
    response = await client.post("/api/conductor/device-codes", json={"device_name": device_name})
    return response.status, await response.json()


async def approve_device(client: TestClient, cookie_token: str, user_code: str) -> tuple[int, dict]:
    """Approve a pending code through the public API (signed-in browser step)."""
    response = await client.post(
        "/api/conductor/device-codes/approve",
        json={"user_code": user_code},
        headers=cookie_origin_headers(cookie_token),
    )
    body = {}
    if response.status != 204:
        body = await response.json()
    return response.status, body


async def poll_device(client: TestClient, device_code: str) -> tuple[int, dict]:
    """Poll a device code through the public API (podium step)."""
    response = await client.post(
        "/api/conductor/device-codes/poll", json={"device_code": device_code}
    )
    return response.status, await response.json()


async def run_device_authorization(
    client: TestClient,
    cookie_token: str,
    device_name: str = "Study MacBook",
) -> dict:
    """The full journey: create -> approve -> poll until approved; returns the poll payload."""
    _, created = await start_device_authorization(client, device_name)
    status, _ = await approve_device(client, cookie_token, created["user_code"])
    assert status == 204, f"approve failed: {status}"
    for _ in range(10):
        status, payload = await poll_device(client, created["device_code"])
        if status == 200 and payload.get("status") == "approved":
            return payload
        await asyncio.sleep(0)
    raise AssertionError("device authorization never reached approved")


async def set_rows_expired(client: TestClient, table: str, key_column: str, key_value) -> None:
    """Push a row's expiry into the past through a separate SQLite connection (WAL allows this)."""
    import aiosqlite

    db_path = client.app[KEY_CONFIG].db_path
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            f"UPDATE {table} SET expires_at = '2000-01-01T00:00:00.000Z' WHERE {key_column} = ?",
            (key_value,),
        )
        await db.commit()

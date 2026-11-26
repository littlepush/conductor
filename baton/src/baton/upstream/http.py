"""Http module."""

from __future__ import annotations

import asyncio

import httpx

PUT_RETRIES = 3
PUT_BACKOFF_SECONDS = 0.2

HTTP_RETRIES = 3


def auth_header(token: str | None) -> dict[str, str]:
    """Auth header."""
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}


class BindingHttpError(Exception):
    """Binding Http Error."""


def binding_path(session_id: str, provider: str, conversation: str = "main") -> str:
    """Binding path."""
    if conversation == "main":
        return f"/sessions/{session_id}/providers/{provider}/binding"
    return f"/sessions/{session_id}/providers/{provider}/conversations/{conversation}/binding"


class BindingClient:
    """Binding Client."""

    def __init__(
        self, server_url: str, timeout: float = 5.0, auth_token: str | None = None
    ) -> None:
        self._base = server_url.rstrip("/")
        self._timeout = timeout
        self._headers = auth_header(auth_token)

    async def get(self, session_id: str, provider: str, conversation: str = "main") -> str | None:
        """Get."""
        url = self._base + binding_path(session_id, provider, conversation)
        last_error: Exception | None = None
        for attempt in range(HTTP_RETRIES):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.get(url, headers=self._headers)
                if resp.status_code == 200:
                    data = resp.json()
                    agent_session_id = data.get("agent_session_id")
                    return str(agent_session_id) if agent_session_id is not None else None
                if resp.status_code == 404:
                    return None
                raise BindingHttpError(
                    f"binding query got an unexpected response: HTTP {resp.status_code}"
                )
            except (httpx.HTTPError, BindingHttpError) as exc:
                last_error = exc
                if attempt < HTTP_RETRIES - 1:
                    await asyncio.sleep(0.05 * (attempt + 1))
        raise BindingHttpError(f"binding query failed: {last_error}")

    async def put(
        self, session_id: str, provider: str, agent_session_id: str, conversation: str = "main"
    ) -> bool:
        """Put."""
        url = self._base + binding_path(session_id, provider, conversation)
        for attempt in range(PUT_RETRIES):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.put(
                        url,
                        json={"agent_session_id": agent_session_id},
                        headers=self._headers,
                    )
                if resp.status_code == 204:
                    return True
            except httpx.HTTPError:
                pass
            if attempt < PUT_RETRIES - 1:
                await asyncio.sleep(PUT_BACKOFF_SECONDS * (attempt + 1))
        return False

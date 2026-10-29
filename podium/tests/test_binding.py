"""binding HTTP endpoint tests (protocol §4, design doc §10 S1).

Covers: GET 200 / 404, PUT 204 (body validation 400), **still there after a restart (persistence)**,
frozen protocol path shape (no /api prefix). The auth matrix (loopback + token) is covered in
test_auth.py; here every request carries a correct token to exercise the business semantics.
"""

import aiohttp
import pytest

from conftest import make_session, running_podium


def binding_url(base: str, session_id: str, provider: str = "fake") -> str:
    return f"{base}/sessions/{session_id}/providers/{provider}/binding"


@pytest.mark.asyncio
async def test_binding_get_200_and_404(podium_config) -> None:
    """GET: hit answers 200 {"agent_session_id"}; miss answers 404."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        headers = {"Authorization": f"Bearer {ctx.token}"}
        await pod.store.put_binding(session_id, "fake", "sess_abc", "2026-10-16T00:00:00.000Z")
        async with aiohttp.ClientSession() as session:
            async with session.get(binding_url(pod.base_url, session_id), headers=headers) as resp:
                assert resp.status == 200
                assert (await resp.json())["agent_session_id"] == "sess_abc"
            # a different provider -> not found (the key includes the provider)
            async with session.get(
                binding_url(pod.base_url, session_id, provider="other"), headers=headers
            ) as resp:
                assert resp.status == 404
                body = await resp.json()
                assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_binding_put_204_and_body_validation(podium_config) -> None:
    """PUT: body {"agent_session_id"} -> 204 (overwrite); missing field / non-JSON body -> 400."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        headers = {"Authorization": f"Bearer {ctx.token}"}
        url = binding_url(pod.base_url, session_id)
        async with aiohttp.ClientSession() as session:
            async with session.put(
                url, json={"agent_session_id": "sess_1"}, headers=headers
            ) as resp:
                assert resp.status == 204
            async with session.put(
                url, json={"agent_session_id": "sess_2"}, headers=headers
            ) as resp:
                assert resp.status == 204
            assert await pod.store.get_binding(session_id, "fake") == "sess_2"
            # missing field
            async with session.put(url, json={}, headers=headers) as resp:
                assert resp.status == 400
            # non-JSON body
            async with session.put(url, data="not-json", headers=headers) as resp:
                assert resp.status == 400


@pytest.mark.asyncio
async def test_binding_persists_across_restart(podium_config) -> None:
    """Persistence (one of the protocol's three premises): PUT, restart (a new app on the same home), GET still answers."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        headers = {"Authorization": f"Bearer {ctx.token}"}
        async with (
            aiohttp.ClientSession() as session,
            session.put(
                binding_url(pod.base_url, session_id),
                json={"agent_session_id": "sess_persist"},
                headers=headers,
            ) as resp,
        ):
            assert resp.status == 204

    # restart: same home, a new in-process instance (the turn was reaped with the first instance, open a new in-flight one)
    async with running_podium(podium_config) as pod2:
        ctx = await pod2.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        headers = {"Authorization": f"Bearer {ctx.token}"}
        async with (
            aiohttp.ClientSession() as session,
            session.get(binding_url(pod2.base_url, session_id), headers=headers) as resp,
        ):
            assert resp.status == 200
            assert (await resp.json())["agent_session_id"] == "sess_persist"

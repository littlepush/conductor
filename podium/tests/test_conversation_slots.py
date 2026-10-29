"""Conversation slots (design §4.7, C2), podium-side tests.

Covers (§10 C2 verification rows):
- binding slot path round trip: triple PUT/GET read-write, main-slot compatibility (explicit main
  is equivalent to the existing slot-less path), illegal slot name 400;
- legacy path regression: the slot-less path keeps the main-slot behavior unchanged (detailed matrix in test_binding.py);
- spawn channel readiness: when the ctx carries a slot, argv gains --conversation; by default it is not passed
  (argv stays byte-identical with the old version; multi-slot addressing for orchestration steps is C3).
"""

from __future__ import annotations

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.bus import Bus
from podium.conductor.jobs import JobRunner
from podium.turn_manager import ActiveTurn


async def request(method: str, url: str, **kwargs) -> tuple[int, object]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        body = None
        if resp.content_type == "application/json":
            body = await resp.json()
        return resp.status, body


def auth_headers(ctx) -> dict[str, str]:
    """The D16 turn-level token header for the internal binding endpoint."""
    return {"Authorization": f"Bearer {ctx.token}"}


@pytest.mark.asyncio
async def test_slot_binding_roundtrip(podium_config) -> None:
    """Slot-path PUT -> GET triple read-write; cross-slot and main slot do not leak into each other."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        headers = auth_headers(ctx)
        base = f"http://127.0.0.1:{pod.port}/sessions/{session_id}/providers/fake"
        # slot miss -> 404
        status, _ = await request(
            "GET", f"{base}/conversations/step_archer/binding", headers=headers
        )
        assert status == 404
        # slot write-back -> 204; the read hits
        status, _ = await request(
            "PUT",
            f"{base}/conversations/step_archer/binding",
            json={"agent_session_id": "sess_a"},
            headers=headers,
        )
        assert status == 204
        status, body = await request(
            "GET", f"{base}/conversations/step_archer/binding", headers=headers
        )
        assert status == 200
        assert body["agent_session_id"] == "sess_a"
        # triple isolation: the main slot and other slots do not see this row
        status, _ = await request("GET", f"{base}/binding", headers=headers)
        assert status == 404
        status, _ = await request("GET", f"{base}/conversations/step_cody/binding", headers=headers)
        assert status == 404
        # verify the key directly at the store layer
        assert await pod.store.get_binding(session_id, "fake", "step_archer") == "sess_a"
        assert await pod.store.get_binding(session_id, "fake", "main") is None


@pytest.mark.asyncio
async def test_slot_main_equivalent_to_legacy_path(podium_config) -> None:
    """An explicit main slot is equivalent to the existing slot-less path (same store row)."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        headers = auth_headers(ctx)
        base = f"http://127.0.0.1:{pod.port}/sessions/{session_id}/providers/fake"
        # legacy-path write-back -> the explicit main slot reads the same row
        status, _ = await request(
            "PUT", f"{base}/binding", json={"agent_session_id": "sess_main"}, headers=headers
        )
        assert status == 204
        status, body = await request("GET", f"{base}/conversations/main/binding", headers=headers)
        assert status == 200
        assert body["agent_session_id"] == "sess_main"
        # reverse: slot-path write to main -> the legacy path reads the same row
        status, _ = await request(
            "PUT",
            f"{base}/conversations/main/binding",
            json={"agent_session_id": "sess_m2"},
            headers=headers,
        )
        assert status == 204
        status, body = await request("GET", f"{base}/binding", headers=headers)
        assert status == 200
        assert body["agent_session_id"] == "sess_m2"


@pytest.mark.asyncio
async def test_slot_invalid_name_rejected(podium_config) -> None:
    """An illegal slot name (uppercase / leading digit / illegal characters) -> 400."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        headers = auth_headers(ctx)
        base = f"http://127.0.0.1:{pod.port}/sessions/{session_id}/providers/fake"
        for bad in ("Step", "1step", "a-b"):
            status, body = await request(
                "GET", f"{base}/conversations/{bad}/binding", headers=headers
            )
            assert status == 400
            assert body["error"]["code"] == "bad_request"
            status, _ = await request(
                "PUT",
                f"{base}/conversations/{bad}/binding",
                json={"agent_session_id": "sess_x"},
                headers=headers,
            )
            assert status == 400


@pytest.mark.asyncio
async def test_slot_path_is_internal_requires_token(podium_config) -> None:
    """Slot paths and legacy paths are both internal endpoints: no turn token -> 401 (the C2 new paths do not bypass the protection)."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        base = f"http://127.0.0.1:{pod.port}/sessions/{session_id}/providers/fake"
        status, _ = await request("GET", f"{base}/conversations/step_a/binding")
        assert status == 401
        status, _ = await request(
            "PUT", f"{base}/conversations/step_a/binding", json={"agent_session_id": "s"}
        )
        assert status == 401


@pytest.mark.asyncio
async def test_internal_path_variants_never_reach_handler(podium_config) -> None:
    """Path-variant regression (hardening the internal-endpoint judgment gaps): %2F in-segment encoding / trailing slash / double slash.

    Every variant must answer either 401 (recognized as an internal endpoint, stopped by the token
    protection) or 404 (no route), and must never fall into "external pass-through + handler execution".
    %2F turns into / after decoding, so the internal judgment must be based on the raw path (the auth
    middleware implementation); this test pins that behavior down.
    """
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        root = f"http://127.0.0.1:{pod.port}"
        variants = [
            # %2F in-segment encoding (a slash inside the provider segment): raw path has 7 segments -> internal endpoint -> 401
            f"{root}/sessions/{session_id}/providers/p%2Fx/conversations/main/binding",
            # trailing slash: no route -> 404
            f"{root}/sessions/{session_id}/providers/fake/conversations/main/binding/",
            # double slash: segment misalignment -> 404
            f"{root}//sessions/{session_id}/providers/fake/conversations/main/binding",
            f"{root}/sessions/{session_id}//providers/fake/conversations/main/binding",
            # %2F in the slot segment: the raw path still has 7 segments -> internal endpoint -> 401
            f"{root}/sessions/{session_id}/providers/fake/conversations/step%2Fa/binding",
        ]
        for url in variants:
            status, _ = await request("GET", url)
            assert status in (401, 404), f"{url} -> {status} (must not reach the handler)"
            status, _ = await request("PUT", url, json={"agent_session_id": "sess_x"})
            assert status in (401, 404), f"{url} -> {status} (must not reach the handler)"


def test_is_internal_path_raw_variants() -> None:
    """is_internal_path unit: judgment on the raw (undecoded) path shape.

    Leading/trailing slashes are normalized by strip (still judged internal — no token answers 401, which
    equally satisfies "no external pass-through"); segment-misaligned shapes are not internal endpoints
    (the route 404 covers them).
    """
    from podium.auth import is_internal_path

    assert is_internal_path("/sessions/cs_1/providers/p/conversations/main/binding")
    assert is_internal_path("/sessions/cs_1/providers/p%2Fx/conversations/main/binding")
    assert is_internal_path("/sessions/cs_1/providers/fake/binding")
    # after leading/trailing-slash normalization the binding shape is still an internal endpoint (no token -> 401)
    assert is_internal_path("/sessions/cs_1/providers/fake/binding/")
    assert is_internal_path("//sessions/cs_1/providers/fake/binding")
    # segment-count / in-segment misalignment -> not an internal endpoint (the external branch falls through to a route 404)
    assert not is_internal_path("/sessions/cs_1//providers/fake/binding")
    assert not is_internal_path("/sessions/cs_1/providers/p/x/conversations/main/binding")
    assert not is_internal_path("/api/sessions")


def _make_ctx(conversation: str | None) -> ActiveTurn:
    return ActiveTurn(
        turn_id="tn_t",
        session_id="cs_t",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "hi"}],
        token="t",
        created_at="2026-10-17T00:00:00.000Z",
        conversation=conversation,
    )


def test_spawn_argv_with_conversation() -> None:
    """ctx carries a slot: argv gains --conversation (channel ready; orchestration addressing is C3)."""
    runner = JobRunner(store=None, bus=Bus(), baton_exec="baton")
    argv = runner.build_spawn_argv(_make_ctx("step_archer"))
    assert argv[argv.index("--conversation") + 1] == "step_archer"


def test_spawn_argv_without_conversation_unchanged() -> None:
    """By default it is not passed: argv stays byte-identical with the old version (no --conversation)."""
    runner = JobRunner(store=None, bus=Bus(), baton_exec="baton")
    runner.server_base_url = "http://127.0.0.1:4099"
    argv = runner.build_spawn_argv(_make_ctx(None))
    assert argv == [
        "baton",
        "run",
        "--provider",
        "fake",
        "--session",
        "cs_t",
        "--workdir",
        "/tmp/x",
        "--server-url",
        "http://127.0.0.1:4099",
    ]

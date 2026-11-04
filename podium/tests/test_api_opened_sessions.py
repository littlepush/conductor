"""GET / POST / DELETE /api/opened-sessions tests (2026-11-04: the sidebar "opened" list follows the server).

Covers (api.md §4.6 semantics):
- GET on an empty list -> {items: [], total: 0}; after registrations, the list
  is in descending open order (newest first, the sidebar order);
- POST registers a session as opened and answers {session_id, opened_at};
  re-registering keeps the original opened_at (the list position does not move);
  an unknown session -> 404; a malformed body (non-object / missing / empty
  session_id) -> 400;
- DELETE removes the entry -> 204 (the session itself stays), a repeated DELETE
  -> 404;
- deleting the session via DELETE /api/sessions/{sid} cleans the registration
  together (the cascade of delete_session_cascade).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium

FAKE_BATON = Path(__file__).parent / "fake_baton.py"


def fake_config(podium_config):
    """baton_exec points at the controlled script (no turn is published in this file)."""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        if resp.status == 204:
            return resp.status, {}
        return resp.status, await resp.json()


@pytest.mark.asyncio
async def test_opened_sessions_register_order_re_register_and_remove(podium_config) -> None:
    """Register two sessions: GET lists newest first; re-registering the older one keeps its
    original opened_at (position unchanged); DELETE removes an entry (204) and a repeated
    DELETE is a 404; the session itself survives the removal."""
    async with running_podium(fake_config(podium_config)) as pod:
        base = f"{pod.base_url}/api/opened-sessions"
        sid_a = await make_session(pod.store)
        sid_b = await make_session(pod.store)

        status, body = await http_json("GET", base)
        assert status == 200
        assert body == {"items": [], "total": 0}

        status, body_a = await http_json("POST", base, json={"session_id": sid_a})
        assert status == 200
        assert body_a["session_id"] == sid_a
        assert body_a["opened_at"]
        status, body_b = await http_json("POST", base, json={"session_id": sid_b})
        assert status == 200
        assert body_b["session_id"] == sid_b

        status, body = await http_json("GET", base)
        assert status == 200
        assert body["total"] == 2
        # 晚打开的在上（侧栏顺序）
        assert [item["session_id"] for item in body["items"]] == [sid_b, sid_a]
        assert [item["opened_at"] for item in body["items"]] == [
            body_b["opened_at"],
            body_a["opened_at"],
        ]

        # 重复登记：位置与时间不变（INSERT OR IGNORE）
        status, body_again = await http_json("POST", base, json={"session_id": sid_a})
        assert status == 200
        assert body_again["opened_at"] == body_a["opened_at"]
        status, body = await http_json("GET", base)
        assert [item["session_id"] for item in body["items"]] == [sid_b, sid_a]

        # 移除：204，清单更新；会话本身仍在
        status, _ = await http_json("DELETE", f"{base}/{sid_a}")
        assert status == 204
        status, body = await http_json("GET", base)
        assert [item["session_id"] for item in body["items"]] == [sid_b]
        assert (await pod.store.get_session(sid_a)) is not None
        # 重复移除 -> 404
        status, body = await http_json("DELETE", f"{base}/{sid_a}")
        assert status == 404
        assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_opened_sessions_register_validation(podium_config) -> None:
    """POST validation: an unknown session -> 404 (the registration would point nowhere);
    a non-object body / a missing / empty session_id -> 400."""
    async with running_podium(fake_config(podium_config)) as pod:
        base = f"{pod.base_url}/api/opened-sessions"
        sid = await make_session(pod.store)

        status, body = await http_json("POST", base, json={"session_id": "cs_ghost"})
        assert status == 404
        assert body["error"]["code"] == "not_found"

        status, body = await http_json("POST", base, data=b"[1,2]")
        assert status == 400
        assert body["error"]["code"] == "bad_request"
        status, body = await http_json("POST", base, json={})
        assert status == 400
        status, body = await http_json("POST", base, json={"session_id": "  "})
        assert status == 400
        # 合法会话照常受理
        status, _ = await http_json("POST", base, json={"session_id": sid})
        assert status == 200


@pytest.mark.asyncio
async def test_opened_sessions_cascade_on_session_delete(podium_config) -> None:
    """Deleting the session via DELETE /api/sessions/{sid} cleans the registration together."""
    async with running_podium(fake_config(podium_config)) as pod:
        base = f"{pod.base_url}/api/opened-sessions"
        sid = await make_session(pod.store)
        status, _ = await http_json("POST", base, json={"session_id": sid})
        assert status == 200

        status, _ = await http_json("DELETE", f"{pod.base_url}/api/sessions/{sid}")
        assert status == 204
        status, body = await http_json("GET", base)
        assert body["total"] == 0
        # 登记随会话删除一并清理：再按 sid 移除 -> 404
        status, _ = await http_json("DELETE", f"{base}/{sid}")
        assert status == 404

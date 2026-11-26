"""GET / POST / PUT / DELETE /api/custom-skins tests (api.md §4.8, issue #123).

Covers:
- GET on an empty library -> {items: [], total: 0}; after creates, the list is
  in ascending created order (created first comes first — the appearance-page
  card order stays stable);
- POST answers 201 with the full object (skin_ id, both timestamps, colors
  normalized to lowercase hex); a duplicate name -> 409 skin_exists; name
  comparison is exact (case differences are distinct names);
- invalid name / base_skin / colors -> 400 skin_invalid (missing or extra color
  keys, non-hex values, empty or overlong names, non-string base_skin);
  a non-object body -> 400 bad_request;
- PUT updates a subset of name / base_skin / colors (at least one key, else
  400 bad_request), refreshes updated_at, keeps the id and created_at; a
  rename to a taken name -> 409; an unknown id -> 404;
- DELETE removes the skin -> 204, a repeated DELETE -> 404;
- every effective change broadcasts the §7 server-scope frame
  custom_skins_changed (created / updated / deleted); failed requests send no
  frame.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest

from conftest import open_server_scope_ws, recv_ws_frame, running_podium

FAKE_BATON = Path(__file__).parent / "fake_baton.py"


def fake_config(podium_config):
    """baton_exec points at the controlled script (no turn is published in this file)."""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        if resp.status == 204:
            return resp.status, {}
        return resp.status, await resp.json()


def full_colors() -> dict[str, str]:
    """A legal 16-key colors payload (err-soft carries the 8-digit alpha form)."""
    return {
        "bg-base": "#1D1E18",
        "bg-panel": "#242520",
        "bg-elevated": "#2E2F27",
        "bg-inset": "#161711",
        "border-subtle": "#34352B",
        "border-strong": "#4A493E",
        "text-primary": "#F4F4EE",
        "text-secondary": "#A6A499",
        "text-dim": "#75715E",
        "accent": "#FFD866",
        "accent-soft": "#383115",
        "ok": "#A6E22E",
        "warn": "#FD971F",
        "err": "#F92672",
        "err-soft": "#F926721F",
        "info": "#66D9EF",
    }


@pytest.mark.asyncio
async def test_create_list_order_and_normalization(podium_config) -> None:
    """Create two skins: 201 with the full object (skin_ id, colors lowercased); the list is in
    ascending created order; names differing only in case are distinct (exact comparison)."""
    async with running_podium(fake_config(podium_config)) as pod:
        base = f"{pod.base_url}/api/custom-skins"

        status, body = await http_json("GET", base)
        assert status == 200
        assert body == {"items": [], "total": 0}

        status, first = await http_json(
            "POST", base, json={"name": " Ember ", "colors": full_colors()}
        )
        assert status == 201
        assert first["name"] == "Ember"
        assert first["id"].startswith("skin_")
        assert first["base_skin"] is None
        assert first["created_at"] == first["updated_at"]

        assert first["colors"]["bg-base"] == "#1d1e18"
        assert first["colors"]["err-soft"] == "#f926721f"
        assert set(first["colors"].keys()) == set(full_colors().keys())

        status, second = await http_json(
            "POST", base, json={"name": "ember", "base_skin": "terminal", "colors": full_colors()}
        )
        assert status == 201
        assert second["name"] == "ember"
        assert second["base_skin"] == "terminal"
        assert second["id"] != first["id"]

        status, body = await http_json("GET", base)
        assert status == 200
        assert body["total"] == 2

        assert [item["id"] for item in body["items"]] == [first["id"], second["id"]]
        assert all(item["colors"] == first["colors"] for item in body["items"])


@pytest.mark.asyncio
async def test_create_duplicate_name_and_invalid_bodies(podium_config) -> None:
    """Test that create duplicate name and invalid bodies."""
    async with running_podium(fake_config(podium_config)) as pod:
        base = f"{pod.base_url}/api/custom-skins"
        status, _ = await http_json("POST", base, json={"name": "dusk", "colors": full_colors()})
        assert status == 201

        status, body = await http_json("POST", base, json={"name": "dusk", "colors": full_colors()})
        assert status == 409
        assert body["error"]["code"] == "skin_exists"
        status, _ = await http_json("POST", base, json={"name": "Dusk", "colors": full_colors()})
        assert status == 201

        for bad_name in (None, "", "   ", "x" * 33, 123):
            status, body = await http_json(
                "POST", base, json={"name": bad_name, "colors": full_colors()}
            )
            assert status == 400, f"name={bad_name!r}"
            assert body["error"]["code"] == "skin_invalid"

        status, body = await http_json(
            "POST", base, json={"name": "ok1", "base_skin": 7, "colors": full_colors()}
        )
        assert status == 400
        status, body = await http_json(
            "POST", base, json={"name": "ok1", "base_skin": "x" * 33, "colors": full_colors()}
        )
        assert status == 400

        bad_colors = [
            {k: v for k, v in full_colors().items() if k != "accent"},
            {**full_colors(), "extra": "#000000"},
            {**full_colors(), "accent": "orange"},
            {**full_colors(), "err-soft": "#f9267"},
            {**full_colors(), "accent": "#00ff0080ff"},
            "not-an-object",
        ]
        for bad in bad_colors:
            status, body = await http_json("POST", base, json={"name": "ok2", "colors": bad})
            assert status == 400, f"colors={bad!r}"
            assert body["error"]["code"] == "skin_invalid"

        status, body = await http_json("POST", base, json=[1, 2])
        assert status == 400
        assert body["error"]["code"] == "bad_request"


@pytest.mark.asyncio
async def test_put_update_rules(podium_config) -> None:
    """Test that put update rules."""
    async with running_podium(fake_config(podium_config)) as pod:
        base = f"{pod.base_url}/api/custom-skins"
        status, skin = await http_json(
            "POST", base, json={"name": "glacier", "colors": full_colors()}
        )
        assert status == 201
        status, other = await http_json(
            "POST", base, json={"name": "orchid", "colors": full_colors()}
        )
        assert status == 201

        status, body = await http_json("PUT", f"{base}/{skin['id']}", json={})
        assert status == 400
        assert body["error"]["code"] == "bad_request"
        status, _ = await http_json(
            "PUT", f"{base}/{skin['id']}", json={"colors": {"accent": "#000"}}
        )
        assert status == 400

        status, updated = await http_json(
            "PUT",
            f"{base}/{skin['id']}",
            json={
                "name": "glacier2",
                "base_skin": "nord",
                "colors": {**full_colors(), "accent": "#88C0D0"},
            },
        )
        assert status == 200
        assert updated["id"] == skin["id"]
        assert updated["created_at"] == skin["created_at"]
        assert updated["updated_at"] >= skin["updated_at"]
        assert updated["name"] == "glacier2"
        assert updated["base_skin"] == "nord"
        assert updated["colors"]["accent"] == "#88c0d0"

        assert updated["colors"]["ok"] == skin["colors"]["ok"]

        status, body = await http_json("PUT", f"{base}/{skin['id']}", json={"name": "orchid"})
        assert status == 409
        assert body["error"]["code"] == "skin_exists"

        status, _ = await http_json("PUT", f"{base}/{skin['id']}", json={"name": "glacier2"})
        assert status == 200

        status, body = await http_json("PUT", f"{base}/skin_missing", json={"name": "glacier3"})
        assert status == 404
        assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_delete_rules(podium_config) -> None:
    """Test that delete rules."""
    async with running_podium(fake_config(podium_config)) as pod:
        base = f"{pod.base_url}/api/custom-skins"
        status, skin = await http_json(
            "POST", base, json={"name": "slate", "colors": full_colors()}
        )
        assert status == 201

        status, _ = await http_json("DELETE", f"{base}/{skin['id']}")
        assert status == 204
        status, body = await http_json("GET", base)
        assert status == 200
        assert body["total"] == 0

        status, body = await http_json("DELETE", f"{base}/{skin['id']}")
        assert status == 404
        assert body["error"]["code"] == "not_found"
        status, _ = await http_json("DELETE", f"{base}/skin_missing")
        assert status == 404


@pytest.mark.asyncio
async def test_mutations_broadcast_custom_skins_changed_frames(podium_config) -> None:
    """Test that mutations broadcast custom skins changed frames."""
    async with running_podium(fake_config(podium_config)) as pod:
        base = f"{pod.base_url}/api/custom-skins"
        ws, ws_session = await open_server_scope_ws(pod)
        try:
            status, created = await http_json(
                "POST", base, json={"name": "dusk", "colors": full_colors()}
            )
            assert status == 201
            frame = await recv_ws_frame(ws)
            assert frame == {
                "frame": "custom_skins_changed",
                "action": "created",
                "id": created["id"],
            }

            status, _ = await http_json("PUT", f"{base}/{created['id']}", json={"name": "dusk2"})
            assert status == 200
            frame = await recv_ws_frame(ws)
            assert frame == {
                "frame": "custom_skins_changed",
                "action": "updated",
                "id": created["id"],
            }

            status, _ = await http_json(
                "POST", base, json={"name": "dusk2", "colors": full_colors()}
            )
            assert status == 409
            with pytest.raises(asyncio.TimeoutError):
                await recv_ws_frame(ws, timeout=0.5)

            status, _ = await http_json("DELETE", f"{base}/{created['id']}")
            assert status == 204
            frame = await recv_ws_frame(ws)
            assert frame == {
                "frame": "custom_skins_changed",
                "action": "deleted",
                "id": created["id"],
            }

            status, _ = await http_json("DELETE", f"{base}/{created['id']}")
            assert status == 404
            with pytest.raises(asyncio.TimeoutError):
                await recv_ws_frame(ws, timeout=0.5)
        finally:
            await ws.close()
            await ws_session.close()

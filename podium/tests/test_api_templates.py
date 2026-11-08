"""Template CRUD API tests (design doc §4.5 / §8.2 / api.md "templates" section).

Covers: create (version=1), duplicate name 409, read, 404, update with auto-incrementing version,
delete, list pagination, unified 400 template_invalid on validation failure, 400 on an illegal request body.
"""

from __future__ import annotations

import aiohttp
import pytest

from conftest import running_podium

VALID_BODY = {
    "name": "demo",
    "entry": "a",
    "steps": {
        "a": {
            "provider": "fake",
            "config": "做第一件事",
            "outputs": [{"name": "out", "format": "origin"}],
        }
    },
    "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
}


async def request_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        body = await resp.json()
        return resp.status, body


@pytest.mark.asyncio
async def test_template_crud_roundtrip(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        # create (the server owns version; a version in the request body is ignored)
        status, created = await request_json("POST", base, json={**VALID_BODY, "version": 99})
        assert status == 201
        assert created["version"] == 1
        assert created["body"]["entry"] == "a"
        assert "version" not in created["body"] or created["body"]["version"] == 1
        # duplicate name 409
        status, dup = await request_json("POST", base, json=VALID_BODY)
        assert status == 409
        assert dup["error"]["code"] == "template_exists"
        # read
        status, got = await request_json("GET", f"{base}/demo")
        assert status == 200
        assert got == created
        # update: version auto-increments
        updated_body = {
            **VALID_BODY,
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "改过的指令",
                    "outputs": [{"name": "out", "format": "origin"}],
                }
            },
        }
        status, updated = await request_json("PUT", f"{base}/demo", json=updated_body)
        assert status == 200
        assert updated["version"] == 2
        assert updated["body"]["steps"]["a"]["config"] == "改过的指令"
        # updating a template that does not exist answers 404
        status, _ = await request_json("PUT", f"{base}/ghost", json=updated_body)
        assert status == 404
        # list
        status, listing = await request_json("GET", base)
        assert status == 200
        assert listing["total"] == 1
        assert listing["items"][0]["name"] == "demo"
        # delete and 404
        status, deleted = await request_json("DELETE", f"{base}/demo")
        assert status == 200
        status, _ = await request_json("DELETE", f"{base}/demo")
        assert status == 404
        status, _ = await request_json("GET", f"{base}/demo")
        assert status == 404


@pytest.mark.asyncio
async def test_template_invalid_rejected(podium_config) -> None:
    """Validation failures uniformly answer 400 template_invalid (the violation detail rides along in message)."""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        # blank config
        bad = {
            **VALID_BODY,
            "steps": {"a": {"provider": "fake", "config": "  "}},
        }
        status, body = await request_json("POST", base, json=bad)
        assert status == 400
        assert body["error"]["code"] == "template_invalid"
        assert "config" in body["error"]["message"]
        # otherwise not the last entry
        bad = {
            **VALID_BODY,
            "transitions": [
                {"from": "a", "when": "otherwise", "to": None},
                {"from": "a", "when": {"status": "completed"}, "to": None},
            ],
        }
        status, body = await request_json("POST", base, json=bad)
        assert status == 400
        assert "otherwise" in body["error"]["message"]
        # to points at an unknown step
        bad = {
            **VALID_BODY,
            "transitions": [{"from": "a", "when": "otherwise", "to": "ghost"}],
        }
        status, body = await request_json("POST", base, json=bad)
        assert status == 400
        assert "ghost" in body["error"]["message"]
        # template name with __ prefix
        status, body = await request_json("POST", base, json={**VALID_BODY, "name": "__x"})
        assert status == 400
        # request body not an object / missing name
        status, body = await request_json("POST", base, json=[1])
        assert status == 400
        status, body = await request_json("POST", base, data="not json")
        assert status == 400
        # the update path runs the same validation
        await request_json("POST", base, json=VALID_BODY)
        bad = {
            **VALID_BODY,
            "steps": {"a": {"provider": "fake", "config": "  "}},
        }
        status, body = await request_json("PUT", f"{base}/demo", json=bad)
        assert status == 400
        assert body["error"]["code"] == "template_invalid"

"""Test api extensions module."""

from __future__ import annotations

import asyncio
import io
import zipfile

import aiohttp
import pytest

from conftest import running_podium

BASE_VALID = {"type": "http", "url": "https://penpot.example/mcp"}
OVERRIDES_THREE = {
    "opencode": {"type": "http", "url": "https://penpot.example?userToken=oc"},
    "kimi": {"type": "http", "url": "https://penpot.example?userToken=kimi"},
    "zcode": {"type": "http", "url": "https://penpot.example?userToken=zc"},
}


async def request_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        try:
            body = await resp.json()
        except aiohttp.ContentTypeError:
            body = {}
        return resp.status, body


def skill_zip(name: str, description: str = "manual") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("SKILL.md", f"---\nname: {name}\ndescription: {description}\n---\nbody")
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_mcp_server_crud_and_validation(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/mcp-servers"

        status, created = await request_json(
            "POST", base, json={"name": "penpot", "overrides": OVERRIDES_THREE}
        )
        assert status == 201
        assert created["name"] == "penpot" and created["base"] is None
        assert created["overrides"]["opencode"]["url"].endswith("userToken=oc")
        assert created["enabled"] is True
        server_id = created["id"]

        status, listing = await request_json("GET", base)
        assert status == 200 and listing["total"] == 1

        status, dup = await request_json("POST", base, json={"name": "penpot", "base": BASE_VALID})
        assert status == 409 and dup["error"]["code"] == "mcp_name_taken"

        status, err = await request_json("POST", base, json={"name": "empty"})
        assert status == 400 and "cannot both be empty" in err["error"]["message"]

        status, err = await request_json(
            "POST", base, json={"name": "bad-key", "overrides": {"Bad_Key": BASE_VALID}}
        )
        assert status == 400 and "provider names" in err["error"]["message"]

        status, err = await request_json(
            "POST",
            base,
            json={"name": "bad-value", "base": {"type": "http", "url": "u", "command": ["x"]}},
        )
        assert status == 400 and "does not allow the command field" in err["error"]["message"]

        status, err = await request_json(
            "POST",
            base,
            json={
                "name": "mixed",
                "base": {"type": "http", "url": "u"},
                "overrides": {"opencode": {"type": "stdio", "command": ["x"]}},
            },
        )
        assert status == 400 and "the same type" in err["error"]["message"]

        status, patched = await request_json(
            "PATCH", f"{base}/{server_id}", json={"enabled": False}
        )
        assert status == 200 and patched["enabled"] is False

        status, with_base = await request_json(
            "POST",
            base,
            json={
                "name": "with-base",
                "base": BASE_VALID,
                "overrides": {"opencode": {"type": "http", "url": "https://o"}},
            },
        )
        assert status == 201
        status, patched = await request_json(
            "PATCH", f"{base}/{with_base['id']}", json={"base": None}
        )
        assert status == 200 and patched["base"] is None

        status, err = await request_json(
            "PATCH", f"{base}/{with_base['id']}", json={"overrides": {}}
        )
        assert status == 400

        status, renamed = await request_json(
            "PATCH", f"{base}/{server_id}", json={"name": "penpot-renamed"}
        )
        assert status == 200 and renamed["name"] == "penpot-renamed"

        status, _ = await request_json("DELETE", f"{base}/{server_id}")
        assert status == 204
        status, _ = await request_json("DELETE", f"{base}/{server_id}")
        assert status == 404


@pytest.mark.asyncio
async def test_agents_md_roundtrip(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/agents-md"

        status, got = await request_json("GET", base)
        assert status == 200 and got["global"]["content"] == "" and got["providers"] == {}

        status, put = await request_json(
            "PUT", f"{base}/global", json={"content": "global section"}
        )
        assert status == 200 and put["content"] == "global section"
        status, put = await request_json(
            "PUT", f"{base}/opencode", json={"content": "difference section"}
        )
        assert status == 200
        status, got = await request_json("GET", base)
        assert got["providers"]["opencode"]["content"] == "difference section"

        status, err = await request_json("PUT", f"{base}/Bad_Name", json={"content": "x"})
        assert status == 400

        status, _ = await request_json("DELETE", f"{base}/opencode")
        assert status == 204
        status, _ = await request_json("DELETE", f"{base}/opencode")
        assert status == 404

        status, err = await request_json("DELETE", f"{base}/global")
        assert status == 400


@pytest.mark.asyncio
async def test_skills_upload_and_edit(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/skills"
        data = aiohttp.FormData()
        data.add_field(
            "file",
            skill_zip("glab-cli", "Gitlab manual"),
            filename="glab-cli.zip",
            content_type="application/zip",
        )
        status, created = await request_json("POST", f"{base}?name=glab-cli", data=data)
        assert status == 201
        assert created["name"] == "glab-cli" and created["description"] == "Gitlab manual"
        assert created["file_count"] == 1
        skill_id = created["id"]

        data = aiohttp.FormData()
        data.add_field("file", skill_zip("other"), filename="x.zip", content_type="application/zip")
        status, err = await request_json("POST", f"{base}?name=glab-cli2", data=data)
        assert status == 400 and err["error"]["code"] == "skill_invalid"

        status, detail = await request_json("GET", f"{base}/{skill_id}")
        assert status == 200 and detail["files"][0]["path"] == "SKILL.md"

        status, content = await request_json("GET", f"{base}/{skill_id}/content?path=SKILL.md")
        assert status == 200 and "name: glab-cli" in content["content"]

        status, err = await request_json("GET", f"{base}/{skill_id}/content?path=../escape")
        assert status == 400

        status, put = await request_json(
            "PUT",
            f"{base}/{skill_id}/skill-md",
            json={"content": "---\nname: glab-cli\ndescription: new description\n---\nnew body"},
        )
        assert status == 200 and put["description"] == "new description"

        status, err = await request_json(
            "PUT", f"{base}/{skill_id}/skill-md", json={"content": "---\nname: other\n---"}
        )
        assert status == 400

        data = aiohttp.FormData()
        data.add_field(
            "file",
            skill_zip("glab-cli", "replace after"),
            filename="g.zip",
            content_type="application/zip",
        )
        status, replaced = await request_json("PUT", f"{base}/{skill_id}", data=data)
        assert status == 200 and replaced["description"] == "replace after"

        status, _ = await request_json("DELETE", f"{base}/{skill_id}")
        assert status == 204
        status, _ = await request_json("GET", f"{base}/{skill_id}")
        assert status == 404


@pytest.mark.asyncio
async def test_skills_create_online_json(podium_config) -> None:
    """Test that skills create online json."""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/skills"
        content = "---\nname: penpot-guide\ndescription: brook grove grove stone\n---\nbody"
        status, created = await request_json(
            "POST", base, json={"name": "penpot-guide", "content": content}
        )
        assert status == 201
        assert (
            created["name"] == "penpot-guide"
            and created["description"] == "brook grove grove stone"
        )
        assert created["file_count"] == 1

        status, got = await request_json("GET", f"{base}/{created['id']}/content?path=SKILL.md")
        assert status == 200 and got["content"] == content

        status, err = await request_json(
            "POST", base, json={"name": "penpot-guide", "content": content}
        )
        assert status == 409 and err["error"]["code"] == "skill_name_taken"

        status, err = await request_json(
            "POST",
            base,
            json={"name": "other", "content": "---\nname: not-other\ndescription: x\n---\nbody"},
        )
        assert status == 400 and err["error"]["code"] == "skill_invalid"

        status, err = await request_json("POST", base, json={"name": "other", "content": "  "})
        assert status == 400

        status, err = await request_json(
            "POST", base, json={"name": "Bad_Name", "content": content}
        )
        assert status == 400


@pytest.mark.asyncio
async def test_sync_trigger_and_status(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/sync"

        status, started = await request_json("POST", base, json={})
        assert status == 202
        assert started["status"] in ("running", "queued") and started["run_id"]

        status, err = await request_json("POST", base, json={"providers": "opencode"})
        assert status == 400

        await asyncio.sleep(0.3)
        status, state = await request_json("GET", base)
        assert status == 200
        assert state["running"] in (True, False)
        assert state["last_run"] is not None
        assert state["last_run"]["id"] == started["run_id"]
        assert len(state["history"]) >= 1

        status, limited = await request_json("GET", f"{base}?limit=1")
        assert status == 200 and len(limited["history"]) == 1

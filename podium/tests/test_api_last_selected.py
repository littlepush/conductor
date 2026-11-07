"""GET /api/last-selected tests (2026-11-07: the new-session composer selects come back pre-filled).

Covers (api.md §4.7 semantics):
- GET before any session creation -> 200 with every field null (never recorded
  is a normal state, not a 404);
- a successful single-mode creation records provider / agent / thought_level /
  model; template stays null;
- a successful orchestrated creation (conductor_template, no provider) records
  template; provider stays null;
- a failed creation (bad workdir / unknown template) leaves the memory unchanged;
- appending a turn to an existing session does not touch the memory (only
  session creation records).
"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest

from conftest import running_podium, wait_turn_terminal
from test_publish_orchestrated import TEMPLATE, create_template, install_runner

FAKE_BATON = Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()  # a real directory (for the workdir existence check)


def fake_config(podium_config):
    """baton_exec points at the controlled script (exits 0 immediately by default)."""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


ALL_NULL = {
    "provider": None,
    "agent": None,
    "thought_level": None,
    "model": None,
    "template": None,
    "updated_at": None,
}


@pytest.mark.asyncio
async def test_last_selected_never_recorded(podium_config) -> None:
    """GET before any creation: 200 with every field null (not a 404)."""
    async with running_podium(fake_config(podium_config)) as pod:
        status, body = await http_json("GET", f"{pod.base_url}/api/last-selected")
        assert status == 200
        assert body == ALL_NULL


@pytest.mark.asyncio
async def test_last_selected_recorded_on_single_mode_creation(podium_config) -> None:
    """A successful single-mode creation records the five composer selects it carried."""
    async with running_podium(fake_config(podium_config)) as pod:
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={
                "provider": "opencode",
                "workdir": WORKDIR,
                "text": "帮我整理安装步骤",
                "agent": "build",
                "thought_level": "low",
                "model": "acme/big-one",
            },
        )
        assert status == 202

        status, body = await http_json("GET", f"{pod.base_url}/api/last-selected")
        assert status == 200
        assert body["provider"] == "opencode"
        assert body["agent"] == "build"
        assert body["thought_level"] == "low"
        assert body["model"] == "acme/big-one"
        assert body["template"] is None
        assert body["updated_at"]


@pytest.mark.asyncio
async def test_last_selected_recorded_on_orchestrated_creation(podium_config, tmp_path) -> None:
    """An orchestrated creation (conductor_template, provider omitted) records template;
    provider stays null (recorded as carried, not resolved)."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "方案正文 OUT", "b": "完成"})
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={
                "conductor_template": "demo-pipeline",
                "workdir": str(tmp_path),
                "text": "用户输入",
            },
        )
        assert status == 202

        status, body = await http_json("GET", f"{pod.base_url}/api/last-selected")
        assert status == 200
        assert body["template"] == "demo-pipeline"
        assert body["provider"] is None
        assert body["agent"] is None
        assert body["updated_at"]


@pytest.mark.asyncio
async def test_last_selected_unchanged_on_failed_creation(podium_config) -> None:
    """Creation validation failures (bad workdir / unknown template / missing provider)
    do not touch the memory: it keeps the previous record."""
    async with running_podium(fake_config(podium_config)) as pod:
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={"provider": "opencode", "workdir": WORKDIR, "text": "第一次创建"},
        )
        assert status == 202
        status, first = await http_json("GET", f"{pod.base_url}/api/last-selected")
        assert status == 200
        assert first["provider"] == "opencode"

        # workdir 不存在 -> 400，记忆不变
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={"provider": "kimi", "workdir": "/nonexistent-dir-xyz", "text": "x"},
        )
        assert status == 400
        # 模板不存在 -> 404，记忆不变
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={
                "conductor_template": "ghost-template",
                "workdir": WORKDIR,
                "text": "x",
            },
        )
        assert status == 404
        # 单一模式缺 provider -> 400，记忆不变
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={"workdir": WORKDIR, "text": "x"},
        )
        assert status == 400

        status, after = await http_json("GET", f"{pod.base_url}/api/last-selected")
        assert status == 200
        assert after == first


@pytest.mark.asyncio
async def test_last_selected_unchanged_on_append_turn(podium_config) -> None:
    """Appending a turn to an existing session does not record (the memory is about
    session creation, not per-session activity)."""
    async with running_podium(fake_config(podium_config)) as pod:
        status, created = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={"provider": "opencode", "workdir": WORKDIR, "text": "第一次创建"},
        )
        assert status == 202
        await wait_turn_terminal(pod.store, created["turn_id"])
        status, before = await http_json("GET", f"{pod.base_url}/api/last-selected")
        assert before["provider"] == "opencode"

        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{created['session_id']}/turns",
            json={"text": "后续输入", "agent": "review", "model": "acme/other"},
        )
        assert status == 202

        status, after = await http_json("GET", f"{pod.base_url}/api/last-selected")
        assert status == 200
        assert after == before

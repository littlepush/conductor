"""binding HTTP 端点测试（协议 §4，设计文档 §10 S1）。

覆盖：GET 200 / 404、PUT 204（body 校验 400）、**重启后仍在（持久化）**、
路径与协议冻结形态一致（无 /api 前缀）。鉴权矩阵（回环 + 令牌）在
test_auth.py 覆盖，这里统一带正确令牌走通业务语义。
"""

import aiohttp
import pytest

from conftest import make_session, running_podium


def binding_url(base: str, session_id: str, provider: str = "fake") -> str:
    return f"{base}/sessions/{session_id}/providers/{provider}/binding"


@pytest.mark.asyncio
async def test_binding_get_200_and_404(podium_config) -> None:
    """GET：命中 200 {"agent_session_id"}；查无 404。"""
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
            # 换 provider → 查无（键含 provider）
            async with session.get(
                binding_url(pod.base_url, session_id, provider="other"), headers=headers
            ) as resp:
                assert resp.status == 404
                body = await resp.json()
                assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_binding_put_204_and_body_validation(podium_config) -> None:
    """PUT：body {"agent_session_id"} → 204（覆盖写）；缺字段 / 非 JSON → 400。"""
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
            # 缺字段
            async with session.put(url, json={}, headers=headers) as resp:
                assert resp.status == 400
            # 非 JSON
            async with session.put(url, data="not-json", headers=headers) as resp:
                assert resp.status == 400


@pytest.mark.asyncio
async def test_binding_persists_across_restart(podium_config) -> None:
    """持久化（协议三前提之一）：PUT 后重启（新 app 同 home），GET 仍在。"""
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

    # 重启：同一 home、新进程内实例（turn 已随第一个实例收尸，重新开一个在途）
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

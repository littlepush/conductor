"""对话槽位（设计 §4.7，C2）podium 侧测试。

覆盖（§10 C2 验证行）：
- binding 槽位路径往返：三元组 PUT/GET 读写、主槽 main 兼容（显式 main
  与既有无槽位路径等价）、槽位名不合法 400；
- 旧路径回归：无槽位路径读写主槽行为不变（详细矩阵见 test_binding.py）；
- spawn 通道就绪：ctx 带槽位时 argv 追加 --conversation，缺省不传
  （argv 与旧版逐字一致；编排步骤寻址多槽位属 C3）。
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
    """binding 内部端点的 D16 turn 级令牌头。"""
    return {"Authorization": f"Bearer {ctx.token}"}


@pytest.mark.asyncio
async def test_slot_binding_roundtrip(podium_config) -> None:
    """槽位路径 PUT → GET 三元组读写；跨槽位与主槽互不串。"""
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
        # 槽位查无 → 404
        status, _ = await request(
            "GET", f"{base}/conversations/step_archer/binding", headers=headers
        )
        assert status == 404
        # 槽位写回 → 204；读回命中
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
        # 三元组隔离：主槽与其它槽位查无
        status, _ = await request("GET", f"{base}/binding", headers=headers)
        assert status == 404
        status, _ = await request("GET", f"{base}/conversations/step_cody/binding", headers=headers)
        assert status == 404
        # store 层直接核对键
        assert await pod.store.get_binding(session_id, "fake", "step_archer") == "sess_a"
        assert await pod.store.get_binding(session_id, "fake", "main") is None


@pytest.mark.asyncio
async def test_slot_main_equivalent_to_legacy_path(podium_config) -> None:
    """显式 main 槽与既有无槽位路径等价（同一条 store 行）。"""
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
        # 旧路径写回 → 显式 main 槽读同一行
        status, _ = await request(
            "PUT", f"{base}/binding", json={"agent_session_id": "sess_main"}, headers=headers
        )
        assert status == 204
        status, body = await request("GET", f"{base}/conversations/main/binding", headers=headers)
        assert status == 200
        assert body["agent_session_id"] == "sess_main"
        # 反向：槽位路径写 main → 旧路径读同一行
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
    """槽位名不合法（大写 / 前导数字 / 非法字符）→ 400。"""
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
    """槽位路径与旧路径同为内部端点：无 turn 令牌 → 401（不因 C2 新路径绕过防护）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        base = f"http://127.0.0.1:{pod.port}/sessions/{session_id}/providers/fake"
        status, _ = await request("GET", f"{base}/conversations/step_a/binding")
        assert status == 401
        status, _ = await request(
            "PUT", f"{base}/conversations/step_a/binding", json={"agent_session_id": "s"}
        )
        assert status == 401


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
    """ctx 带槽位：argv 追加 --conversation（通道就绪；编排寻址属 C3）。"""
    runner = JobRunner(store=None, bus=Bus(), baton_exec="baton")
    argv = runner.build_spawn_argv(_make_ctx("step_archer"))
    assert argv[argv.index("--conversation") + 1] == "step_archer"


def test_spawn_argv_without_conversation_unchanged() -> None:
    """缺省不传：argv 与旧版逐字一致（不含 --conversation）。"""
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

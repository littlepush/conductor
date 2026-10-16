"""对外 API 鉴权矩阵测试（D5 / §8.1，设计文档 §10 S2）。

覆盖：Basic 对/错、Bearer 对/错、?token= 查询参数、未配置放行、
health 永不鉴权、401 形态与 WWW-Authenticate 提示、
配置凭证后内部端点仍只认 turn 令牌（双层不受对外凭证影响）。
"""

import base64
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_session, running_podium

USER = "alice"
PASSWORD = "wonderland"
TOKEN = "api-token-0123456789abcdef"


def basic_header(user: str, password: str) -> dict[str, str]:
    """构造 Basic 鉴权头（aiohttp.BasicAuth 已弃用，手工编码等价）。"""
    encoded = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {encoded}"}


def authed_config(podium_config):
    """同时配置 Basic 与 API Token 的配置。"""
    return replace(podium_config, auth_user=USER, auth_password=PASSWORD, api_token=TOKEN)


@pytest.mark.asyncio
async def test_no_credentials_all_pass(podium_config) -> None:
    """未配置任何凭证：所有对外请求放行（含写操作）。"""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        async with session.get(f"{pod.base_url}/api/sessions") as resp:
            assert resp.status == 200
        async with session.post(f"{pod.base_url}/api/sessions", json={}) as resp:
            assert resp.status == 400  # 参数校验错误，不是 401（放行进了业务层）


@pytest.mark.asyncio
async def test_health_never_authenticated(podium_config) -> None:
    """health 永不鉴权：配置了凭证也放行；带错凭证同样 200。"""
    async with (
        running_podium(authed_config(podium_config)) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/health") as resp,
    ):
        assert resp.status == 200
        async with session.get(
            f"{pod.base_url}/api/health",
            headers={"Authorization": "Bearer wrong"},
        ) as resp:
            assert resp.status == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"headers": basic_header(USER, PASSWORD)}, 200),  # Basic 对
        ({"headers": basic_header(USER, "wrong")}, 401),  # Basic 密码错
        ({"headers": basic_header("mallory", PASSWORD)}, 401),  # Basic 账号错
        ({"headers": {"Authorization": f"Bearer {TOKEN}"}}, 200),  # Bearer 对
        ({"headers": {"Authorization": "Bearer wrong"}}, 401),  # Bearer 错
        ({"headers": {"Authorization": "Basic !not-base64!"}}, 401),  # Basic 形态坏
        ({}, 401),  # 无凭证
        ({"params": {"token": TOKEN}}, 200),  # ?token= 查询参数（WebSocket 场景同源）
        ({"params": {"token": "wrong"}}, 401),  # ?token= 错
    ],
)
async def test_auth_matrix(podium_config, kwargs, expected) -> None:
    """鉴权矩阵：Basic / Bearer / query token / 无凭证，任一通过即放行。"""
    async with (
        running_podium(authed_config(podium_config)) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/sessions", **kwargs) as resp,
    ):
        assert resp.status == expected


@pytest.mark.asyncio
async def test_401_shape_and_www_authenticate(podium_config) -> None:
    """401 统一错误形态；配置了 Basic 时带 WWW-Authenticate 提示。"""
    async with (
        running_podium(authed_config(podium_config)) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/sessions") as resp,
    ):
        assert resp.status == 401
        body = await resp.json()
        assert body["error"]["code"] == "unauthorized"
        assert resp.headers.get("WWW-Authenticate", "").startswith("Basic ")
    # 只配 token 不配 Basic → 无 WWW-Authenticate
    token_only = replace(podium_config, api_token=TOKEN)
    async with (
        running_podium(token_only) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/sessions") as resp,
    ):
        assert resp.status == 401
        assert "WWW-Authenticate" not in resp.headers


@pytest.mark.asyncio
async def test_basic_only_and_token_only_configs(podium_config) -> None:
    """只配 Basic（token 无效也放行）与只配 Token（Basic 无效也放行）的独立生效。"""
    basic_only = replace(podium_config, auth_user=USER, auth_password=PASSWORD)
    async with running_podium(basic_only) as pod, aiohttp.ClientSession() as session:
        async with session.get(
            f"{pod.base_url}/api/sessions", headers=basic_header(USER, PASSWORD)
        ) as resp:
            assert resp.status == 200
        async with session.get(
            f"{pod.base_url}/api/sessions",
            headers={"Authorization": f"Bearer {TOKEN}"},
        ) as resp:
            assert resp.status == 401  # 未配置 token → Bearer 不放行

    token_only = replace(podium_config, api_token=TOKEN)
    async with running_podium(token_only) as pod, aiohttp.ClientSession() as session:
        async with session.get(
            f"{pod.base_url}/api/sessions",
            headers={"Authorization": f"Bearer {TOKEN}"},
        ) as resp:
            assert resp.status == 200
        async with session.get(
            f"{pod.base_url}/api/sessions", headers=basic_header(USER, PASSWORD)
        ) as resp:
            assert resp.status == 401  # 未配置 Basic → Basic 不放行


@pytest.mark.asyncio
async def test_internal_endpoints_unaffected_by_external_credentials(podium_config) -> None:
    """配置对外凭证后，内部端点仍只认 turn 令牌（D15/D16 双层不受影响）。"""
    async with running_podium(authed_config(podium_config)) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        url = f"{pod.base_url}/sessions/{session_id}/providers/fake/binding"
        async with aiohttp.ClientSession() as session:
            # 对外凭证（Basic / 外部 token）不算内部令牌 → 401
            async with session.get(url, headers=basic_header(USER, PASSWORD)) as resp:
                assert resp.status == 401
            async with session.get(url, headers={"Authorization": f"Bearer {TOKEN}"}) as resp:
                assert resp.status == 401
            # turn 令牌 → 放行
            async with session.get(url, headers={"Authorization": f"Bearer {ctx.token}"}) as resp:
                assert resp.status == 404  # 鉴权过了（业务层查无 binding → 404）

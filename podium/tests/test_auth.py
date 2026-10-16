"""内部端点访问控制测试（D15 回环校验 + D16 turn 令牌，设计文档 §10 S1）。

覆盖：
- 单元：地址归一化（IPv4-mapped IPv6）/ 回环判定 / 内部路径识别；
- 中间件（构造非回环 remote）：非回环 → 403；**伪造头不生效**（红线回归：
  非回环 + X-Forwarded-For: 127.0.0.1 仍 403）；回环 + 无 token → WS 403 /
  binding 401；错 token 同拒；正确 token 放行（request 挂上 turn 上下文）；
  对外路径不受限；
- 挂载后路由行为（真实回环连接）：binding 无 token 401 / 带 token 200；
  WS 无 token 握手 403；
- 本地伪造路径封堵（v1.3 核心验证）：回环 + 无 token = 本地进程/浏览器 JS
  路径，被令牌层拒绝；
- 令牌不落日志。
"""

import asyncio
import logging

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from conftest import make_session, running_podium
from podium.appkeys import KEY_TURN_MANAGER, REQUEST_TURN_CTX
from podium.auth import (
    WS_BATON_PATH,
    internal_access_control,
    is_internal_path,
    is_loopback,
    normalize_remote,
)
from podium.bus import Bus
from podium.turn_manager import ActiveTurn, TurnManager

TOKEN = "turn-token-0123456789abcdef"


def make_turn_manager_with_token(token: str) -> TurnManager:
    """构造带一个在途 turn 的 TurnManager（不走真实存储，仅注入令牌索引）。"""
    tm = TurnManager(store=None, bus=Bus(), baton_exec="fake-baton")
    ctx = ActiveTurn(
        turn_id="tn_test",
        session_id="cs_test",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "hi"}],
        token=token,
        created_at="2026-10-16T00:00:00.000Z",
    )
    tm._tokens[token] = ctx  # noqa: SLF001 - 单元测试直接布线
    return tm


# ---- 单元：地址归一化 / 回环判定 / 内部路径 ----


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        ("127.0.0.1", "127.0.0.1"),
        ("::1", "::1"),
        ("::ffff:127.0.0.1", "127.0.0.1"),  # IPv4-mapped IPv6 归一化（D15）
        ("10.1.2.3", "10.1.2.3"),
        ("", ""),
    ],
)
def test_normalize_remote(remote: str, expected: str) -> None:
    assert normalize_remote(remote) == expected


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        ("127.0.0.1", True),
        ("::1", True),
        ("::ffff:127.0.0.1", True),  # 双栈配置回归：归一化后放行
        ("10.1.2.3", False),
        ("192.168.1.5", False),
        ("", False),
    ],
)
def test_is_loopback(remote: str, expected: bool) -> None:
    assert is_loopback(remote) is expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/ws/baton", True),
        ("/sessions/cs_x/providers/opencode/binding", True),
        ("/api/health", False),
        ("/api/sessions", False),
        ("/sessions/cs_x/providers/opencode/other", False),
        ("/sessions/cs_x/binding", False),
    ],
)
def test_is_internal_path(path: str, expected: bool) -> None:
    assert is_internal_path(path) is expected


# ---- 中间件单元（构造 remote，不建真实连接） ----


class _FakeTransport:
    """假传输层：让 make_mocked_request 的 request.remote 呈现为指定对端地址。"""

    def __init__(self, peername: tuple[str, int]) -> None:
        self._peername = peername

    def get_extra_info(self, name: str, default=None):  # noqa: ANN001 - 测试桩
        if name == "peername":
            return self._peername
        return default


def _run_middleware(remote: str, path: str, headers: dict | None, token: str):
    """在构造的请求上跑中间件，返回 (响应, handler 是否到达, handler 看到的 turn)。"""
    app = web.Application()
    app[KEY_TURN_MANAGER] = make_turn_manager_with_token(token)
    reached = False
    ctx_seen: list = []

    async def handler(request: web.Request) -> web.Response:
        nonlocal reached
        reached = True
        try:
            ctx_seen.append(request[REQUEST_TURN_CTX].turn_id)
        except KeyError:
            ctx_seen.append(None)
        return web.json_response({"ok": True})

    request = make_mocked_request(
        "GET",
        path,
        headers=headers or {},
        transport=_FakeTransport((remote, 54321)),
        app=app,
    )
    response = asyncio.run(internal_access_control(request, handler))
    return response, reached, ctx_seen


def test_middleware_non_loopback_forbidden() -> None:
    """非回环来源 → 403，handler 不到达。"""
    response, reached, _ = _run_middleware("10.1.2.3", WS_BATON_PATH, {}, TOKEN)
    assert response.status == 403
    assert reached is False


def test_middleware_non_loopback_forwarded_header_ignored() -> None:
    """红线回归：非回环请求携带 X-Forwarded-For: 127.0.0.1 仍 403（只认传输层对端）。"""
    response, reached, _ = _run_middleware(
        "10.1.2.3", WS_BATON_PATH, {"X-Forwarded-For": "127.0.0.1"}, None
    )
    assert response.status == 403
    assert reached is False


def test_middleware_loopback_without_token() -> None:
    """回环 + 无 token：WS 握手 403 / binding 401（本地伪造路径封堵）。"""
    response, reached, _ = _run_middleware("127.0.0.1", WS_BATON_PATH, {}, TOKEN)
    assert response.status == 403
    assert reached is False
    response, reached, _ = _run_middleware(
        "127.0.0.1", "/sessions/cs_x/providers/opencode/binding", {}, TOKEN
    )
    assert response.status == 401
    assert reached is False


def test_middleware_loopback_wrong_token_rejected() -> None:
    """回环 + 错 token → 同拒（恒定时间比对不通过）。"""
    response, reached, _ = _run_middleware("127.0.0.1", WS_BATON_PATH, {}, TOKEN)
    assert response.status == 403
    response, _, _ = _run_middleware(
        "127.0.0.1",
        "/sessions/cs_x/providers/opencode/binding",
        {"Authorization": "Bearer wrong-token"},
        TOKEN,
    )
    assert response.status == 401


def test_middleware_loopback_correct_token_passes() -> None:
    """回环 + 正确 token → 放行，且 request 挂上 turn 上下文（预关联）。"""
    response, reached, ctx_seen = _run_middleware(
        "127.0.0.1",
        "/sessions/cs_test/providers/opencode/binding",
        {"Authorization": f"Bearer {TOKEN}"},
        TOKEN,
    )
    assert response.status == 200
    assert reached is True
    assert ctx_seen == ["tn_test"]


def test_middleware_external_path_unrestricted() -> None:
    """对外路径（/api/*）不受内部访问控制限制。"""
    response, reached, _ = _run_middleware("10.1.2.3", "/api/health", {}, None)
    assert response.status == 200
    assert reached is True


# ---- 挂载后路由行为（真实回环连接） ----


@pytest.mark.asyncio
async def test_binding_endpoints_enforce_token(podium_config) -> None:
    """binding：无 token 401 / 错 token 401 / 正确 token 走通 GET-PUT-GET。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        binding_url = f"{pod.base_url}/sessions/{session_id}/providers/fake/binding"
        async with aiohttp.ClientSession() as session:
            # 无 token（本地进程 / 浏览器 JS 路径）
            async with session.get(binding_url) as resp:
                assert resp.status == 401
            # 错 token
            async with session.get(binding_url, headers={"Authorization": "Bearer wrong"}) as resp:
                assert resp.status == 401
            # 正确 token：查无 → 404；PUT → 204；GET → 200
            auth = {"Authorization": f"Bearer {ctx.token}"}
            async with session.get(binding_url, headers=auth) as resp:
                assert resp.status == 404
            async with session.put(
                binding_url, json={"agent_session_id": "sess_1"}, headers=auth
            ) as resp:
                assert resp.status == 204
            async with session.get(binding_url, headers=auth) as resp:
                assert resp.status == 200
                assert (await resp.json())["agent_session_id"] == "sess_1"


@pytest.mark.asyncio
async def test_ws_handshake_rejects_without_token(podium_config) -> None:
    """WS 握手：无 token → HTTP 403（终态，baton 侧退出码 3 语义）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        async with aiohttp.ClientSession() as session:
            with pytest.raises(aiohttp.WSServerHandshakeError) as exc_info:
                await session.ws_connect(f"{pod.base_url}/ws/baton")
            assert exc_info.value.status == 403


@pytest.mark.asyncio
async def test_ws_handshake_with_token_connects(podium_config) -> None:
    """WS 握手：正确 token → 连接建立（升级成功）；随后干净关闭。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        async with aiohttp.ClientSession() as session:
            ws = await session.ws_connect(
                f"{pod.base_url}/ws/baton",
                headers={"Authorization": f"Bearer {ctx.token}"},
            )
            assert not ws.closed
            await ws.close()
            assert ws.closed


@pytest.mark.asyncio
async def test_token_never_lands_in_log(podium_config) -> None:
    """令牌不落日志：带 token 的请求之后，日志文件里找不到 token（S0 访问日志纪律延续）。"""
    from podium.logging_setup import configure_logging

    config = podium_config
    configure_logging(config)
    async with running_podium(config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        async with aiohttp.ClientSession() as session:
            binding_url = f"{pod.base_url}/sessions/{session_id}/providers/fake/binding"
            await session.get(binding_url, headers={"Authorization": f"Bearer {ctx.token}"})
            with pytest.raises(aiohttp.WSServerHandshakeError):
                await session.ws_connect(f"{pod.base_url}/ws/baton")  # 无 token → 403
    for handler in logging.getLogger("podium").handlers:
        handler.flush()
    log_content = config.log_file.read_text(encoding="utf-8")
    assert ctx.token not in log_content
    # 路径在日志里（不含查询串的访问日志纪律在 S0 已断言，这里确认 binding 路径有记录）
    assert "/sessions/" in log_content

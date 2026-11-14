"""HTTP 通道：binding 查询与写回（设计文档 §2.3）。

- 查询：GET {server}/sessions/{session_id}/providers/{provider}/binding
  → 200 {"agent_session_id": …} 或 404（查无）；
- 写回：PUT 同路径，body {"agent_session_id": …} → 204；
  失败按短退避重试（默认 3 次），仍失败由调用方决定继续 turn 并上报
  error（code=binding_write_failed）——server 可从 session_started 事件的
  agent_session_id 自行补记，双通道互为冗余。
- 传输层鉴权（协议 v1「传输层鉴权」节）：有令牌时 GET/PUT 以
  `Authorization: Bearer $BATON_AUTH_TOKEN` 出示；401/403 走现有
  「查询失败按 miss 继续 + error 事件」路径（写回侧返回 False），不重试豁免。

baton 只依赖这两个语义，路径命名以本文件常量为准（server 专项设计对齐前）。
"""

from __future__ import annotations

import asyncio

import httpx

# 写回失败的短退避重试参数（§2.3：默认 3 次）
PUT_RETRIES = 3
PUT_BACKOFF_SECONDS = 0.2
# 网络类错误的内部重试次数（GET / PUT 通用）
HTTP_RETRIES = 3


def auth_header(token: str | None) -> dict[str, str]:
    """传输层鉴权头：有令牌时返回 Authorization: Bearer，无则空。"""
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}


class BindingHttpError(Exception):
    """binding HTTP 通信最终失败（内部重试耗尽）。"""


def binding_path(session_id: str, provider: str, conversation: str = "main") -> str:
    """binding 端点路径（查询与写回同路径）。

    主槽 main 走既有无槽位路径（协议冻结，行为与旧版 server 完全一致）；
    其余槽位走带槽位形态（设计 §4.7：binding 键扩展为
    (session_id, provider, conversation) 三元组）。
    """
    if conversation == "main":
        return f"/sessions/{session_id}/providers/{provider}/binding"
    return f"/sessions/{session_id}/providers/{provider}/conversations/{conversation}/binding"


class BindingClient:
    """server binding 端点的最小客户端。"""

    def __init__(
        self, server_url: str, timeout: float = 5.0, auth_token: str | None = None
    ) -> None:
        self._base = server_url.rstrip("/")
        self._timeout = timeout
        self._headers = auth_header(auth_token)

    async def get(self, session_id: str, provider: str, conversation: str = "main") -> str | None:
        """查询 binding：命中返回 agent_session_id；查无（404）返回 None。

        conversation 为对话槽位（缺省 main 走既有冻结路径）。网络错误内部
        重试，耗尽后抛 BindingHttpError（含 401/403 鉴权失败——由调用方按
        miss 继续 + error 事件兜底）。
        """
        url = self._base + binding_path(session_id, provider, conversation)
        last_error: Exception | None = None
        for attempt in range(HTTP_RETRIES):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.get(url, headers=self._headers)
                if resp.status_code == 200:
                    data = resp.json()
                    agent_session_id = data.get("agent_session_id")
                    return str(agent_session_id) if agent_session_id is not None else None
                if resp.status_code == 404:
                    return None
                raise BindingHttpError(
                    f"binding query got an unexpected response: HTTP {resp.status_code}"
                )
            except (httpx.HTTPError, BindingHttpError) as exc:  # 网络层 / 5xx：退避重试
                last_error = exc
                if attempt < HTTP_RETRIES - 1:
                    await asyncio.sleep(0.05 * (attempt + 1))
        raise BindingHttpError(f"binding query failed: {last_error}")

    async def put(
        self, session_id: str, provider: str, agent_session_id: str, conversation: str = "main"
    ) -> bool:
        """写回 binding：成功（204）返回 True；重试耗尽返回 False（不抛异常）。

        契约（设计 §2.3）：PUT 同路径，body {"agent_session_id": …} → 204；
        401/403（鉴权失败）同样按失败处理，不抛异常。conversation 为对话槽位
        （缺省 main 走既有冻结路径）。
        """
        url = self._base + binding_path(session_id, provider, conversation)
        for attempt in range(PUT_RETRIES):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.put(
                        url,
                        json={"agent_session_id": agent_session_id},
                        headers=self._headers,
                    )
                if resp.status_code == 204:
                    return True
            except httpx.HTTPError:
                pass  # 网络错误：走退避重试
            if attempt < PUT_RETRIES - 1:
                await asyncio.sleep(PUT_BACKOFF_SECONDS * (attempt + 1))
        return False

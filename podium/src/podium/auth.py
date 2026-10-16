"""内部端点访问控制中间件（设计文档 D15 回环校验 + D16 turn 令牌校验）。

S1 承载内部端点（/ws/baton 与 binding HTTP）的双层防护；对外路径
（/api/*）不在此处理，Basic/Bearer 部分随 S2 补齐。

- **D15 回环来源校验**：来源判定只取传输层对端地址（aiohttp request.remote），
  **不读 X-Forwarded-For 等任何请求头**（实现红线：该头外部一行即可伪造）；
  仅放行 127.0.0.1 / ::1（含 IPv4-mapped IPv6 形态 ::ffff:127.0.0.1 的归一化），
  其余 403。
- **D16 turn 令牌校验**：`Authorization: Bearer <token>` 与在途 turn 令牌全集
  逐个恒定时间比对（hmac.compare_digest）；命中即完成「连接 → turn」预关联
  （挂到 request 上，/ws/baton 的 attach 校验再复核 session / provider 一致性）。
  失败：WS 握手 403（终态）/ binding 401。令牌永不落日志。
"""

from __future__ import annotations

import ipaddress

from aiohttp import web

from podium.appkeys import KEY_TURN_MANAGER, REQUEST_TURN_CTX

WS_BATON_PATH = "/ws/baton"

_LOOPBACK_ADDRESSES = {"127.0.0.1", "::1"}


def normalize_remote(remote: str) -> str:
    """对端地址归一化：IPv4-mapped IPv6（::ffff:127.0.0.1）折算回 IPv4 形态。"""
    remote = (remote or "").strip()
    if not remote:
        return ""
    try:
        addr = ipaddress.ip_address(remote)
    except ValueError:
        return remote
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return str(addr.ipv4_mapped)
    return str(addr)


def is_loopback(remote: str) -> bool:
    """D15 判定：对端是否本机回环（归一化后比对，双栈配置不误拒）。"""
    normalized = normalize_remote(remote)
    if normalized in _LOOPBACK_ADDRESSES:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def is_internal_path(path: str) -> bool:
    """是否内部端点路径（/ws/baton 与 binding；binding 无 /api 前缀，路径冻结）。"""
    if path == WS_BATON_PATH:
        return True
    # binding 路径形态：/sessions/{sid}/providers/{provider}/binding
    parts = path.strip("/").split("/")
    return (
        len(parts) == 5
        and parts[0] == "sessions"
        and parts[2] == "providers"
        and parts[4] == "binding"
    )


def _bearer_token(request: web.Request) -> str | None:
    """取 Authorization: Bearer <token> 的 token 部分（无 / 形态不符返回 None）。"""
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _error(status: int, code: str, message: str) -> web.Response:
    return web.json_response({"error": {"code": code, "message": message}}, status=status)


@web.middleware
async def internal_access_control(request: web.Request, handler) -> web.StreamResponse:
    """内部端点双层防护（D15 → D16 依次校验）；对外路径直接放行（S2 补 Basic/Bearer）。"""
    if not is_internal_path(request.path):
        return await handler(request)

    # 第一层：回环来源校验（只认传输层对端地址，伪造头不生效）
    if not is_loopback(request.remote or ""):
        return _error(403, "forbidden", "内部端点仅接受本机回环连接")

    # 第二层：turn 级令牌校验（恒定时间比对在途 turn 令牌全集）
    turn_manager = request.app[KEY_TURN_MANAGER]
    token = _bearer_token(request)
    ctx = turn_manager.resolve_token(token) if token else None
    if ctx is None:
        if request.path == WS_BATON_PATH:
            # WS 握手被拒 = 终态（baton 侧退出码 3，不重试）
            return _error(403, "forbidden", "WS 握手令牌缺失或无效")
        return _error(401, "unauthorized", "binding 令牌缺失或无效")

    # 预关联：命中令牌 → 连接归属的 turn 上下文（attach 校验时复核一致性）
    request[REQUEST_TURN_CTX] = ctx
    return await handler(request)

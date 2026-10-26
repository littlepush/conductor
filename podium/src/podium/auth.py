"""访问控制中间件（设计文档 D5 / D15 / D16 / §8.1 通用约定）。

三类路径三种策略：

- **/api/health**：永不鉴权、不限来源（只读版本信息，无敏感内容）；
- **内部端点**（/ws/baton 与 binding HTTP）：不要求**用户**凭证（协议决策 12），
  双层防护——D15 回环来源校验（只取传输层对端地址，不读任何请求头）+
  D16 turn 令牌校验（恒定时间比对在途 turn 令牌全集，命中即预关联 turn）；
  失败：WS 握手 403（终态）/ binding 401；
- **静态资源**（/api、/ws 之外的路径，W4）：不鉴权——界面本身不含数据，
  全部数据经 /api 与 /ws 按既有策略鉴权；
- **对外 API**（/api/* 其余路径与 /ws/client）：配置了凭证时要求 Basic（账号密码）或
  API Token（`Authorization: Bearer`；WebSocket 浏览器场景支持 `?token=`
  查询参数），任一通过即放行；都未配置 → 放行（启动时已有日志警告）。

鉴权失败统一 401 `unauthorized`（配置了 Basic 时附带 WWW-Authenticate 提示）。
令牌与密码永不落日志。
"""

from __future__ import annotations

import base64
import binascii
import hmac
import ipaddress

from aiohttp import web

from podium.appkeys import KEY_CONFIG, KEY_TURN_MANAGER, REQUEST_TURN_CTX

WS_BATON_PATH = "/ws/baton"

_LOOPBACK_ADDRESSES = {"127.0.0.1", "::1"}


def is_api_or_ws_path(path: str) -> bool:
    """是否 /api 或 /ws 前缀路径（含裸 /api、/ws；静态托管注册与鉴权豁免共用）。"""
    return path == "/api" or path.startswith("/api/") or path == "/ws" or path.startswith("/ws/")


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
    """是否内部端点路径（/ws/baton 与 binding；binding 无 /api 前缀）。

    两种 binding 形态（设计 §4.7）：
    - 无槽位（冻结）：/sessions/{sid}/providers/{provider}/binding；
    - 对话槽位（C2）：/sessions/{sid}/providers/{provider}/conversations/{slot}/binding。
    """
    if path == WS_BATON_PATH:
        return True
    parts = path.strip("/").split("/")
    if len(parts) == 5:
        return parts[0] == "sessions" and parts[2] == "providers" and parts[4] == "binding"
    if len(parts) == 7:
        return (
            parts[0] == "sessions"
            and parts[2] == "providers"
            and parts[4] == "conversations"
            and parts[6] == "binding"
        )
    return False


def _bearer_token(request: web.Request) -> str | None:
    """取 Authorization: Bearer <token> 的 token 部分（无 / 形态不符返回 None）。"""
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _query_token(request: web.Request) -> str | None:
    """取 ?token= 查询参数（WebSocket 浏览器带不了自定义头的替代通道，§8.1）。"""
    token = request.query.get("token")
    return token.strip() if token else None


def _candidate_tokens(request: web.Request) -> list[str]:
    """全部候选 token：Bearer 头优先，?token= 兜底（去重保序）。"""
    tokens: list[str] = []
    for token in (_bearer_token(request), _query_token(request)):
        if token and token not in tokens:
            tokens.append(token)
    return tokens


def _basic_credentials(request: web.Request) -> tuple[str, str] | None:
    """解析 Authorization: Basic base64(user:pass)，形态不符返回 None。"""
    header = request.headers.get("Authorization", "")
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic" or not encoded.strip():
        return None
    try:
        decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None
    user, sep, password = decoded.partition(":")
    if not sep:
        return None
    return user, password


def _externally_authorized(config, request: web.Request) -> bool:
    """对外鉴权判定（D5）：Basic 与 API Token 任一通过即放行（恒定时间比对）。"""
    # API Token：Bearer 头或 ?token= 任一命中（未配置 token 时不走该分支）
    if config.api_token:
        for token in _candidate_tokens(request):
            if hmac.compare_digest(token, config.api_token):
                return True
    # Basic：账号与密码分别恒定时间比对（未配置完整 Basic 时不走该分支）
    if config.basic_ready:
        credentials = _basic_credentials(request)
        if credentials is not None:
            user_ok = hmac.compare_digest(credentials[0], config.auth_user or "")
            password_ok = hmac.compare_digest(credentials[1], config.auth_password or "")
            if user_ok and password_ok:
                return True
    return False


def _error(status: int, code: str, message: str, *, www_authenticate: bool = False) -> web.Response:
    headers = {"WWW-Authenticate": 'Basic realm="podium"'} if www_authenticate else None
    return web.json_response(
        {"error": {"code": code, "message": message}}, status=status, headers=headers
    )


@web.middleware
async def access_control(request: web.Request, handler) -> web.StreamResponse:
    """统一访问控制：health 放行 → 内部端点双层防护 → 对外 Basic/Bearer。

    内部端点判定基于**原始路径**（request.raw_path，不做百分号解码）：
    解码后的整条路径会把段内 %2F 变成 /，使 /sessions/{sid}/providers/
    p%2Fx/conversations/main/binding 变成 8 段而漏判为非内部端点——未配置
    凭证时放行进 handler。原始路径里 %2F 原样保留，段数判定稳定。
    """
    raw_path = request.raw_path.split("?", 1)[0]

    # 1) 健康检查：永不鉴权、不限来源（§8.1）
    if raw_path == "/api/health":
        return await handler(request)

    # 2) 内部端点：D15 → D16 依次校验
    if is_internal_path(raw_path):
        # 第一层：回环来源校验（只认传输层对端地址，伪造头不生效）
        if not is_loopback(request.remote or ""):
            return _error(403, "forbidden", "内部端点仅接受本机回环连接")

        # 第二层：turn 级令牌校验（恒定时间比对在途 turn 令牌全集）
        turn_manager = request.app[KEY_TURN_MANAGER]
        ctx = None
        for token in _candidate_tokens(request):
            ctx = turn_manager.resolve_token(token)
            if ctx is not None:
                break
        if ctx is None:
            if raw_path == WS_BATON_PATH:
                # WS 握手被拒 = 终态（baton 侧退出码 3，不重试）
                return _error(403, "forbidden", "WS 握手令牌缺失或无效")
            return _error(401, "unauthorized", "binding 令牌缺失或无效")

        # 预关联：命中令牌 → 连接归属的 turn 上下文（attach 校验时复核一致性）
        request[REQUEST_TURN_CTX] = ctx
        return await handler(request)

    # 3) 静态资源（/api、/ws 之外的路径）：不鉴权（W4）——界面本身不含数据，
    #    数据全部经 /api 与 /ws 按既有策略鉴权
    if not is_api_or_ws_path(raw_path):
        return await handler(request)

    # 4) 对外 API：未配置凭证放行（D5）；配置了则要求 Basic / Bearer 任一通过
    config = request.app[KEY_CONFIG]
    if config.has_auth() and not _externally_authorized(config, request):
        return _error(
            401,
            "unauthorized",
            "需要鉴权：Basic（账号密码）或 Bearer Token",
            www_authenticate=config.basic_ready,
        )
    return await handler(request)

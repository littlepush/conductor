"""The access control middleware (design doc D5 / D15 / D16 / §8.1 general conventions).

Four kinds of paths with four policies:

- **/api/health**: never authed, any origin allowed (read-only version info, nothing sensitive);
- **internal endpoints** (/ws/baton and binding HTTP): no **user** credential is
  required (protocol decision 12), with double-layer protection — the D15
  loopback origin check (only the transport-layer peer address is taken; no
  request header is read) + the D16 turn token check (a constant-time
  comparison against the full in-flight turn token set; a hit pre-associates
  the turn); on failure: 403 at the WS handshake (terminal) / 401 for binding;
- **MCP** (/mcp): public Basic or Bearer credentials are required when they
  are configured; without configured credentials only loopback peers are
  allowed, and query parameters never provide credentials;
- **static assets** (paths outside /api and /ws, W4): no auth — the UI itself
  contains no data; all data goes through /api and /ws authed per the existing
  policy;
- **public APIs** (the remaining /api/* paths and /ws/client): with
  credentials configured, Basic (username and password) or an API Token
  (`Authorization: Bearer`; the `?token=` query parameter is supported for the
  browser WebSocket scenario) is required; either passing allows the request;
  with neither configured -> allowed (a log warning is already emitted at
  startup).

Auth failures uniformly answer 401 `unauthorized` (with the WWW-Authenticate
hint when Basic is configured). Tokens and passwords never land in the logs.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import ipaddress

from aiohttp import web

from podium.appkeys import KEY_CONFIG, KEY_TURN_MANAGER, REQUEST_DOWNLOAD_PATH, REQUEST_TURN_CTX
from podium.downloads import consume_download_grant

WS_BATON_PATH = "/ws/baton"
# The receiving endpoint of the formatter job channel (the agent POSTs the extracted result with a one-shot submit token)
OUTPUT_SUBMIT_PATH = "/api/internal/output-submit"

_LOOPBACK_ADDRESSES = {"127.0.0.1", "::1"}


def is_api_or_ws_path(path: str) -> bool:
    """Whether the path has the /api or /ws prefix (including the bare /api, /ws; shared by the static hosting registration and the auth exemption)."""
    return path == "/api" or path.startswith("/api/") or path == "/ws" or path.startswith("/ws/")


def normalize_remote(remote: str) -> str:
    """Normalize the peer address: an IPv4-mapped IPv6 (::ffff:127.0.0.1) is folded back to the IPv4 form."""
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
    """The D15 judgment: whether the peer is the local loopback (compared after normalization; a dual-stack configuration is not falsely rejected)."""
    normalized = normalize_remote(remote)
    if normalized in _LOOPBACK_ADDRESSES:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def is_internal_path(path: str) -> bool:
    """Whether the path is an internal endpoint (/ws/baton and binding; binding has no /api prefix).

    The two binding forms (design §4.7):
    - without a slot (frozen): /sessions/{sid}/providers/{provider}/binding;
    - with a conversation slot (C2): /sessions/{sid}/providers/{provider}/conversations/{slot}/binding.
    """
    if path in (WS_BATON_PATH, OUTPUT_SUBMIT_PATH):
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
    """Take the token part of Authorization: Bearer <token> (None when absent / malformed)."""
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _query_token(request: web.Request) -> str | None:
    """Take the ?token= query parameter (the alternative channel for browsers that cannot carry custom headers on WebSockets, §8.1)."""
    token = request.query.get("token")
    return token.strip() if token else None


def _candidate_tokens(request: web.Request) -> list[str]:
    """All candidate tokens: the Bearer header first, ?token= as the fallback (deduplicated, order preserved)."""
    tokens: list[str] = []
    for token in (_bearer_token(request), _query_token(request)):
        if token and token not in tokens:
            tokens.append(token)
    return tokens


def _basic_credentials(request: web.Request) -> tuple[str, str] | None:
    """Parse Authorization: Basic base64(user:pass); None when malformed."""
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


def _externally_authorized(config, request: web.Request, *, allow_query_token: bool = True) -> bool:
    """The public auth judgment (D5): either Basic or the API Token passing allows the request (constant-time comparison)."""
    # API Token: either the Bearer header or ?token= hits (this branch is skipped when no token is configured)
    if config.api_token:
        candidates = _candidate_tokens(request) if allow_query_token else [_bearer_token(request)]
        for token in candidates:
            if token is None:
                continue
            if hmac.compare_digest(token, config.api_token):
                return True
    # Basic: the username and the password are compared in constant time respectively (this branch is skipped when Basic is not fully configured)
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
    """The unified access control: health allowed -> the double protection of internal endpoints -> public Basic/Bearer.

    The internal endpoint judgment is based on the **raw path** (request.raw_path,
    no percent-decoding): decoding the whole path would turn an in-segment %2F
    into /, making /sessions/{sid}/providers/p%2Fx/conversations/main/binding an
    8-segment path that slips past the judgment as a non-internal endpoint — and
    with no credential configured it would reach the handler. The raw path keeps
    %2F as-is, and the segment-count judgment is stable.
    """
    raw_path = request.raw_path.split("?", 1)[0]

    # The private managed API has a distinct per-instance bearer token. Its
    # handlers validate that token and the boot identifier themselves.
    if raw_path.startswith("/api/managed/v1/"):
        return await handler(request)

    # 1) Health check: never authed, any origin allowed (§8.1)
    if raw_path == "/api/health":
        return await handler(request)

    # 2) Internal endpoints: the D15 -> D16 checks in order
    if is_internal_path(raw_path):
        # Layer one: the loopback origin check (only the transport-layer peer address is trusted; a forged header has no effect)
        if not is_loopback(request.remote or ""):
            return _error(403, "forbidden", "internal endpoints only accept loopback connections")

        # The output-submit endpoint: the one-shot submit token in the body/header IS the credential
        # (it is not a turn token; the handler validates it against the waiting formatter job)
        if raw_path == OUTPUT_SUBMIT_PATH:
            return await handler(request)

        # Layer two: the turn-level token check (a constant-time comparison against the full in-flight turn token set)
        turn_manager = request.app[KEY_TURN_MANAGER]
        ctx = None
        for token in _candidate_tokens(request):
            ctx = turn_manager.resolve_token(token)
            if ctx is not None:
                break
        if ctx is None:
            if raw_path == WS_BATON_PATH:
                # A rejected WS handshake is a terminal state (exit code 3 on the baton side, no retry)
                return _error(403, "forbidden", "WS handshake token is missing or invalid")
            return _error(401, "unauthorized", "binding token is missing or invalid")

        # Pre-association: a hit token -> the turn context the connection belongs to (the consistency is rechecked at the attach validation)
        request[REQUEST_TURN_CTX] = ctx
        return await handler(request)

    # 3) MCP uses the public credentials on every request. Without configured
    # credentials it remains available only over a loopback connection.
    if raw_path == "/mcp":
        config = request.app[KEY_CONFIG]
        if config.has_auth():
            if not _externally_authorized(config, request, allow_query_token=False):
                return _error(
                    401,
                    "unauthorized",
                    "authentication required: Basic (username/password) or Bearer token",
                    www_authenticate=config.basic_ready,
                )
        elif not is_loopback(request.remote or ""):
            return _error(
                403,
                "forbidden",
                "MCP requires configured credentials for non-loopback connections",
            )
        return await handler(request)

    # 4) Static assets (paths outside /api and /ws): no auth (W4) — the UI itself contains no data;
    #    all data goes through /api and /ws authed per the existing policy
    if not is_api_or_ws_path(raw_path):
        return await handler(request)

    # This route accepts only a single-file grant, never a long-lived URL credential.
    if raw_path == "/api/fs/download-file" and request.method == "GET":
        path = consume_download_grant(request.app, request.query.get("ticket", ""))
        if path is None:
            return _error(401, "unauthorized", "download link expired or invalid; download again")
        request[REQUEST_DOWNLOAD_PATH] = path
        return await handler(request)

    # 5) Public APIs: allowed when no credential is configured (D5); when configured, Basic / Bearer must pass
    config = request.app[KEY_CONFIG]
    if config.has_auth() and not _externally_authorized(config, request):
        return _error(
            401,
            "unauthorized",
            "authentication required: Basic (username/password) or Bearer token",
            www_authenticate=config.basic_ready,
        )
    return await handler(request)

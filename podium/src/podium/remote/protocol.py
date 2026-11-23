"""The binary frame codec and forwarding rules of the `/connect/v1` tunnel
(design doc §7.2).

Every tunnel message is one binary WebSocket message:
`4-byte big-endian header length | UTF-8 JSON header | raw data`.
The JSON header carries `v` (always 1), `id` (the request id, or the literal
`connection` for hello/ready) and `type` (the frame name), plus the per-type
fields listed in the design. The data section carries request/response body
chunks (HTTP frames, 1 MiB per frame max) or one whole WebSocket message
(`ws_data`, bounded by the size announced in hello).

This module also owns the two header whitelists and the path rules that both
tunnel endpoints apply when constructing messages (design doc §7.2): the
connector builds local requests with the whitelisted request headers only and
emits `response_start` with the whitelisted response headers only.

Usage examples:
    frame = encode_frame({"v": 1, "id": rid, "type": "response_start",
                          "status": 200, "headers": {}}, b"")
    header, data = decode_frame(payload)
    headers = filter_request_headers(frame["headers"])
"""

from __future__ import annotations

import json
import struct
from typing import Any
from urllib.parse import unquote

PROTOCOL_VERSION = 1
CONNECTION_ID = "connection"

# §7.2: the JSON header is at most 16 KiB; HTTP data frames carry at most 1 MiB.
HEADER_MAX_BYTES = 16 * 1024
HTTP_DATA_MAX_BYTES = 1024 * 1024

_REQUEST_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"})

# §7.2 request whitelist; names are compared case-insensitively. Everything
# else (Host, Cookie, Authorization, Connection, Transfer-Encoding, Forwarded,
# X-Forwarded-*, ...) is dropped when the local request is built.
FORWARDED_REQUEST_HEADERS = frozenset(
    {
        "accept",
        "accept-language",
        "content-type",
        "content-encoding",
        "range",
        "if-none-match",
        "if-modified-since",
        "if-range",
        "if-match",
        "if-unmodified-since",
        "cache-control",
        "pragma",
    }
)

# §7.2 response whitelist; the connector emits only these in response_start.
FORWARDED_RESPONSE_HEADERS = frozenset(
    {
        "content-type",
        "content-encoding",
        "content-language",
        "content-disposition",
        "cache-control",
        "etag",
        "last-modified",
        "expires",
        "accept-ranges",
        "content-range",
        "x-podium-cache",
        "retry-after",
        "location",
    }
)

# The two WebSocket paths a remote client may open (§4, §7.2).
FORWARDED_WS_PATHS = frozenset({"/ws/client", "/ws/terminal"})


class ProtocolError(Exception):
    """A frame violates the wire contract; the session treats it as fatal (§7.2)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def encode_frame(header: dict[str, Any], data: bytes = b"") -> bytes:
    """Build one tunnel message: 4-byte length prefix + JSON header + data."""
    header_bytes = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(header_bytes) > HEADER_MAX_BYTES:
        raise ProtocolError("frame header exceeds the 16 KiB limit")
    return struct.pack(">I", len(header_bytes)) + header_bytes + data


def decode_frame(message: bytes) -> tuple[dict[str, Any], bytes]:
    """Split one tunnel message into (header, data); raise ProtocolError on any violation."""
    if len(message) < 4:
        raise ProtocolError("frame shorter than the 4-byte header length prefix")
    (header_len,) = struct.unpack(">I", message[:4])
    if header_len > HEADER_MAX_BYTES:
        raise ProtocolError("frame header exceeds the 16 KiB limit")
    if len(message) < 4 + header_len:
        raise ProtocolError("frame header is truncated")
    try:
        header = json.loads(message[4 : 4 + header_len].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProtocolError("frame header is not valid UTF-8 JSON") from exc
    if not isinstance(header, dict):
        raise ProtocolError("frame header is not a JSON object")
    if header.get("v") != PROTOCOL_VERSION:
        raise ProtocolError("frame header carries an unsupported protocol version")
    if not isinstance(header.get("id"), str) or not header.get("id"):
        raise ProtocolError("frame header is missing the id field")
    if not isinstance(header.get("type"), str) or not header.get("type"):
        raise ProtocolError("frame header is missing the type field")
    return header, message[4 + header_len :]


def strip_token_query(query: str) -> str:
    """Remove every `token` parameter from a forwarded query string (§7.2).

    Remote credentials must not travel into the local request as a query
    value — the local credential is added by the connector as a header.
    The remaining parameters keep their order and their raw spelling; a
    percent-encoded key that decodes to `token` is removed as well, because
    the local server decodes query keys the same way.
    """
    if not query:
        return ""
    kept: list[str] = []
    for part in query.split("&"):
        key = part.partition("=")[0]
        if key == "token" or unquote(key) == "token":
            continue
        kept.append(part)
    return "&".join(kept)


def validate_forwarded_path(path: str, *, websocket: bool) -> str:
    """Check a conductor-supplied path against the proxy allow-list (design doc §4).

    The check runs on the decoded path the frame carries: no backslash, no
    empty segment (`//`), no `.` or `..` segment, and only the prefixes the
    design forwards — `/web/` and the public `/api/*` routes for HTTP (the
    internal `/api/internal/*` and the local management `/api/conductor/*`
    are excluded), exactly `/ws/client` or `/ws/terminal` for WebSocket
    opens. The design's raw-path (percent-encoding) checks live on the
    conductor side; a violated rule raises ProtocolError and the request is
    never forwarded to the local podium.
    """
    if not isinstance(path, str) or not path.startswith("/"):
        raise ProtocolError("path must be an absolute local path")
    if "\\" in path or "//" in path:
        raise ProtocolError("path must not contain a backslash or an empty segment")
    segments = [segment for segment in path.split("/")[1:]]
    if any(segment in (".", "..") for segment in segments):
        raise ProtocolError("path must not contain . or .. segments")
    if websocket:
        if path not in FORWARDED_WS_PATHS:
            raise ProtocolError("only /ws/client and /ws/terminal may be forwarded")
        return path
    if path.startswith("/api/"):
        if path.startswith(("/api/internal/", "/api/conductor/")):
            raise ProtocolError("internal endpoints are never forwarded")
        return path
    if path.startswith("/web/") or path == "/web":
        return path
    raise ProtocolError("only /api and /web paths may be forwarded")


def validate_forwarded_method(method: str, path: str) -> str:
    """Check the method of an HTTP request frame; static files stay GET/HEAD (§4)."""
    if not isinstance(method, str) or method.upper() not in _REQUEST_METHODS:
        raise ProtocolError(f"method is not allowed through the tunnel: {method!r}")
    upper = method.upper()
    if (path.startswith("/web/") or path == "/web") and upper not in ("GET", "HEAD"):
        raise ProtocolError("static files accept GET and HEAD only")
    return upper


def filter_request_headers(headers: object) -> list[tuple[str, str]]:
    """Normalize a frame's request headers to (name, value) pairs, whitelist applied.

    The frame format allows a string or a list of strings per header name
    (a list repeats the field, order preserved); anything else is a protocol
    error. Unknown names are dropped here when the local request is built —
    the conductor applies the same whitelist before sending, so this is the
    second half of one wire contract, not a separate validation.
    """
    if headers is None:
        return []
    if not isinstance(headers, dict):
        raise ProtocolError("headers must be an object")
    pairs: list[tuple[str, str]] = []
    for name, value in headers.items():
        if not isinstance(name, str) or not name:
            raise ProtocolError("header names must be non-empty strings")
        values = value if isinstance(value, list) else [value]
        for item in values:
            if not isinstance(item, str):
                raise ProtocolError("header values must be strings")
            if name.lower() in FORWARDED_REQUEST_HEADERS:
                pairs.append((name, item))
    return pairs


def filter_response_headers(headers: object) -> dict[str, Any]:
    """Build the response_start header object: whitelist applied, values kept as-is.

    A value is a string or a list of strings (a list repeats the field, order
    preserved); the connector passes the local response's repeated whitelisted
    headers through as lists so the conductor can re-emit them faithfully.
    """
    filtered: dict[str, Any] = {}
    if headers is None:
        return filtered
    if not isinstance(headers, dict):
        raise ProtocolError("headers must be an object")
    for name, value in headers.items():
        if not isinstance(name, str) or not name:
            raise ProtocolError("header names must be non-empty strings")
        if name.lower() in FORWARDED_RESPONSE_HEADERS and name not in filtered:
            filtered[name] = value
    return filtered

"""The uniform JSON error shape and request body parsing (design doc §5.2 api/errors.py / §8.1).

Error shape: {"error": {"code": "...", "message": "..."}}
Status code semantics: 400 bad_request / 401 unauthorized / 404 not_found /
409 conflict (session_busy / turn_not_cancellable) / 500 internal.
"""

from __future__ import annotations

import json

from aiohttp import web

DEFAULT_PAGE_LIMIT = 50


def error_response(status: int, code: str, message: str) -> web.Response:
    """Construct the uniform error response."""
    return web.json_response({"error": {"code": code, "message": message}}, status=status)


def not_found(message: str = "resource not found") -> web.Response:
    return error_response(404, "not_found", message)


def bad_request(message: str) -> web.Response:
    return error_response(400, "bad_request", message)


async def parse_json_body(request: web.Request) -> dict | None:
    """Parse the JSON request body; None when invalid or not an object (the caller turns it into 400)."""

    def reject_non_finite(value: str) -> None:
        raise ValueError(f"non-finite JSON number: {value}")

    try:
        body = await request.json(
            loads=lambda text: json.loads(text, parse_constant=reject_non_finite)
        )
    except Exception:
        return None
    return body if isinstance(body, dict) else None


def parse_paging(request: web.Request) -> tuple[int, int]:
    """Parse ?limit= and ?offset= (defaulting to 50 / 0; invalid values take the defaults)."""

    def _int(name: str, default: int) -> int:
        raw = request.query.get(name)
        if raw is None:
            return default
        try:
            return int(raw)
        except ValueError:
            return default

    limit = max(_int("limit", DEFAULT_PAGE_LIMIT), 0)
    offset = max(_int("offset", 0), 0)
    return limit, offset

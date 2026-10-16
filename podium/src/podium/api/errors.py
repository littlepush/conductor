"""统一 JSON 错误形态与请求体解析（设计文档 §5.2 api/errors.py / §8.1）。

错误形态：{"error": {"code": "...", "message": "..."}}
状态码语义：400 bad_request / 401 unauthorized / 404 not_found /
409 conflict（session_busy / turn_not_cancellable）/ 500 internal。
"""

from __future__ import annotations

from aiohttp import web

DEFAULT_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 1000


def error_response(status: int, code: str, message: str) -> web.Response:
    """构造统一错误响应。"""
    return web.json_response({"error": {"code": code, "message": message}}, status=status)


def not_found(message: str = "资源不存在") -> web.Response:
    return error_response(404, "not_found", message)


def bad_request(message: str) -> web.Response:
    return error_response(400, "bad_request", message)


async def parse_json_body(request: web.Request) -> dict | None:
    """解析 JSON 请求体；非法或非对象返回 None（调用方转 400）。"""
    try:
        body = await request.json()
    except Exception:
        return None
    return body if isinstance(body, dict) else None


def parse_paging(request: web.Request) -> tuple[int, int]:
    """解析 ?limit= 与 ?offset=（默认 50 / 0；limit 上限 1000；非法取默认）。"""

    def _int(name: str, default: int) -> int:
        raw = request.query.get(name)
        if raw is None:
            return default
        try:
            return int(raw)
        except ValueError:
            return default

    limit = min(max(_int("limit", DEFAULT_PAGE_LIMIT), 0), MAX_PAGE_LIMIT)
    offset = max(_int("offset", 0), 0)
    return limit, offset

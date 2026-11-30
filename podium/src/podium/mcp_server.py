"""Streamable HTTP entry point and fixed tool catalog for Podium MCP clients."""

from __future__ import annotations

import copy
import json
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web

from podium import __version__
from podium.appkeys import KEY_CONFIG
from podium.auth import is_loopback

MCP_PATH = "/mcp"
MCP_PROTOCOL_VERSION = "2025-11-25"
MCP_FALLBACK_PROTOCOL_VERSION = "2025-03-26"
JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"

ToolHandler = Callable[[web.Request, dict[str, Any]], Awaitable[dict[str, Any]]]


def _string(*, description: str | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "string", "minLength": 1}
    if description is not None:
        schema["description"] = description
    return schema


def _page_properties() -> dict[str, Any]:
    return {
        "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
        "offset": {"type": "integer", "minimum": 0, "default": 0},
    }


def _object_schema(
    properties: dict[str, Any],
    *,
    required: tuple[str, ...] = (),
    **keywords: Any,
) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "$schema": JSON_SCHEMA_DIALECT,
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = list(required)
    schema.update(keywords)
    return schema


PROMPT_BLOCK_SCHEMA: dict[str, Any] = {
    "oneOf": [
        {
            "type": "object",
            "properties": {
                "type": {"const": "text"},
                "text": {"type": "string"},
            },
            "required": ["type", "text"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {
                "type": {"const": "resource_link"},
                "uri": _string(),
                "name": _string(),
            },
            "required": ["type", "uri"],
            "additionalProperties": False,
        },
    ]
}

PUBLISH_PROPERTIES: dict[str, Any] = {
    "text": _string(description="The task as non-empty plain text."),
    "prompt": {
        "type": "array",
        "minItems": 1,
        "items": PROMPT_BLOCK_SCHEMA,
        "description": "The task as ordered text and resource-link content blocks.",
    },
    "workdir": _string(description="The working directory for the task."),
    "provider": _string(),
    "conductor_template": _string(),
    "agent": _string(),
    "model": _string(),
    "thought_level": _string(),
    "auto_choose_enabled": {"type": "boolean", "default": False},
}

PUBLISH_CONTENT_CONSTRAINT: dict[str, Any] = {
    "oneOf": [
        {"required": ["text"], "not": {"required": ["prompt"]}},
        {"required": ["prompt"], "not": {"required": ["text"]}},
    ]
}

TEMPLATE_BODY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": _string(),
        "entry": _string(),
        "steps": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": {"type": "object"},
            "description": "Steps keyed by step ID. Podium validates the template step DSL.",
        },
        "final_response": {
            "type": "object",
            "properties": {"artifact": _string()},
            "required": ["artifact"],
            "additionalProperties": False,
        },
        "timeout_seconds": {"type": ["number", "null"], "exclusiveMinimum": 0},
        "max_parallel": {"type": "integer", "minimum": 1},
        "on_abnormal_exit": {"enum": ["restart", "resume"]},
        "max_resume_depth": {"type": "integer", "minimum": 1},
        "formatter": {
            "type": "object",
            "properties": {"provider": _string(), "agent": _string()},
            "required": ["provider"],
            "additionalProperties": False,
        },
        "inputs": {"type": "array", "items": _string(), "uniqueItems": True},
    },
    "required": ["name", "entry", "steps"],
    "additionalProperties": False,
}

ANSWER_PROPERTIES: dict[str, Any] = {
    "session_id": _string(),
    "turn_id": _string(),
    "verdict": _string(description="The exact option selected by the user."),
    "text": _string(description="The user's non-empty free-text answer."),
    "choice": _string(description="The exact option selected by the user."),
    "answers": {
        "type": "array",
        "minItems": 1,
        "items": {
            "type": "object",
            "properties": {
                "choice": {
                    "oneOf": [
                        _string(),
                        {"type": "array", "minItems": 1, "items": _string()},
                    ]
                },
                "text": _string(),
            },
            "anyOf": [{"required": ["choice"]}, {"required": ["text"]}],
            "additionalProperties": False,
        },
    },
    "decline": {"const": True},
}


def _exclusive_answer(required: str, *allowed: str) -> dict[str, Any]:
    answer_names = {"verdict", "text", "choice", "answers", "decline"}
    disallowed = sorted(answer_names - {required, *allowed})
    return {
        "required": [required],
        "not": {"anyOf": [{"required": [name]} for name in disallowed]},
    }


TOOL_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "name": "create_session",
        "description": (
            "Create a Podium session and immediately publish its first task. "
            "Provide a provider or conductor_template. This changes state."
        ),
        "inputSchema": _object_schema(
            PUBLISH_PROPERTIES,
            required=("workdir",),
            allOf=[
                PUBLISH_CONTENT_CONSTRAINT,
                {"anyOf": [{"required": ["provider"]}, {"required": ["conductor_template"]}]},
            ],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    {
        "name": "delete_template",
        "description": (
            "Permanently delete the specified revision of a Podium template. "
            "Deletion fails when another template refers to it."
        ),
        "inputSchema": _object_schema(
            {
                "name": _string(),
                "revision": {
                    "type": "string",
                    "pattern": "^[0-9a-f]{64}$",
                    "description": "The revision returned by get_template.",
                },
                "request_id": _string(description="A caller-supplied key for a safe retry."),
            },
            required=("name", "revision"),
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": True},
    },
    {
        "name": "get_session",
        "description": "Read one Podium session, including its active turn and queued count.",
        "inputSchema": _object_schema({"session_id": _string()}, required=("session_id",)),
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "get_template",
        "description": (
            "Read a complete Podium template and its revision. Use the revision when saving "
            "or deleting the template."
        ),
        "inputSchema": _object_schema({"name": _string()}, required=("name",)),
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "get_turn",
        "description": (
            "Read one turn, its result, errors, and any current user question. Present the "
            "current question and options before submitting the user's actual answer."
        ),
        "inputSchema": _object_schema(
            {"session_id": _string(), "turn_id": _string()},
            required=("session_id", "turn_id"),
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "list_messages",
        "description": (
            "List messages in a Podium session or, when turn_id is provided, in one turn."
        ),
        "inputSchema": _object_schema(
            {
                "session_id": _string(),
                "turn_id": _string(),
                **_page_properties(),
            },
            required=("session_id",),
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "list_sessions",
        "description": "List Podium sessions, optionally filtered by title or session ID.",
        "inputSchema": _object_schema({"q": {"type": "string"}, **_page_properties()}),
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "list_templates",
        "description": "List Podium template names and timestamps.",
        "inputSchema": _object_schema(_page_properties()),
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "list_turns",
        "description": (
            "List turns in one Podium session, newest first, with optional provider and mode "
            "filters."
        ),
        "inputSchema": _object_schema(
            {
                "session_id": _string(),
                "provider": _string(),
                "mode": {"enum": ["single", "orchestrated"]},
                **_page_properties(),
            },
            required=("session_id",),
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "publish_turn",
        "description": (
            "Publish another task to a Podium session. If the session is busy, this changes "
            "state by queuing one request instead of creating a turn immediately."
        ),
        "inputSchema": _object_schema(
            {"session_id": _string(), **PUBLISH_PROPERTIES},
            required=("session_id",),
            allOf=[PUBLISH_CONTENT_CONSTRAINT],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    {
        "name": "save_template",
        "description": (
            "Create or edit a Podium template. For an edit, pass original_name and the revision "
            "from get_template. Minimal body example: "
            '{"name":"review","entry":"check","steps":{"check":{"provider":"opencode",'
            '"config":"Review the change."}}}. This changes state.'
        ),
        "inputSchema": _object_schema(
            {
                "body": TEMPLATE_BODY_SCHEMA,
                "original_name": _string(),
                "revision": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                "request_id": _string(description="A caller-supplied key for a safe retry."),
            },
            required=("body",),
            dependentRequired={
                "original_name": ["revision"],
                "revision": ["original_name"],
            },
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    {
        "name": "submit_human_input",
        "description": (
            "Submit the user's actual answer to the current question for a turn. Read the "
            "current question with get_turn first. This changes state and can resume work."
        ),
        "inputSchema": _object_schema(
            ANSWER_PROPERTIES,
            required=("session_id", "turn_id"),
            oneOf=[
                _exclusive_answer("verdict"),
                _exclusive_answer("text"),
                _exclusive_answer("choice", "text"),
                _exclusive_answer("answers"),
                _exclusive_answer("decline"),
            ],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
)


async def _not_implemented(_request: web.Request, _arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "isError": True,
        "structuredContent": {
            "status": 501,
            "error": {
                "code": "tool_not_implemented",
                "message": "This Podium MCP tool is not implemented yet.",
            },
        },
    }


# This explicit table is the complete public MCP tool set. REST routes never add entries.
TOOL_HANDLERS: dict[str, ToolHandler] = {
    "create_session": _not_implemented,
    "delete_template": _not_implemented,
    "get_session": _not_implemented,
    "get_template": _not_implemented,
    "get_turn": _not_implemented,
    "list_messages": _not_implemented,
    "list_sessions": _not_implemented,
    "list_templates": _not_implemented,
    "list_turns": _not_implemented,
    "publish_turn": _not_implemented,
    "save_template": _not_implemented,
    "submit_human_input": _not_implemented,
}


def list_tools() -> list[dict[str, Any]]:
    """Return independent copies of the fixed tool definitions in name order."""
    return copy.deepcopy(list(TOOL_DEFINITIONS))


def _jsonrpc_result(request_id: str | int | None, result: dict[str, Any]) -> web.Response:
    return web.json_response({"jsonrpc": "2.0", "id": request_id, "result": result})


def _jsonrpc_error(
    request_id: str | int | None,
    code: int,
    message: str,
    *,
    status: int = 200,
    data: dict[str, Any] | None = None,
) -> web.Response:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return web.json_response({"jsonrpc": "2.0", "id": request_id, "error": error}, status=status)


def _accepts_streamable_http(request: web.Request) -> bool:
    accept = request.headers.get("Accept", "")
    media_types = {
        item.split(";", 1)[0].strip().lower() for item in accept.split(",") if item.strip()
    }
    return "application/json" in media_types and "text/event-stream" in media_types


def _listener_port(request: web.Request) -> int:
    transport = request.transport
    if transport is not None:
        socket_name = transport.get_extra_info("sockname")
        if isinstance(socket_name, tuple) and len(socket_name) >= 2:
            return int(socket_name[1])
    return int(request.app[KEY_CONFIG].port)


def _origin_host(host: str) -> str:
    try:
        parsed = urlsplit(f"//{host}")
        hostname = parsed.hostname or host
    except ValueError:
        hostname = host
    return f"[{hostname}]" if ":" in hostname and not hostname.startswith("[") else hostname


def _allowed_origins(request: web.Request) -> set[str]:
    config = request.app[KEY_CONFIG]
    allowed: set[str] = set()
    if config.cors_origin and config.cors_origin not in {"*", "null"}:
        allowed.add(config.cors_origin)

    port = _listener_port(request)
    host = config.host.strip()
    if host and host not in {"0.0.0.0", "::", "*"}:
        allowed.add(f"http://{_origin_host(host)}:{port}")
    if host in {"0.0.0.0", "::", "*"} or is_loopback(host):
        allowed.add(f"http://127.0.0.1:{port}")
        allowed.add(f"http://[::1]:{port}")
        allowed.add(f"http://localhost:{port}")
    return allowed


def _origin_allowed(request: web.Request) -> bool:
    origin = request.headers.get("Origin")
    if origin is None:
        return True
    if origin in {"*", "null"}:
        return False
    return origin in _allowed_origins(request)


async def _call_tool(request: web.Request, request_id: str | int, params: Any) -> web.Response:
    if not isinstance(params, dict) or set(params) - {"name", "arguments"}:
        return _jsonrpc_error(request_id, -32602, "Invalid tools/call parameters")
    name = params.get("name")
    arguments = params.get("arguments", {})
    if not isinstance(name, str) or not isinstance(arguments, dict):
        return _jsonrpc_error(request_id, -32602, "Invalid tools/call parameters")
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        return _jsonrpc_error(request_id, -32602, f"Unknown tool: {name}")
    result = await handler(request, arguments)
    structured = result.get("structuredContent")
    if "content" not in result and structured is not None:
        result["content"] = [
            {
                "type": "text",
                "text": json.dumps(
                    structured, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                ),
            }
        ]
    return _jsonrpc_result(request_id, result)


async def _dispatch_message(request: web.Request, message: Any) -> web.Response:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _jsonrpc_error(None, -32600, "Invalid JSON-RPC request")
    method = message.get("method")
    if not isinstance(method, str):
        return _jsonrpc_error(None, -32600, "Invalid JSON-RPC request")

    has_request_id = "id" in message
    request_id = message.get("id")
    if has_request_id and (isinstance(request_id, bool) or not isinstance(request_id, (str, int))):
        return _jsonrpc_error(None, -32600, "Request id must be a string or integer")
    if not has_request_id and method != "notifications/initialized":
        return _jsonrpc_error(None, -32600, "Request id must be a string or integer")

    if method == "initialize":
        params = message.get("params")
        if not isinstance(params, dict):
            return _jsonrpc_error(request_id, -32602, "Invalid initialize parameters")
        required = {"protocolVersion", "capabilities", "clientInfo"}
        if not required.issubset(params):
            return _jsonrpc_error(request_id, -32602, "Invalid initialize parameters")
        if not isinstance(params["protocolVersion"], str) or not isinstance(
            params["capabilities"], dict
        ):
            return _jsonrpc_error(request_id, -32602, "Invalid initialize parameters")
        client_info = params["clientInfo"]
        if (
            not isinstance(client_info, dict)
            or not isinstance(client_info.get("name"), str)
            or not isinstance(client_info.get("version"), str)
        ):
            return _jsonrpc_error(request_id, -32602, "Invalid initialize parameters")
        return _jsonrpc_result(
            request_id,
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "serverInfo": {"name": "podium", "version": __version__},
                "capabilities": {"tools": {}},
            },
        )

    protocol_version = request.headers.get("MCP-Protocol-Version", MCP_FALLBACK_PROTOCOL_VERSION)
    if protocol_version != MCP_PROTOCOL_VERSION:
        return _jsonrpc_error(
            request_id,
            -32600,
            "Unsupported MCP protocol version",
            status=400,
            data={"supported": [MCP_PROTOCOL_VERSION]},
        )

    if method == "notifications/initialized":
        if has_request_id:
            return _jsonrpc_error(None, -32600, "Notifications must not include an id")
        params = message.get("params", {})
        if not isinstance(params, dict):
            return _jsonrpc_error(None, -32600, "Invalid initialized notification")
        return web.Response(status=202)
    if method == "ping":
        return _jsonrpc_result(request_id, {})
    if method == "tools/list":
        params = message.get("params", {})
        if not isinstance(params, dict) or set(params) - {"cursor"} or params.get("cursor"):
            return _jsonrpc_error(request_id, -32602, "Invalid tools/list parameters")
        return _jsonrpc_result(request_id, {"tools": list_tools()})
    if method == "tools/call":
        return await _call_tool(request, request_id, message.get("params"))
    return _jsonrpc_error(request_id, -32601, f"Method not found: {method}")


async def handle_mcp(request: web.Request) -> web.Response:
    """Handle one stateless MCP JSON-RPC message over Streamable HTTP."""
    if request.method != "POST":
        return web.json_response(
            {"error": {"code": "method_not_allowed", "message": "Use POST for /mcp."}},
            status=405,
            headers={"Allow": "POST"},
        )
    if request.query_string:
        return web.json_response(
            {
                "error": {
                    "code": "invalid_request",
                    "message": "The /mcp URL does not accept query parameters.",
                }
            },
            status=400,
        )
    if not _origin_allowed(request):
        return web.json_response(
            {"error": {"code": "forbidden", "message": "Origin is not allowed."}},
            status=403,
        )
    if request.content_type.lower() != "application/json":
        return web.json_response(
            {
                "error": {
                    "code": "unsupported_media_type",
                    "message": "Content-Type must be application/json.",
                }
            },
            status=415,
        )
    if not _accepts_streamable_http(request):
        return web.json_response(
            {
                "error": {
                    "code": "not_acceptable",
                    "message": "Accept must include application/json and text/event-stream.",
                }
            },
            status=406,
        )
    try:
        body = await request.read()
    except web.HTTPRequestEntityTooLarge:
        return web.json_response(
            {"error": {"code": "request_too_large", "message": "Request body is too large."}},
            status=413,
        )
    try:
        message = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _jsonrpc_error(None, -32700, "Parse error")
    return await _dispatch_message(request, message)


def register_routes(app: web.Application) -> None:
    """Register the exact Podium MCP endpoint before the final wildcard route."""
    app.router.add_route("*", MCP_PATH, handle_mcp)

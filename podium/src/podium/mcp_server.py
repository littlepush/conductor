"""Streamable HTTP entry point and fixed tool catalog for Podium MCP clients."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from aiohttp import web

from podium import __version__
from podium.api.ownership import owned_turn
from podium.api.templates import _agent_ids_for_body
from podium.api.turns import submit_human_input_value
from podium.appkeys import KEY_CONFIG, KEY_STORE
from podium.auth import is_loopback
from podium.conductor.human_request import WAIT_KIND_DECLARED
from podium.ids import now_ts
from podium.publishing import PublishFailure, create_published_session, publish_session_turn
from podium.serializers import message_to_api, turn_to_api, waiting_request_to_api
from podium.store import Store, TemplateWriteError, template_content_fingerprint

MCP_PATH = "/mcp"
MCP_PROTOCOL_VERSION = "2025-11-25"
MCP_FALLBACK_PROTOCOL_VERSION = "2025-03-26"
JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"

ToolHandler = Callable[
    [web.Request, dict[str, Any]], Awaitable[dict[str, Any] | web.StreamResponse]
]

DEFAULT_PAGE_LIMIT = 20
MAX_PAGE_LIMIT = 100

# The JSON-RPC id of the current tools/call request, stored per request so the
# get_turn monitor can echo it in its final frames without widening the
# signature shared by every tool handler.
MCP_REQUEST_ID_KEY: web.RequestKey = web.RequestKey("podium.mcp_request_id", object)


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
PUBLISH_ARGUMENT_NAMES = set(PUBLISH_PROPERTIES)
PUBLISH_STRING_ARGUMENTS = {
    "text",
    "workdir",
    "provider",
    "conductor_template",
    "agent",
    "model",
    "thought_level",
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
            "Read one turn, its result, errors, and any current user question. With "
            "monitor:true the reply is an SSE stream that stays open until the turn "
            "reaches a terminal status; pass after_seq to resume the event cursor "
            "after a disconnect. Present the current question and options before "
            "submitting the user's actual answer."
        ),
        "inputSchema": _object_schema(
            {
                "session_id": _string(),
                "turn_id": _string(),
                "monitor": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Monitor the turn over SSE until it reaches a terminal status."
                    ),
                },
                "after_seq": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 0,
                    "description": (
                        "Event cursor to resume an interrupted monitor; requires monitor:true."
                    ),
                },
            },
            required=("session_id", "turn_id"),
            allOf=[
                {
                    "if": {"required": ["after_seq"]},
                    "then": {
                        "required": ["monitor"],
                        "properties": {"monitor": {"const": True}},
                    },
                }
            ],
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


def _tool_success(value: dict[str, Any]) -> dict[str, Any]:
    return {"isError": False, "structuredContent": value}


def _tool_error(
    status: int,
    code: str,
    message: str,
    *,
    details: Any | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return {
        "isError": True,
        "structuredContent": {"status": status, "error": error},
    }


def _argument_error(message: str) -> dict[str, Any]:
    return _tool_error(400, "invalid_arguments", message)


def _validate_argument_names(
    arguments: dict[str, Any],
    *,
    allowed: set[str],
    required_strings: tuple[str, ...] = (),
) -> dict[str, Any] | None:
    unknown = sorted(set(arguments) - allowed)
    if unknown:
        return _argument_error(f"Unknown argument: {unknown[0]}")
    for name in required_strings:
        value = arguments.get(name)
        if not isinstance(value, str) or not value.strip():
            return _argument_error(f"{name} must be a non-empty string")
    return None


def _parse_page(arguments: dict[str, Any]) -> tuple[int, int, dict[str, Any] | None]:
    limit = arguments.get("limit", DEFAULT_PAGE_LIMIT)
    offset = arguments.get("offset", 0)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_PAGE_LIMIT:
        return 0, 0, _argument_error("limit must be an integer from 1 to 100")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return 0, 0, _argument_error("offset must be a non-negative integer")
    return limit, offset, None


def _session_summary(
    row: dict[str, Any],
    *,
    active_turn: dict[str, Any] | None,
    last_turn_status: str | None,
    last_turn_created_at: str | None,
    waiting_human: bool,
) -> dict[str, Any]:
    return {
        "session_id": row["session_id"],
        "title": row["title"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "last_turn_status": last_turn_status,
        "last_turn_created_at": last_turn_created_at,
        "active_turn_id": active_turn["turn_id"] if active_turn is not None else None,
        "waiting_human": waiting_human,
    }


def _turn_summary(row: dict[str, Any]) -> dict[str, Any]:
    view = turn_to_api(row)
    return {
        "session_id": view["session_id"],
        "turn_id": view["turn_id"],
        "status": view["status"],
        "created_at": view["created_at"],
        "mode": view["mode"],
        "provider": view.get("provider"),
        "template_name": view.get("template_name"),
        "prompt_summary": view.get("prompt_summary"),
        "started_at": view.get("started_at"),
        "finished_at": view.get("finished_at"),
    }


async def _list_sessions(request: web.Request, arguments: dict[str, Any]) -> dict[str, Any]:
    error = _validate_argument_names(arguments, allowed={"q", "limit", "offset"})
    if error is not None:
        return error
    query = arguments.get("q", "")
    if not isinstance(query, str):
        return _argument_error("q must be a string")
    limit, offset, error = _parse_page(arguments)
    if error is not None:
        return error
    rows, total = await request.app[KEY_STORE].list_sessions(limit, offset, query.strip() or None)
    items = [
        _session_summary(
            row,
            active_turn=active_turn,
            last_turn_status=last_turn_status,
            last_turn_created_at=last_turn_created_at,
            waiting_human=waiting_human,
        )
        for (
            row,
            active_turn,
            last_turn_status,
            last_turn_created_at,
            waiting_human,
            _first_template_name,
        ) in rows
    ]
    return _tool_success({"items": items, "total": total})


async def _get_session(request: web.Request, arguments: dict[str, Any]) -> dict[str, Any]:
    error = _validate_argument_names(
        arguments,
        allowed={"session_id"},
        required_strings=("session_id",),
    )
    if error is not None:
        return error
    session_id = arguments["session_id"]
    store = request.app[KEY_STORE]
    row = await store.get_session(session_id)
    if row is None:
        return _tool_error(404, "not_found", f"session not found: {session_id}")
    active_turn = await store.get_active_turn(session_id)
    detail = _session_summary(
        row,
        active_turn=active_turn,
        last_turn_status=await store.get_last_turn_status(session_id),
        last_turn_created_at=await store.get_last_turn_created_at(session_id),
        waiting_human=(
            active_turn is not None and await store.turn_is_waiting_human(active_turn["turn_id"])
        ),
    )
    detail.update(
        {
            "default_provider": row.get("default_provider"),
            "default_model": row.get("default_model"),
            "default_workdir": row.get("default_workdir"),
            "first_template_name": await store.get_first_template_name(session_id),
            "queued_count": await store.count_queued_tasks(session_id),
        }
    )
    return _tool_success(detail)


async def _list_turns(request: web.Request, arguments: dict[str, Any]) -> dict[str, Any]:
    error = _validate_argument_names(
        arguments,
        allowed={"session_id", "provider", "mode", "limit", "offset"},
        required_strings=("session_id",),
    )
    if error is not None:
        return error
    provider = arguments.get("provider")
    if "provider" in arguments and (not isinstance(provider, str) or not provider.strip()):
        return _argument_error("provider must be a non-empty string")
    mode = arguments.get("mode")
    if "mode" in arguments and (
        not isinstance(mode, str) or mode not in {"single", "orchestrated"}
    ):
        return _argument_error("mode must be single or orchestrated")
    limit, offset, error = _parse_page(arguments)
    if error is not None:
        return error
    session_id = arguments["session_id"]
    store = request.app[KEY_STORE]
    if not await store.session_exists(session_id):
        return _tool_error(404, "not_found", f"session not found: {session_id}")
    rows, total = await store.list_turns(
        session_id,
        limit,
        offset,
        provider=provider,
        mode=mode,
    )
    return _tool_success({"items": [_turn_summary(row) for row in rows], "total": total})


async def _turn_detail(store: Store, row: dict[str, Any]) -> dict[str, Any]:
    """Build the complete TurnDetail shared by ordinary reads and SSE monitoring."""
    view = turn_to_api(row)
    detail = _turn_summary(row)
    detail.update(
        {
            "workdir": view["workdir"],
            "steps_total": view["steps_total"],
            "auto_choose_enabled": view["auto_choose_enabled"],
            "agent": view.get("agent"),
            "model": view.get("model"),
            "thought_level": view.get("thought_level"),
            "response": view.get("response"),
            "error_code": view.get("error_code"),
            "error_message": view.get("error_message"),
            "stop_reason": view.get("stop_reason"),
            "resumed_from": view.get("resumed_from"),
            "duration_ms": view.get("duration_ms"),
        }
    )
    waiting = await store.get_waiting_human_job(row["turn_id"])
    detail["wait_kind"] = (
        (waiting.get("wait_kind") or WAIT_KIND_DECLARED) if waiting is not None else None
    )
    detail["waiting_request"] = (
        waiting_request_to_api(waiting.get("waiting_request_json")) if waiting is not None else None
    )
    return detail


async def _get_turn(
    request: web.Request, arguments: dict[str, Any]
) -> dict[str, Any] | web.StreamResponse:
    error = _validate_argument_names(
        arguments,
        allowed={"session_id", "turn_id", "monitor", "after_seq"},
        required_strings=("session_id", "turn_id"),
    )
    if error is not None:
        return error
    monitor = arguments.get("monitor", False)
    if not isinstance(monitor, bool):
        return _argument_error("monitor must be a boolean")
    after_seq = arguments.get("after_seq", 0)
    if "after_seq" in arguments:
        if not monitor:
            return _argument_error("after_seq requires monitor to be true")
        if isinstance(after_seq, bool) or not isinstance(after_seq, int) or after_seq < 0:
            return _argument_error("after_seq must be an integer of at least 0")
    session_id = arguments["session_id"]
    turn_id = arguments["turn_id"]
    store = request.app[KEY_STORE]
    row = await owned_turn(store, session_id, turn_id)
    if row is None:
        return _tool_error(
            404,
            "not_found",
            f"turn not found or does not belong to this session: {turn_id}",
        )
    detail = await _turn_detail(store, row)
    if monitor:
        # Imported here: podium.mcp_monitor reuses this module's TurnDetail and
        # tool-result builders, so its import must wait until this module exists.
        from podium.mcp_monitor import monitor_turn

        return await monitor_turn(
            store,
            request,
            request_id=request[MCP_REQUEST_ID_KEY],
            session_id=session_id,
            turn_id=turn_id,
            after_seq=after_seq,
            initial_detail=detail,
        )
    return _tool_success(detail)


async def _list_messages(request: web.Request, arguments: dict[str, Any]) -> dict[str, Any]:
    error = _validate_argument_names(
        arguments,
        allowed={"session_id", "turn_id", "limit", "offset"},
        required_strings=("session_id",),
    )
    if error is not None:
        return error
    turn_id = arguments.get("turn_id")
    if "turn_id" in arguments and (not isinstance(turn_id, str) or not turn_id.strip()):
        return _argument_error("turn_id must be a non-empty string")
    limit, offset, error = _parse_page(arguments)
    if error is not None:
        return error
    session_id = arguments["session_id"]
    store = request.app[KEY_STORE]
    if turn_id is not None:
        if await owned_turn(store, session_id, turn_id) is None:
            return _tool_error(
                404,
                "not_found",
                f"turn not found or does not belong to this session: {turn_id}",
            )
        rows, total = await store.list_messages_by_turn(turn_id, limit, offset)
    else:
        if not await store.session_exists(session_id):
            return _tool_error(404, "not_found", f"session not found: {session_id}")
        rows, total = await store.list_messages_by_session(session_id, limit, offset)
    return _tool_success({"items": [message_to_api(row) for row in rows], "total": total})


async def _list_templates(request: web.Request, arguments: dict[str, Any]) -> dict[str, Any]:
    error = _validate_argument_names(arguments, allowed={"limit", "offset"})
    if error is not None:
        return error
    limit, offset, error = _parse_page(arguments)
    if error is not None:
        return error
    rows, total = await request.app[KEY_STORE].list_templates(limit, offset)
    return _tool_success(
        {
            "items": [
                {
                    "name": row["name"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
                for row in rows
            ],
            "total": total,
        }
    )


async def _get_template(request: web.Request, arguments: dict[str, Any]) -> dict[str, Any]:
    error = _validate_argument_names(
        arguments,
        allowed={"name"},
        required_strings=("name",),
    )
    if error is not None:
        return error
    name = arguments["name"]
    row = await request.app[KEY_STORE].get_template_with_canvas(name)
    if row is None:
        return _tool_error(404, "not_found", f"template not found: {name}")
    body = json.loads(row["body_json"])
    canvas = json.loads(row["canvas_json"]) if row["canvas_json"] is not None else None
    return _tool_success(
        {
            "name": row["name"],
            "body": body,
            "revision": template_content_fingerprint({"body": body, "canvas": canvas}),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    )


def _valid_template_revision(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _template_write_error(error: TemplateWriteError) -> dict[str, Any]:
    status = 404 if error.code == "template_not_found" else 400
    if error.code in {
        "template_changed",
        "template_exists",
        "template_in_use",
        "request_id_conflict",
    }:
        status = 409
    return _tool_error(status, error.code, error.message, details=error.details)


def _template_request_id(arguments: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    if "request_id" not in arguments:
        return str(uuid4()), None
    request_id = arguments.get("request_id")
    if not isinstance(request_id, str) or not request_id.strip():
        return "", _argument_error("request_id must be a non-empty string")
    return request_id, None


async def _save_template(request: web.Request, arguments: dict[str, Any]) -> dict[str, Any]:
    error = _validate_argument_names(
        arguments,
        allowed={"body", "original_name", "revision", "request_id"},
    )
    if error is not None:
        return error
    body = arguments.get("body")
    if not isinstance(body, dict):
        return _argument_error("body must be an object")
    has_original_name = "original_name" in arguments
    has_revision = "revision" in arguments
    if has_original_name != has_revision:
        return _argument_error("original_name and revision must be provided together")
    original_name = arguments.get("original_name")
    revision = arguments.get("revision")
    if has_original_name:
        if not isinstance(original_name, str) or not original_name.strip():
            return _argument_error("original_name must be a non-empty string")
        if not _valid_template_revision(revision):
            return _argument_error("revision must be 64 lowercase hexadecimal characters")
    request_id, error = _template_request_id(arguments)
    if error is not None:
        return error
    try:
        fingerprint = template_content_fingerprint(
            {
                "tool": "save_template",
                "body": body,
                "original_name": original_name,
                "revision": revision,
            }
        )
    except ValueError:
        return _argument_error("body must not contain non-finite numbers")
    store = request.app[KEY_STORE]
    try:
        result = await store.save_template_atomic(
            original_name=original_name,
            original=None,
            body=body,
            canvas=None,
            request_id=request_id,
            request_fingerprint=fingerprint,
            updated_at=now_ts(),
            agent_ids_by_provider=await _agent_ids_for_body(store, body),
            expected_revision=revision,
            preserve_canvas=has_original_name,
        )
    except TemplateWriteError as exc:
        return _template_write_error(exc)
    current = result.get("current") is True
    response = {
        "name": result["name"],
        "committed": True,
        "replayed": bool(result.get("replayed")),
        "current": current,
        "revision": (
            template_content_fingerprint({"body": result["body"], "canvas": result["canvas"]})
            if current
            else None
        ),
        "affected_parents": result.get("affected_parents", []),
        "warnings": result.get("warnings", []),
        "issues": result.get("issues", []),
    }
    return _tool_success(response)


async def _delete_template(request: web.Request, arguments: dict[str, Any]) -> dict[str, Any]:
    error = _validate_argument_names(
        arguments,
        allowed={"name", "revision", "request_id"},
        required_strings=("name", "revision"),
    )
    if error is not None:
        return error
    revision = arguments["revision"]
    if not _valid_template_revision(revision):
        return _argument_error("revision must be 64 lowercase hexadecimal characters")
    request_id, error = _template_request_id(arguments)
    if error is not None:
        return error
    name = arguments["name"]
    fingerprint = template_content_fingerprint(
        {"tool": "delete_template", "name": name, "revision": revision}
    )
    try:
        result = await request.app[KEY_STORE].delete_template_atomic(
            name=name,
            original=None,
            request_id=request_id,
            request_fingerprint=fingerprint,
            updated_at=now_ts(),
            expected_revision=revision,
        )
    except TemplateWriteError as exc:
        return _template_write_error(exc)
    return _tool_success(
        {
            "deleted": result["deleted"],
            "replayed": bool(result.get("replayed")),
            "committed": True,
        }
    )


def _publish_error(error: PublishFailure) -> dict[str, Any]:
    code = "invalid_arguments" if error.code == "bad_request" else error.code
    return _tool_error(error.status, code, error.message)


def _validate_prompt_block(block: Any, index: int) -> dict[str, Any] | None:
    if not isinstance(block, dict):
        return _argument_error(f"prompt[{index}] must be an object")
    block_type = block.get("type")
    if block_type == "text":
        unknown = sorted(set(block) - {"type", "text"})
        if unknown:
            return _argument_error(f"Unknown prompt[{index}] argument: {unknown[0]}")
        if not isinstance(block.get("text"), str):
            return _argument_error(f"prompt[{index}].text must be a string")
        return None
    if block_type == "resource_link":
        unknown = sorted(set(block) - {"type", "uri", "name"})
        if unknown:
            return _argument_error(f"Unknown prompt[{index}] argument: {unknown[0]}")
        uri = block.get("uri")
        if not isinstance(uri, str) or not uri:
            return _argument_error(f"prompt[{index}].uri must be a non-empty string")
        if "name" in block:
            name = block["name"]
            if not isinstance(name, str) or not name:
                return _argument_error(f"prompt[{index}].name must be a non-empty string")
        return None
    return _argument_error(f"prompt[{index}].type must be text or resource_link")


def _validate_publish_arguments(
    arguments: dict[str, Any], *, require_creation_fields: bool
) -> dict[str, Any] | None:
    for name in PUBLISH_STRING_ARGUMENTS:
        if name not in arguments:
            continue
        value = arguments[name]
        if not isinstance(value, str) or not value.strip():
            return _argument_error(f"{name} must be a non-empty string")
    if "auto_choose_enabled" in arguments and not isinstance(
        arguments["auto_choose_enabled"], bool
    ):
        return _argument_error("auto_choose_enabled must be a boolean")

    has_text = "text" in arguments
    has_prompt = "prompt" in arguments
    if has_text == has_prompt:
        return _argument_error("provide exactly one of text or prompt")
    if has_prompt:
        prompt = arguments["prompt"]
        if not isinstance(prompt, list) or not prompt:
            return _argument_error("prompt must be a non-empty array")
        for index, block in enumerate(prompt):
            error = _validate_prompt_block(block, index)
            if error is not None:
                return error

    if require_creation_fields:
        if "workdir" not in arguments:
            return _argument_error("workdir is required")
        if "provider" not in arguments and "conductor_template" not in arguments:
            return _argument_error("provider or conductor_template is required")
    return None


async def _create_session(request: web.Request, arguments: dict[str, Any]) -> dict[str, Any]:
    error = _validate_argument_names(arguments, allowed=PUBLISH_ARGUMENT_NAMES)
    if error is not None:
        return error
    error = _validate_publish_arguments(arguments, require_creation_fields=True)
    if error is not None:
        return error
    try:
        result = await create_published_session(request.app, arguments)
    except PublishFailure as exc:
        return _publish_error(exc)
    return _tool_success(result)


async def _publish_turn(request: web.Request, arguments: dict[str, Any]) -> dict[str, Any]:
    error = _validate_argument_names(
        arguments,
        allowed={"session_id", *PUBLISH_ARGUMENT_NAMES},
        required_strings=("session_id",),
    )
    if error is not None:
        return error
    body = {name: value for name, value in arguments.items() if name != "session_id"}
    error = _validate_publish_arguments(body, require_creation_fields=False)
    if error is not None:
        return error
    try:
        result = await publish_session_turn(request.app, arguments["session_id"], body)
    except PublishFailure as exc:
        return _publish_error(exc)
    return _tool_success(result)


def _validate_answer_item(item: Any, index: int) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return _argument_error(f"answers[{index}] must be an object")
    unknown = sorted(set(item) - {"choice", "text"})
    if unknown:
        return _argument_error(f"Unknown answers[{index}] argument: {unknown[0]}")
    if not item or not set(item) & {"choice", "text"}:
        return _argument_error(f"answers[{index}] requires choice or text")
    if "choice" in item:
        choice = item["choice"]
        if isinstance(choice, str):
            if not choice.strip():
                return _argument_error(f"answers[{index}].choice must be non-empty")
        elif isinstance(choice, list):
            if not choice or any(
                not isinstance(value, str) or not value.strip() for value in choice
            ):
                return _argument_error(f"answers[{index}].choice must contain non-empty strings")
        else:
            return _argument_error(
                f"answers[{index}].choice must be a string or an array of strings"
            )
    if "text" in item:
        text = item["text"]
        if not isinstance(text, str) or not text.strip():
            return _argument_error(f"answers[{index}].text must be a non-empty string")
    return None


def _validate_answer_arguments(arguments: dict[str, Any]) -> dict[str, Any] | None:
    answer_names = {"verdict", "text", "choice", "answers", "decline"}
    present = set(arguments) & answer_names
    allowed_forms = [
        {"verdict"},
        {"text"},
        {"choice"},
        {"choice", "text"},
        {"answers"},
        {"decline"},
    ]
    if present not in allowed_forms:
        return _argument_error(
            "provide exactly one answer form: verdict, text, choice with optional text, "
            "answers, or decline"
        )
    for name in ("verdict", "text", "choice"):
        if name in arguments:
            value = arguments[name]
            if not isinstance(value, str) or not value.strip():
                return _argument_error(f"{name} must be a non-empty string")
    if "decline" in arguments and arguments["decline"] is not True:
        return _argument_error("decline must be true")
    if "answers" in arguments:
        answers = arguments["answers"]
        if not isinstance(answers, list) or not answers:
            return _argument_error("answers must be a non-empty array")
        for index, item in enumerate(answers):
            error = _validate_answer_item(item, index)
            if error is not None:
                return error
    return None


async def _submit_human_input(request: web.Request, arguments: dict[str, Any]) -> dict[str, Any]:
    error = _validate_argument_names(
        arguments,
        allowed=set(ANSWER_PROPERTIES),
        required_strings=("session_id", "turn_id"),
    )
    if error is not None:
        return error
    error = _validate_answer_arguments(arguments)
    if error is not None:
        return error
    body = {
        name: value for name, value in arguments.items() if name not in {"session_id", "turn_id"}
    }
    result = await submit_human_input_value(
        request.app,
        arguments["session_id"],
        arguments["turn_id"],
        body,
    )
    if result.status < 400:
        return _tool_success(result.payload)
    error_body = result.payload["error"]
    code = "invalid_arguments" if result.status == 400 else error_body["code"]
    return _tool_error(result.status, code, error_body["message"])


# This explicit table is the complete public MCP tool set. REST routes never add entries.
TOOL_HANDLERS: dict[str, ToolHandler] = {
    "create_session": _create_session,
    "delete_template": _delete_template,
    "get_session": _get_session,
    "get_template": _get_template,
    "get_turn": _get_turn,
    "list_messages": _list_messages,
    "list_sessions": _list_sessions,
    "list_templates": _list_templates,
    "list_turns": _list_turns,
    "publish_turn": _publish_turn,
    "save_template": _save_template,
    "submit_human_input": _submit_human_input,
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


def _complete_tool_result(result: dict[str, Any]) -> dict[str, Any]:
    """Attach the compact JSON text content matching the structured result.

    Shared by the ordinary tool dispatch and the monitor's final frames so both
    serialize the same structured result identically.
    """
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
    return result


def _protocol_version_supported(request: web.Request) -> bool:
    protocol_version = request.headers.get("MCP-Protocol-Version", MCP_FALLBACK_PROTOCOL_VERSION)
    return protocol_version == MCP_PROTOCOL_VERSION


def _unsupported_version_error(request_id: str | int | None) -> web.Response:
    return _jsonrpc_error(
        request_id,
        -32600,
        "Unsupported MCP protocol version",
        status=400,
        data={"supported": [MCP_PROTOCOL_VERSION]},
    )


def _is_client_response_message(message: dict[str, Any]) -> bool:
    """Classify a method-less message as a client response per the MCP schema."""
    if ("result" in message) == ("error" in message):
        # A response carries exactly one of result and error.
        return False
    if "id" in message and (
        isinstance(message["id"], bool) or not isinstance(message["id"], (str, int))
    ):
        return False
    if "result" in message:
        return isinstance(message["result"], dict)
    error = message["error"]
    if not isinstance(error, dict):
        return False
    code = error.get("code")
    if isinstance(code, bool) or not isinstance(code, (int, float)):
        return False
    return isinstance(error.get("message"), str)


_QVALUE_PATTERN = re.compile(r"(?:0(?:\.\d{0,3})?|1(?:\.0{0,3})?)")


def _media_range_is_acceptable(media_range: str, media_type: str) -> bool:
    """Judge one Accept media range against ``media_type``.

    The type name before the first semicolon is stripped, lowercased, and
    compared exactly, so wildcard ranges never match. A range without a q
    parameter has q=1. A q parameter that is missing its value, empty after
    stripping, malformed, out of range, or repeated inside one range makes the
    whole range unacceptable. Any other parameter, with or without a value, is
    ignored.
    """
    type_name, _, parameter_section = media_range.partition(";")
    if type_name.strip().lower() != media_type:
        return False
    q_value = 1.0
    seen_q = False
    for parameter in parameter_section.split(";"):
        name, _, value = parameter.partition("=")
        if name.strip().lower() != "q":
            continue
        value = value.strip()
        if seen_q or not value or _QVALUE_PATTERN.fullmatch(value) is None:
            return False
        q_value = float(value)
        seen_q = True
    return q_value > 0


def _accepts_streamable_http(request: web.Request) -> bool:
    """Require an explicit nonzero offer of both Streamable HTTP media types."""
    accept = request.headers.get("Accept", "")
    return all(
        any(
            _media_range_is_acceptable(media_range, media_type) for media_range in accept.split(",")
        )
        for media_type in ("application/json", "text/event-stream")
    )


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


async def _call_tool(
    request: web.Request, request_id: str | int, params: Any
) -> web.StreamResponse:
    if not isinstance(params, dict) or set(params) - {"name", "arguments"}:
        return _jsonrpc_error(request_id, -32602, "Invalid tools/call parameters")
    name = params.get("name")
    arguments = params.get("arguments", {})
    if not isinstance(name, str) or not isinstance(arguments, dict):
        return _jsonrpc_error(request_id, -32602, "Invalid tools/call parameters")
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        return _jsonrpc_error(request_id, -32602, f"Unknown tool: {name}")
    request[MCP_REQUEST_ID_KEY] = request_id
    result = await handler(request, arguments)
    if isinstance(result, web.StreamResponse):
        # A monitoring stream was already started and writes its own frames.
        return result
    return _jsonrpc_result(request_id, _complete_tool_result(result))


async def _dispatch_message(request: web.Request, message: Any) -> web.StreamResponse:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _jsonrpc_error(None, -32600, "Invalid JSON-RPC request")
    method = message.get("method")
    if "method" in message and not isinstance(method, str):
        return _jsonrpc_error(None, -32600, "Invalid JSON-RPC request")

    has_request_id = "id" in message
    request_id = message.get("id")
    if has_request_id and (isinstance(request_id, bool) or not isinstance(request_id, (str, int))):
        return _jsonrpc_error(None, -32600, "Request id must be a string or integer")

    if "method" not in message:
        # Only a well-formed client response message is accepted here.
        if not _is_client_response_message(message):
            return _jsonrpc_error(None, -32600, "Invalid JSON-RPC request")
        if not _protocol_version_supported(request):
            return _unsupported_version_error(None)
        return web.Response(status=202)

    if not has_request_id:
        # Notifications are never dispatched: after the protocol version check
        # they are acknowledged with 202 without reading their params.
        if not _protocol_version_supported(request):
            return _unsupported_version_error(None)
        return web.Response(status=202)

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

    if not _protocol_version_supported(request):
        return _unsupported_version_error(request_id)
    if method == "notifications/initialized":
        return _jsonrpc_error(None, -32600, "Notifications must not include an id")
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


async def handle_mcp(request: web.Request) -> web.StreamResponse:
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

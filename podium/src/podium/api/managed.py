"""Private HTTP API used by Site to control one managed Podium instance."""

from __future__ import annotations

import hmac
import os
from datetime import datetime
from typing import Any
from uuid import UUID

from aiohttp import web

from podium.appkeys import KEY_BATON_LIMITER, KEY_CONFIG, KEY_MANAGED_SERVICE
from podium.managed_store import ManagedConflict
from podium.provider_checkpoint import validate_provider_home

PREFIX = "/api/managed/v1"


def _error(status: int, code: str, message: str) -> web.Response:
    return web.json_response({"error": {"code": code, "message": message}}, status=status)


def _authorized(request: web.Request) -> bool:
    config = request.app[KEY_CONFIG]
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    return bool(
        scheme.lower() == "bearer"
        and config.managed_token
        and hmac.compare_digest(token.strip(), config.managed_token)
    )


def _check_request(request: web.Request, *, require_epoch: bool) -> int | web.Response:
    if not _authorized(request):
        return _error(401, "unauthorized", "a valid managed instance token is required")
    config = request.app[KEY_CONFIG]
    if request.headers.get("X-Podium-Boot-ID") != config.managed_boot_id:
        return _error(409, "instance_restarted", "the instance boot identifier changed")
    if not require_epoch:
        return 0
    raw = request.headers.get("X-Podium-Session-Epoch")
    try:
        value = int(raw or "")
    except ValueError:
        return _error(400, "bad_request", "X-Podium-Session-Epoch must be a non-negative integer")
    if value < 0:
        return _error(400, "bad_request", "X-Podium-Session-Epoch must be a non-negative integer")
    return value


async def _json(request: web.Request) -> dict[str, Any] | None:
    try:
        body = await request.json()
    except Exception:
        return None
    return body if isinstance(body, dict) else None


def _uuid(value: object) -> bool:
    try:
        UUID(str(value))
    except (ValueError, TypeError):
        return False
    return True


def _validate_task(body: dict[str, Any]) -> str | None:
    required_text = ("site_session_id", "text", "provider", "model", "workdir", "provider_home")
    for name in required_text:
        if not isinstance(body.get(name), str) or not body[name].strip():
            return f"{name} must be a non-empty string"
    if not _uuid(body["site_session_id"]):
        return "site_session_id must be a UUID"
    if body.get("workspace_kind") not in {"private", "shared"}:
        return "workspace_kind must be private or shared"
    if body.get("podium_session_id") is not None and (
        not isinstance(body["podium_session_id"], str) or not body["podium_session_id"].strip()
    ):
        return "podium_session_id must be a non-empty string or null"
    seq = body.get("session_seq")
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
        return "session_seq must be a positive integer"
    for name in ("agent", "thought_level"):
        if body.get(name) is not None and (
            not isinstance(body[name], str) or not body[name].strip()
        ):
            return f"{name} must be a non-empty string or null"
    if not os.path.isabs(body["workdir"]) or not os.path.isabs(body["provider_home"]):
        return "workdir and provider_home must be absolute paths"
    if not validate_provider_home(body["site_session_id"], body["provider_home"]):
        return "provider_home does not match the managed session path"
    try:
        deadline = datetime.fromisoformat(body.get("deadline_at", "").replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return "deadline_at must be an ISO 8601 timestamp"
    if deadline.tzinfo is None:
        return "deadline_at must include a timezone"
    llm = body.get("llm")
    if not isinstance(llm, dict):
        return "llm must be an object"
    if not _uuid(llm.get("endpoint_id")):
        return "llm.endpoint_id must be a UUID"
    if (
        not isinstance(llm.get("revision"), int)
        or isinstance(llm.get("revision"), bool)
        or llm["revision"] < 1
    ):
        return "llm.revision must be a positive integer"
    if llm.get("auth_mode") != "token":
        return "llm.auth_mode must be token"
    for name in ("protocol", "base_url"):
        if not isinstance(llm.get(name), str) or not llm[name].strip():
            return f"llm.{name} must be a non-empty string"
    api_key = llm.get("api_key")
    if api_key is not None and not isinstance(api_key, str):
        return "llm.api_key must be a string when present"
    if isinstance(api_key, str) and len(api_key.encode("utf-8")) > 8192:
        return "llm.api_key must not exceed 8192 UTF-8 bytes"
    return None


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return value


def operation_view(row: dict[str, Any], boot_id: str) -> dict[str, Any]:
    waiting = row.get("waiting")
    if isinstance(waiting, str):
        import json

        waiting = json.loads(waiting)
    if waiting is not None and row.get("waiting_revision") is not None:
        waiting = {**waiting, "token": str(row["waiting_revision"])}
    error = None
    if row.get("error_code"):
        error = {"code": row["error_code"], "message": row.get("error_message") or ""}
    return {
        "operation_id": str(row["operation_id"]),
        "site_session_id": (
            str(row["site_session_id"]) if row.get("site_session_id") is not None else None
        ),
        "session_seq": row.get("session_seq"),
        "session_id": row.get("session_id"),
        "turn_id": row.get("turn_id"),
        "state": row["state"],
        "boot_id": boot_id,
        "owner_epoch": row.get("owner_epoch"),
        "ever_spawned": row.get("ever_spawned", False),
        "processes_reaped": row.get("processes_reaped", False),
        "phase": row.get("phase"),
        "checkpoint_generation": (
            str(row["checkpoint_generation"])
            if row.get("checkpoint_generation") is not None
            else None
        ),
        "waiting": waiting,
        "response": row.get("response"),
        "error": error,
        "updated_at": _json_value(row.get("updated_at")),
    }


def _conflict(exc: ManagedConflict) -> web.Response:
    status = 404 if exc.code == "not_found" else 409
    return _error(status, exc.code, str(exc))


async def put_task(request: web.Request) -> web.Response:
    epoch = _check_request(request, require_epoch=True)
    if isinstance(epoch, web.Response):
        return epoch
    if not _uuid(request.match_info["operation_id"]):
        return _error(400, "bad_request", "operation_id must be a UUID")
    body = await _json(request)
    if body is None:
        return _error(400, "bad_request", "request body must be a JSON object")
    llm = body.get("llm")
    if isinstance(llm, dict) and llm.get("auth_mode") != "token":
        return _error(
            400,
            "unsupported_auth_mode",
            "managed providers only accept token authentication",
        )
    message = _validate_task(body)
    if message:
        return _error(400, "bad_request", message)
    try:
        row, created = await request.app[KEY_MANAGED_SERVICE].put(
            request.match_info["operation_id"], body, epoch
        )
    except ManagedConflict as exc:
        return _conflict(exc)
    return web.json_response(
        operation_view(row, request.app[KEY_CONFIG].managed_boot_id),
        status=202 if created else 200,
    )


async def get_task(request: web.Request) -> web.Response:
    checked = _check_request(request, require_epoch=False)
    if isinstance(checked, web.Response):
        return checked
    if not _uuid(request.match_info["operation_id"]):
        return _error(400, "bad_request", "operation_id must be a UUID")
    service = request.app[KEY_MANAGED_SERVICE]
    try:
        row = await service.get(request.match_info["operation_id"])
    except ManagedConflict as exc:
        return _conflict(exc)
    if row is None:
        return _error(404, "not_found", "operation not found")
    return web.json_response(operation_view(row, request.app[KEY_CONFIG].managed_boot_id))


async def delete_task(request: web.Request) -> web.Response:
    checked = _check_request(request, require_epoch=False)
    if isinstance(checked, web.Response):
        return checked
    if not _uuid(request.match_info["operation_id"]):
        return _error(400, "bad_request", "operation_id must be a UUID")
    reason = request.headers.get("X-Podium-Cancel-Reason", "user_cancelled")
    if reason not in ("user_cancelled", "deadline_exceeded"):
        return _error(400, "bad_request", "X-Podium-Cancel-Reason is invalid")
    try:
        row = await request.app[KEY_MANAGED_SERVICE].cancel(
            request.match_info["operation_id"], reason
        )
    except ManagedConflict as exc:
        return _conflict(exc)
    return web.json_response(operation_view(row, request.app[KEY_CONFIG].managed_boot_id))


def _validate_answer(body: dict[str, Any]) -> str | None:
    if not _uuid(body.get("answer_id")) or not _uuid(body.get("expected_waiting_revision")):
        return "answer_id and expected_waiting_revision must be UUIDs"
    answer = body.get("answer")
    if not isinstance(answer, dict):
        return "answer must be an object"
    forms = sum(name in answer for name in ("text", "choice", "answers", "decline"))
    if forms != 1:
        return "answer must use exactly one of text, choice, answers, or decline"
    if "decline" in answer and answer["decline"] is not True:
        return "answer.decline must be true"
    return None


async def answer_task(request: web.Request) -> web.Response:
    epoch = _check_request(request, require_epoch=True)
    if isinstance(epoch, web.Response):
        return epoch
    if not _uuid(request.match_info["operation_id"]):
        return _error(400, "bad_request", "operation_id must be a UUID")
    body = await _json(request)
    if body is None:
        return _error(400, "bad_request", "request body must be a JSON object")
    message = _validate_answer(body)
    if message:
        return _error(400, "bad_request", message)
    try:
        row = await request.app[KEY_MANAGED_SERVICE].answer(
            request.match_info["operation_id"],
            body["answer_id"],
            body["expected_waiting_revision"],
            body["answer"],
            epoch,
        )
    except ManagedConflict as exc:
        return _conflict(exc)
    return web.json_response(
        operation_view(row, request.app[KEY_CONFIG].managed_boot_id), status=202
    )


async def runtime(request: web.Request) -> web.Response:
    checked = _check_request(request, require_epoch=False)
    if isinstance(checked, web.Response):
        return checked
    service = request.app[KEY_MANAGED_SERVICE]
    counts = await service.store.runtime_counts()
    snapshot = request.app[KEY_BATON_LIMITER].snapshot()
    identity = service.store.identity
    return web.json_response(
        {
            "instance_id": str(identity.instance_id),
            "boot_id": str(identity.boot_id),
            "ready": True,
            "max_baton_processes": snapshot.max_processes,
            **counts,
            "live_baton_processes": snapshot.live_processes,
            "spawn_reservations": snapshot.spawn_reservations,
            "waiting_jobs": snapshot.waiting_requests,
            "failure_code": None,
            "updated_at": now_iso(),
        }
    )


def now_iso() -> str:
    return datetime.now().astimezone().isoformat()


def register_routes(app: web.Application) -> None:
    app.router.add_put(f"{PREFIX}/tasks/{{operation_id}}", put_task)
    app.router.add_get(f"{PREFIX}/tasks/{{operation_id}}", get_task)
    app.router.add_delete(f"{PREFIX}/tasks/{{operation_id}}", delete_task)
    app.router.add_post(f"{PREFIX}/tasks/{{operation_id}}/answers", answer_task)
    app.router.add_get(f"{PREFIX}/runtime", runtime)

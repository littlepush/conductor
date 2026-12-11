"""Shared session creation and turn publication operations for REST and MCP."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from aiohttp import web

from podium.api.serializers import (
    parse_turn_params,
    resolve_workdir_path,
    title_from_blocks,
)
from podium.appkeys import KEY_BUS, KEY_STORE, KEY_TURN_MANAGER
from podium.conductor.resume import ResumeUnavailable
from podium.conductor.subtemplate import TemplateRefMissing
from podium.ids import new_session_id, now_ts
from podium.llm_title import schedule_session_title
from podium.store import Store
from podium.turn_manager import (
    InvalidPromptBlock,
    ProviderMissing,
    PublishEnqueued,
    ServerShuttingDown,
    SessionNotFound,
    StagingFileMissing,
)
from podium.uploads import UploadNameConflict

logger = logging.getLogger("podium.publishing")


@dataclass(frozen=True)
class PublishFailure(Exception):
    """Expected publication failure that an API transport can serialize."""

    status: int
    code: str
    message: str


def _invalid(message: str) -> PublishFailure:
    return PublishFailure(400, "bad_request", message)


async def _remove_incomplete_session(store: Store, session_id: str) -> None:
    """Remove creation records when first-turn publication wrote no turn."""
    try:
        await store.delete_session_if_empty(session_id)
    except Exception:
        logger.exception("failed to remove incomplete session %s", session_id)


async def create_published_session(app: web.Application, body: dict[str, Any]) -> dict[str, str]:
    """Create a session and publish its required first turn.

    ``body`` uses the same publish fields accepted by ``POST /api/sessions``.
    Expected request and business errors are raised as :class:`PublishFailure`.
    """
    params, parse_error = parse_turn_params(body, require_all=True)
    if parse_error is not None:
        raise _invalid(parse_error)
    assert params is not None

    workdir, workdir_error = resolve_workdir_path(params["workdir"], None)
    if workdir_error is not None:
        raise _invalid(workdir_error)
    assert workdir is not None

    store = app[KEY_STORE]
    turn_manager = app[KEY_TURN_MANAGER]
    template_row = None
    if params["conductor_template"]:
        template_row = await store.get_template(params["conductor_template"])
        if template_row is None:
            raise PublishFailure(
                404,
                "not_found",
                f"template not found: {params['conductor_template']}",
            )

    try:
        session_id = new_session_id()
        created_at = now_ts()
        opened_at = created_at
        await store.insert_session_and_opened_registration(
            session_id=session_id,
            title=title_from_blocks(params["blocks"]),
            default_provider=params["provider"],
            default_workdir=workdir,
            default_model=params["model"],
            created_at=created_at,
            opened_at=opened_at,
        )
        try:
            if params["conductor_template"]:
                ctx = await turn_manager.publish_orchestrated_turn(
                    session_id=session_id,
                    workdir=workdir,
                    prompt_blocks=params["blocks"],
                    template_row=template_row,
                    default_provider=params["provider"],
                    auto_choose_enabled=params["auto_choose_enabled"],
                )
            else:
                ctx = await turn_manager.publish_turn(
                    session_id=session_id,
                    provider=params["provider"],
                    workdir=workdir,
                    prompt_blocks=params["blocks"],
                    agent=params["agent"],
                    thought_level=params["thought_level"],
                    model=params["model"],
                )
        except BaseException:
            await _remove_incomplete_session(store, session_id)
            raise
    except (InvalidPromptBlock, StagingFileMissing) as exc:
        raise _invalid(str(exc)) from exc
    except TemplateRefMissing as exc:
        raise PublishFailure(400, "template_ref_missing", str(exc)) from exc
    except UploadNameConflict as exc:
        raise PublishFailure(500, "internal", str(exc)) from exc

    try:
        await store.upsert_last_selected(
            {
                "provider": params["provider"],
                "agent": params["agent"],
                "thought_level": params["thought_level"],
                "model": params["model"],
                "template": params["conductor_template"],
            },
            now_ts(),
        )
    except Exception:
        logger.exception(
            "failed to record last_selected (this create still succeeds): session_id=%s",
            session_id,
        )

    schedule_session_title(app, session_id=session_id, blocks=params["blocks"])
    app[KEY_BUS].publish_server(
        frame={"frame": "sessions_changed", "action": "created", "session_id": session_id}
    )
    app[KEY_BUS].publish_server(
        frame={
            "frame": "opened_sessions_changed",
            "action": "registered",
            "session_id": session_id,
            "opened_at": opened_at,
        }
    )
    return {"session_id": session_id, "turn_id": ctx.turn_id, "status": "pending"}


async def publish_session_turn(
    app: web.Application, session_id: str, body: dict[str, Any]
) -> dict[str, str]:
    """Publish or enqueue one task for an existing session.

    ``body`` uses the same publish fields accepted by the nested REST turn
    endpoint. The returned object contains either a pending turn ID or a queued
    request ID.
    """
    params, parse_error = parse_turn_params(body, require_all=False)
    if parse_error is not None:
        raise _invalid(parse_error)
    assert params is not None

    store = app[KEY_STORE]
    turn_manager = app[KEY_TURN_MANAGER]
    session = await store.get_session(session_id)
    if session is None:
        raise PublishFailure(404, "not_found", f"session not found: {session_id}")

    provider = params["provider"] or session.get("default_provider")
    model = params["model"] or session.get("default_model")
    template_row = None
    try:
        if params["conductor_template"]:
            template_row = await store.get_template(params["conductor_template"])
            if template_row is None:
                raise PublishFailure(
                    404,
                    "not_found",
                    f"template not found: {params['conductor_template']}",
                )
        workdir, workdir_error = resolve_workdir_path(
            params["workdir"], session.get("default_workdir")
        )
        if workdir_error is not None:
            raise _invalid(workdir_error)
        assert workdir is not None
        result = await turn_manager.publish_or_enqueue(
            session_id=session_id,
            provider=provider,
            workdir=workdir,
            prompt_blocks=params["blocks"],
            agent=params["agent"],
            thought_level=params["thought_level"],
            model=model if template_row is None else None,
            template_row=template_row,
            default_provider=provider,
            auto_choose_enabled=params["auto_choose_enabled"],
        )
    except PublishFailure:
        raise
    except (InvalidPromptBlock, ProviderMissing, StagingFileMissing) as exc:
        raise _invalid(str(exc)) from exc
    except TemplateRefMissing as exc:
        raise PublishFailure(400, "template_ref_missing", str(exc)) from exc
    except ResumeUnavailable as exc:
        raise PublishFailure(409, "resume_unavailable", str(exc)) from exc
    except ServerShuttingDown as exc:
        raise PublishFailure(503, "server_shutting_down", str(exc)) from exc
    except UploadNameConflict as exc:
        raise PublishFailure(500, "internal", str(exc)) from exc
    except SessionNotFound as exc:
        raise PublishFailure(404, "not_found", f"session not found: {session_id}") from exc

    if isinstance(result, PublishEnqueued):
        return {"status": "queued", "queue_id": result.queue_id}
    return {"turn_id": result.ctx.turn_id, "status": "pending"}

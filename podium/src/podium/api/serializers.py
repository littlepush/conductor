"""The api-layer serialization and publish parameter parsing (shared by the session and turn endpoints).

The row serializations (turn_to_api / message_to_api) live
in podium.serializers (shared with the internal push frames, avoiding
cross-layer dependencies); this module only keeps the session-specific
assembly and request body parsing.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import PurePosixPath
from typing import Any

from aiohttp import web

from podium.api.errors import bad_request
from podium.serializers import turn_to_api  # noqa: F401  # re-export, keeping the existing references working


def session_to_api(
    row: dict[str, Any],
    *,
    active_turn: dict[str, Any] | None = None,
    last_turn_status: str | None = None,
    last_turn_created_at: str | None = None,
    queued_count: int | None = None,
    waiting_human: bool = False,
    first_template_name: str | None = None,
) -> dict[str, Any]:
    """Session row -> the API shape.

    active_turn: the in-flight turn snapshot or null (same reading for the
    list and the detail); last_turn_status: the status of the session's
    latest turn (in flight or terminal; null when the session has no turn —
    same reading for the list and the detail); last_turn_created_at: the
    publish time of the session's latest turn (set when the turn row is
    created, NOT refreshed by terminal writes; null when the session has no
    turn — same reading for the list and the detail); queued_count: the
    number of queued tasks (only the session detail passes a real value —
    the list scenario defaults to None and does not output the field,
    avoiding fake data that is constantly 0 on every item); waiting_human:
    the in-flight turn is waiting for a human (a waiting_human step job;
    the turn row stays running during the wait, so the status alone cannot
    show it — the frontend sidebar dot reads it to render the waiting ring;
    only output when true, an absent field means not waiting);
    first_template_name: the session's first turn's template name (null when
    no turn carries a template — same reading for the list and the detail;
    Issue #115: a template-mode session has no session-level provider, the
    frontend sidebar shows this name in the meta row's first segment).
    """
    result = dict(row)
    result["active_turn"] = turn_to_api(active_turn) if active_turn else None
    result["last_turn_status"] = last_turn_status
    result["last_turn_created_at"] = last_turn_created_at
    result["first_template_name"] = first_template_name
    if queued_count is not None:
        result["queued_count"] = queued_count
    if waiting_human:
        result["waiting_human"] = True
    return result


def extract_turn_params(
    body: dict[str, Any], *, require_all: bool
) -> tuple[dict[str, Any] | None, web.Response | None]:
    """Parse the publish parameters: provider / workdir / agent / thought_level / model / text|prompt -> the block list.

    require_all=True (session creation): provider and workdir are required;
    require_all=False (append): omissions are allowed (the caller falls back
    to the session defaults). Returns (the parameter dict, the error
    response). The former is None on an error.
    """

    params, error = parse_turn_params(body, require_all=require_all)
    return params, bad_request(error) if error is not None else None


def parse_turn_params(
    body: dict[str, Any], *, require_all: bool
) -> tuple[dict[str, Any] | None, str | None]:
    """Parse publish parameters without binding the result to an HTTP response."""

    def fail(message: str) -> tuple[None, str]:
        return None, message

    provider = body.get("provider")
    workdir = body.get("workdir")
    agent = body.get("agent")
    thought_level = body.get("thought_level")
    model = body.get("model")
    conductor_template = body.get("conductor_template")
    auto_choose_enabled = body.get("auto_choose_enabled", False)
    if not isinstance(auto_choose_enabled, bool):
        return fail("auto_choose_enabled must be a boolean")
    text = body.get("text")
    prompt = body.get("prompt")

    for name, value in (
        ("provider", provider),
        ("workdir", workdir),
        ("agent", agent),
        ("thought_level", thought_level),
        ("model", model),
        ("conductor_template", conductor_template),
    ):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            return fail(f"{name} must be a non-empty string")
    provider = provider.strip() if isinstance(provider, str) else None
    workdir = workdir.strip() if isinstance(workdir, str) else None
    agent = agent.strip() if isinstance(agent, str) else None
    # thought_level is only validated as a non-empty string; the value content is not validated (passthrough; an invalid value is degraded by baton, design D5)
    thought_level = thought_level.strip() if isinstance(thought_level, str) else None
    # model is validated the same way as thought_level (Issue #21): a non-empty string, the value content is not
    # validated (passthrough; an unusable value is degraded by baton with a model_apply_failed error event)
    model = model.strip() if isinstance(model, str) else None
    conductor_template = conductor_template.strip() if isinstance(conductor_template, str) else None

    if require_all:
        # When conductor_template is present, provider is no longer required (each agent step
        # declares its own provider, enforced at write time; publishing does not validate templates, Issue #201)
        if not provider and not conductor_template:
            return fail("missing provider (creating a session requires the first turn)")
        if not workdir:
            return fail("missing workdir (creating a session requires the first turn)")
    if text is not None and prompt is not None:
        return fail("provide either text or prompt, not both")
    if text is None and prompt is None:
        return fail("missing prompt content (provide either text or prompt)")
    if text is not None:
        if not isinstance(text, str) or not text:
            return fail("text must be a non-empty string")
        blocks: list[dict] = [{"type": "text", "text": text}]
    else:
        if not isinstance(prompt, list) or not prompt:
            return fail("prompt must be a non-empty list of blocks")
        blocks = prompt

    return {
        "provider": provider,
        "workdir": workdir,
        "agent": agent,
        "thought_level": thought_level,
        "model": model,
        "conductor_template": conductor_template,
        "auto_choose_enabled": auto_choose_enabled,
        "blocks": blocks,
    }, None


def _temp_roots() -> list[str]:
    """Temp roots."""
    return [
        os.path.realpath(tempfile.gettempdir()),
        os.path.realpath("/var/tmp"),
        os.path.realpath(os.path.expanduser("~/.agents/tmp")),
    ]


def is_temp_path(path: str) -> bool:
    """Is temp path."""
    real = os.path.realpath(path)
    if any(real == root or real.startswith(root + os.sep) for root in _temp_roots()):
        return True
    parts = PurePosixPath(real).parts
    legacy_opencode_tmp = any(
        parts[i] == ".opencode" and i + 1 < len(parts) and parts[i + 1] == "tmp"
        for i in range(len(parts) - 1)
    )
    return legacy_opencode_tmp


def resolve_workdir(
    explicit: str | None, default_workdir: str | None
) -> tuple[str | None, web.Response | None]:
    """Resolve workdir."""
    workdir, error = resolve_workdir_path(explicit, default_workdir)
    return workdir, bad_request(error) if error is not None else None


def resolve_workdir_path(
    explicit: str | None, default_workdir: str | None
) -> tuple[str | None, str | None]:
    """Resolve and validate a publish work directory without creating an HTTP response."""
    workdir = explicit or default_workdir
    if not workdir:
        return None, "missing workdir (this session has no default, provide it explicitly)"

    workdir = os.path.abspath(os.path.expanduser(workdir))
    if not os.path.isdir(workdir):
        return None, f"workdir is not an existing directory: {workdir}"
    if is_temp_path(workdir):
        return None, (
            f"workdir cannot be a temporary directory ({workdir}): temporary directories get cleaned up, choose a stable project directory"
        )
    return workdir, None


def title_from_blocks(blocks: list[dict]) -> str:
    """The session title: the first 50 characters of the first paragraph of text of the first prompt block (an empty title when there is no text block, harmless at the boundary)."""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", "")).strip()
            if text:
                return text[:50]
    return ""

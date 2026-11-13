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

    def fail(message: str):
        return None, bad_request(message)

    provider = body.get("provider")
    workdir = body.get("workdir")
    agent = body.get("agent")
    thought_level = body.get("thought_level")
    model = body.get("model")
    conductor_template = body.get("conductor_template")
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
            return fail(f"{name} 必须是非空字符串")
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
        # When conductor_template is present, provider is no longer required (§4.5: each step falls back to the session default,
        # and a step still missing one is named in a 400 at publish time)
        if not provider and not conductor_template:
            return fail("缺少 provider（创建会话必带首个 turn）")
        if not workdir:
            return fail("缺少 workdir（创建会话必带首个 turn）")
    if text is not None and prompt is not None:
        return fail("text 与 prompt 二选一，不允许同时给出")
    if text is None and prompt is None:
        return fail("缺少 prompt 内容（text 或 prompt 二选一）")
    if text is not None:
        if not isinstance(text, str) or not text:
            return fail("text 必须是非空字符串")
        blocks: list[dict] = [{"type": "text", "text": text}]
    else:
        if not isinstance(prompt, list) or not prompt:
            return fail("prompt 必须是非空块列表")
        blocks = prompt

    return {
        "provider": provider,
        "workdir": workdir,
        "agent": agent,
        "thought_level": thought_level,
        "model": model,
        "conductor_template": conductor_template,
        "blocks": blocks,
    }, None


def _temp_roots() -> list[str]:
    """当前生效的临时根目录列表（测试会替换本函数来放宽守卫，见 tests/conftest.py）。"""
    return [
        os.path.realpath(tempfile.gettempdir()),
        os.path.realpath("/var/tmp"),
        os.path.realpath(os.path.expanduser("~/.agents/tmp")),
    ]


def is_temp_path(path: str) -> bool:
    """判断一个绝对路径是否位于临时目录里（临时目录不能当工作目录）。

    覆盖三类位置：
    - 系统临时目录（tempfile.gettempdir()，含 /tmp 与 macOS 的 $TMPDIR）；
    - /var/tmp；
    - 当前用户的 $HOME/.agents/tmp/；
    - 旧版使用的任意项目下的 .opencode/tmp/。
    """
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
    """Resolve the final workdir and validate its existence (§8.2: it must be an existing directory, otherwise 400).

    临时目录（/tmp、$TMPDIR、$HOME/.agents/tmp 等）一律拒绝（400）：临时目录是一次性
    的，写进会话 default_workdir 后目录被清掉，会话的文件面板与文件树就全部失效。
    """
    workdir = explicit or default_workdir
    if not workdir:
        return None, bad_request("缺少 workdir（本会话无缺省值，必须显式给出）")
    # 先展开 ~ 和相对路径，保证入库的是绝对路径，后续启动 baton 拿到的也是可直接用的路径
    workdir = os.path.abspath(os.path.expanduser(workdir))
    if not os.path.isdir(workdir):
        return None, bad_request(f"workdir 不是存在的目录：{workdir}")
    if is_temp_path(workdir):
        return None, bad_request(
            f"workdir 不能是临时目录（{workdir}）：临时目录会被清理，请选一个稳定的项目目录"
        )
    return workdir, None


def resolve_step_providers(template_body: dict, default_provider: str | None) -> list[str]:
    """The step provider resolution check of an orchestration publish (§4.5): when an agent step has no provider and the session
    has no default either, return the list of missing step names (the caller turns it into a 400 naming them)."""
    missing: list[str] = []
    for step_id, step in (template_body.get("steps") or {}).items():
        if not isinstance(step, dict):
            continue
        if step.get("type") == "human":
            continue  # human steps do not declare a provider
        if not step.get("provider") and not default_provider:
            missing.append(step_id)
    return missing


def title_from_blocks(blocks: list[dict]) -> str:
    """The session title: the first 50 characters of the first paragraph of text of the first prompt block (an empty title when there is no text block, harmless at the boundary)."""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", "")).strip()
            if text:
                return text[:50]
    return ""

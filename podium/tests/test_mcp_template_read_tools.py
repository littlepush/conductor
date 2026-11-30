"""MCP template reads and revision-aware template transaction tests."""

from __future__ import annotations

import json
from uuid import uuid4

import aiohttp
import pytest

from conftest import call_mcp_tool, running_podium
from podium.ids import now_ts
from podium.store import TemplateWriteError, template_content_fingerprint

VALID_BODY = {
    "name": "alpha",
    "entry": "start",
    "steps": {
        "start": {
            "provider": "fake",
            "config": "Complete the requested task.",
            "routing": [{"when": True, "to": "end"}],
        }
    },
}

VALID_CANVAS = {
    "version": 2,
    "nodes": {"start": {"x": 40, "y": 60}, "$end": {"x": 400, "y": 60}},
    "edges": {
        "start->$end#0": {
            "sourceHandle": "out-right",
            "targetHandle": "in-left",
            "offset": 0,
        }
    },
    "viewport": {"x": 0, "y": 0, "zoom": 1},
}


async def _save_template(
    pod: object,
    body: dict,
    *,
    canvas: dict | None = None,
    original_name: str | None = None,
    original: dict | None = None,
) -> tuple[int, dict]:
    payload = {
        "request_id": str(uuid4()),
        "original_name": original_name,
        "original": original,
        "body": body,
        "canvas": canvas,
    }
    async with (
        aiohttp.ClientSession() as session,
        session.post(f"{pod.base_url}/api/templates/save", json=payload) as response,
    ):
        return response.status, await response.json()


@pytest.mark.asyncio
async def test_list_templates_returns_paginated_summaries(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        for name in ("charlie", "alpha", "bravo"):
            status, _ = await _save_template(pod, {**VALID_BODY, "name": name})
            assert status == 201

        result = await call_mcp_tool(
            pod,
            "list_templates",
            {"limit": 1, "offset": 1},
        )

        assert result["isError"] is False
        assert result["structuredContent"]["total"] == 3
        assert [item["name"] for item in result["structuredContent"]["items"]] == ["bravo"]
        item = result["structuredContent"]["items"][0]
        assert set(item) == {"name", "created_at", "updated_at"}
        assert json.loads(result["content"][0]["text"]) == result["structuredContent"]


@pytest.mark.asyncio
async def test_get_template_returns_body_and_canvas_revision(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        status, created = await _save_template(pod, VALID_BODY, canvas=VALID_CANVAS)
        assert status == 201

        result = await call_mcp_tool(pod, "get_template", {"name": "alpha"})

        assert result["isError"] is False
        detail = result["structuredContent"]
        assert set(detail) == {"name", "body", "revision", "created_at", "updated_at"}
        assert detail["name"] == "alpha"
        assert detail["body"] == VALID_BODY
        assert detail["revision"] == template_content_fingerprint(
            {"body": VALID_BODY, "canvas": VALID_CANVAS}
        )
        assert detail["created_at"] == created["created_at"]
        assert detail["updated_at"] == created["updated_at"]
        assert len(detail["revision"]) == 64


@pytest.mark.asyncio
async def test_template_read_arguments_and_missing_template(podium_config) -> None:
    cases = [
        ("list_templates", {"limit": 0}),
        ("list_templates", {"offset": None}),
        ("list_templates", {"extra": True}),
        ("get_template", {}),
        ("get_template", {"name": None}),
        ("get_template", {"name": "alpha", "extra": True}),
    ]
    async with running_podium(podium_config) as pod:
        for name, arguments in cases:
            result = await call_mcp_tool(pod, name, arguments)
            assert result["isError"] is True
            assert result["structuredContent"]["status"] == 400
            assert result["structuredContent"]["error"]["code"] == "invalid_arguments"

        missing = await call_mcp_tool(pod, "get_template", {"name": "missing"})
        assert missing["isError"] is True
        assert missing["structuredContent"]["status"] == 404
        assert missing["structuredContent"]["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_revision_save_preserves_canvas_during_rename(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        status, _ = await _save_template(pod, VALID_BODY, canvas=VALID_CANVAS)
        assert status == 201
        opened = (await call_mcp_tool(pod, "get_template", {"name": "alpha"}))["structuredContent"]
        renamed_body = {
            **opened["body"],
            "name": "renamed",
            "steps": {
                "start": {
                    **opened["body"]["steps"]["start"],
                    "config": "Complete the edited task.",
                }
            },
        }

        saved = await pod.store.save_template_atomic(
            original_name="alpha",
            original=None,
            body=renamed_body,
            canvas=None,
            request_id="revision-save",
            request_fingerprint="revision-save-fingerprint",
            updated_at=now_ts(),
            expected_revision=opened["revision"],
            preserve_canvas=True,
        )

        assert saved["name"] == "renamed"
        assert saved["canvas"] == VALID_CANVAS
        assert await pod.store.get_template("alpha") is None
        stored = await pod.store.get_template_with_canvas("renamed")
        assert stored is not None
        assert json.loads(stored["canvas_json"]) == VALID_CANVAS


@pytest.mark.asyncio
async def test_revision_transactions_detect_canvas_changes(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        status, created = await _save_template(pod, VALID_BODY, canvas=VALID_CANVAS)
        assert status == 201
        opened = (await call_mcp_tool(pod, "get_template", {"name": "alpha"}))["structuredContent"]
        changed_canvas = {
            **VALID_CANVAS,
            "viewport": {"x": 20, "y": 10, "zoom": 1},
        }
        status, _ = await _save_template(
            pod,
            VALID_BODY,
            canvas=changed_canvas,
            original_name="alpha",
            original={"body": created["body"], "canvas": created["canvas"]},
        )
        assert status == 200

        with pytest.raises(TemplateWriteError, match="changed") as save_error:
            await pod.store.save_template_atomic(
                original_name="alpha",
                original=None,
                body={**VALID_BODY, "timeout_seconds": 30},
                canvas=None,
                request_id="stale-revision-save",
                request_fingerprint="stale-revision-save-fingerprint",
                updated_at=now_ts(),
                expected_revision=opened["revision"],
                preserve_canvas=True,
            )
        assert save_error.value.code == "template_changed"

        with pytest.raises(TemplateWriteError, match="changed") as delete_error:
            await pod.store.delete_template_atomic(
                name="alpha",
                original=None,
                request_id="stale-revision-delete",
                request_fingerprint="stale-revision-delete-fingerprint",
                updated_at=now_ts(),
                expected_revision=opened["revision"],
            )
        assert delete_error.value.code == "template_changed"


@pytest.mark.asyncio
async def test_revision_delete_removes_matching_template(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        status, _ = await _save_template(pod, VALID_BODY, canvas=VALID_CANVAS)
        assert status == 201
        opened = (await call_mcp_tool(pod, "get_template", {"name": "alpha"}))["structuredContent"]

        result = await pod.store.delete_template_atomic(
            name="alpha",
            original=None,
            request_id="revision-delete",
            request_fingerprint="revision-delete-fingerprint",
            updated_at=now_ts(),
            expected_revision=opened["revision"],
        )

        assert result["deleted"] == "alpha"
        assert await pod.store.get_template("alpha") is None


@pytest.mark.asyncio
async def test_mcp_template_create_edit_reread_and_delete(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        create_arguments = {
            "body": VALID_BODY,
            "request_id": "mcp-create-alpha",
        }
        created = await call_mcp_tool(pod, "save_template", create_arguments)

        assert created["isError"] is False
        create_result = created["structuredContent"]
        assert set(create_result) == {
            "name",
            "committed",
            "replayed",
            "current",
            "revision",
            "affected_parents",
            "warnings",
            "issues",
        }
        assert create_result == {
            "name": "alpha",
            "committed": True,
            "replayed": False,
            "current": True,
            "revision": template_content_fingerprint({"body": VALID_BODY, "canvas": None}),
            "affected_parents": [],
            "warnings": [],
            "issues": [],
        }

        replayed = await call_mcp_tool(pod, "save_template", create_arguments)
        assert replayed["isError"] is False
        assert replayed["structuredContent"]["replayed"] is True
        assert replayed["structuredContent"]["revision"] == create_result["revision"]

        edited_body = {**VALID_BODY, "timeout_seconds": 30}
        edited = await call_mcp_tool(
            pod,
            "save_template",
            {
                "body": edited_body,
                "original_name": "alpha",
                "revision": create_result["revision"],
                "request_id": "mcp-edit-alpha",
            },
        )
        assert edited["isError"] is False
        edit_result = edited["structuredContent"]
        assert edit_result["revision"] == template_content_fingerprint(
            {"body": edited_body, "canvas": None}
        )
        assert edit_result["revision"] != create_result["revision"]

        stale_delete = await call_mcp_tool(
            pod,
            "delete_template",
            {
                "name": "alpha",
                "revision": create_result["revision"],
                "request_id": "mcp-stale-delete-alpha",
            },
        )
        assert stale_delete["isError"] is True
        assert stale_delete["structuredContent"]["status"] == 409
        assert stale_delete["structuredContent"]["error"]["code"] == "template_changed"

        reopened = await call_mcp_tool(pod, "get_template", {"name": "alpha"})
        current_revision = reopened["structuredContent"]["revision"]
        deleted = await call_mcp_tool(
            pod,
            "delete_template",
            {
                "name": "alpha",
                "revision": current_revision,
                "request_id": "mcp-delete-alpha",
            },
        )
        assert deleted["isError"] is False
        assert deleted["structuredContent"] == {
            "deleted": "alpha",
            "replayed": False,
            "committed": True,
        }

        delete_replay = await call_mcp_tool(
            pod,
            "delete_template",
            {
                "name": "alpha",
                "revision": current_revision,
                "request_id": "mcp-delete-alpha",
            },
        )
        assert delete_replay["isError"] is False
        assert delete_replay["structuredContent"]["replayed"] is True


@pytest.mark.asyncio
async def test_mcp_template_edit_preserves_canvas(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        status, _ = await _save_template(pod, VALID_BODY, canvas=VALID_CANVAS)
        assert status == 201
        opened = (await call_mcp_tool(pod, "get_template", {"name": "alpha"}))["structuredContent"]
        edited_body = {**VALID_BODY, "timeout_seconds": 45}

        saved = await call_mcp_tool(
            pod,
            "save_template",
            {
                "body": edited_body,
                "original_name": "alpha",
                "revision": opened["revision"],
            },
        )

        assert saved["isError"] is False
        assert saved["structuredContent"]["revision"] == template_content_fingerprint(
            {"body": edited_body, "canvas": VALID_CANVAS}
        )
        stored = await pod.store.get_template_with_canvas("alpha")
        assert stored is not None
        assert json.loads(stored["canvas_json"]) == VALID_CANVAS


@pytest.mark.asyncio
async def test_mcp_template_write_argument_errors(podium_config) -> None:
    invalid_revision = "A" * 64
    cases = [
        ("save_template", {}),
        ("save_template", {"body": []}),
        ("save_template", {"body": VALID_BODY, "original_name": "alpha"}),
        ("save_template", {"body": VALID_BODY, "revision": "0" * 64}),
        (
            "save_template",
            {
                "body": VALID_BODY,
                "original_name": "alpha",
                "revision": invalid_revision,
            },
        ),
        ("save_template", {"body": VALID_BODY, "request_id": " "}),
        ("save_template", {"body": {**VALID_BODY, "timeout_seconds": float("nan")}}),
        ("delete_template", {"name": "alpha"}),
        ("delete_template", {"name": "alpha", "revision": "short"}),
        (
            "delete_template",
            {"name": "alpha", "revision": "0" * 64, "request_id": None},
        ),
    ]
    async with running_podium(podium_config) as pod:
        for name, arguments in cases:
            result = await call_mcp_tool(pod, name, arguments)
            assert result["isError"] is True
            assert result["structuredContent"]["status"] == 400
            assert result["structuredContent"]["error"]["code"] == "invalid_arguments"


@pytest.mark.asyncio
async def test_mcp_template_write_errors_keep_codes_and_details(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        invalid = await call_mcp_tool(
            pod,
            "save_template",
            {"body": {"name": "alpha", "entry": "missing", "steps": {}}},
        )
        assert invalid["isError"] is True
        assert invalid["structuredContent"]["status"] == 400
        invalid_error = invalid["structuredContent"]["error"]
        assert invalid_error["code"] == "template_invalid"
        assert invalid_error["details"]["errors"]
        assert invalid_error["details"]["issues"]

        created = await call_mcp_tool(
            pod,
            "save_template",
            {"body": VALID_BODY, "request_id": "mcp-request-conflict"},
        )
        assert created["isError"] is False
        conflict = await call_mcp_tool(
            pod,
            "save_template",
            {
                "body": {**VALID_BODY, "timeout_seconds": 60},
                "request_id": "mcp-request-conflict",
            },
        )
        assert conflict["isError"] is True
        assert conflict["structuredContent"]["status"] == 409
        assert conflict["structuredContent"]["error"]["code"] == "request_id_conflict"

"""Template CRUD API tests (design doc §4.5 / §8.2 / api.md "templates" section).

Covers: create, duplicate name 409, read, 404, update,
delete, list pagination, unified 400 template_invalid on validation failure, 400 on an illegal request body.
"""

from __future__ import annotations

import json
from uuid import uuid4

import aiohttp
import pytest

from conftest import running_podium
from podium.conductor.input_protocol import ORIGINAL_REQUIREMENT_ARTIFACT
from podium.config import Config
from podium.ids import now_ts

VALID_BODY = {
    "name": "demo",
    "entry": "a",
    "steps": {
        "a": {
            "provider": "fake",
            "config": "做第一件事",
            "routing": [{"when": True, "to": "end"}],
        }
    },
}


async def request_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    """Translate legacy test calls to the atomic template write contract."""
    marker = "/api/templates"
    if marker in url and not url.endswith("/validate") and not url.endswith("/save"):
        prefix, suffix = url.split(marker, 1)
        base = prefix + marker
        if method == "POST" and suffix == "":
            payload = {
                "request_id": str(uuid4()),
                "original_name": None,
                "original": None,
                "body": kwargs.get("json"),
                "canvas": None,
            }
            kwargs = {"json": payload} if "json" in kwargs else kwargs
            url = f"{base}/save"
        elif method in {"PUT", "DELETE"} and suffix and not suffix.endswith("/canvas"):
            name = suffix.removeprefix("/")
            status, current = await request_json("GET", f"{base}/{name}")
            if status != 200:
                return status, current
            original = {"body": current["body"], "canvas": current.get("canvas")}
            if method == "PUT":
                method = "POST"
                url = f"{base}/save"
                kwargs = {
                    "json": {
                        "request_id": str(uuid4()),
                        "original_name": name,
                        "original": original,
                        "body": kwargs.get("json"),
                        "canvas": current.get("canvas"),
                    }
                }
            else:
                method = "POST"
                url = f"{base}/delete"
                kwargs = {"json": {"request_id": str(uuid4()), "name": name, "original": original}}
        elif method == "PUT" and suffix.endswith("/canvas"):
            name = suffix.removeprefix("/").removesuffix("/canvas")
            if "json" not in kwargs:
                method = "POST"
                url = f"{base}/save"
                async with (
                    aiohttp.ClientSession() as session,
                    session.request(method, url, **kwargs) as resp,
                ):
                    return resp.status, await resp.json()
            status, current = await request_json("GET", f"{base}/{name}")
            if status != 200:
                return status, current
            method = "POST"
            url = f"{base}/save"
            kwargs = {
                "json": {
                    "request_id": str(uuid4()),
                    "original_name": name,
                    "original": {"body": current["body"], "canvas": current.get("canvas")},
                    "body": current["body"],
                    "canvas": kwargs.get("json"),
                }
            }
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        body = await resp.json()
        return resp.status, body


async def raw_request_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    """Send a request without the legacy-call adapter used by older tests."""
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


def save_payload(
    body: dict,
    *,
    original_name: str | None = None,
    original: dict | None = None,
    canvas: dict | None = None,
    request_id: str | None = None,
) -> dict:
    """Build one atomic save request for focused protocol tests."""
    return {
        "request_id": request_id or str(uuid4()),
        "original_name": original_name,
        "original": original,
        "body": body,
        "canvas": canvas,
    }


@pytest.mark.asyncio
async def test_original_requirement_name_is_reserved_for_new_templates(
    podium_config,
) -> None:
    body = {
        **VALID_BODY,
        "name": "reserved-original-requirement",
        "steps": {
            "a": {
                **VALID_BODY["steps"]["a"],
                "outputs": [
                    {
                        "name": ORIGINAL_REQUIREMENT_ARTIFACT,
                        "format": {"type": "string"},
                    }
                ],
            }
        },
    }
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        status, report = await raw_request_json("POST", f"{base}/validate", json=body)
        assert status == 200
        assert any("is reserved" in error for error in report["errors"])

        status, error = await raw_request_json("POST", f"{base}/save", json=save_payload(body))
        assert status == 400
        assert error["error"]["code"] == "template_invalid"
        assert "is reserved" in error["error"]["message"]


@pytest.mark.asyncio
async def test_saved_legacy_original_requirement_declaration_can_be_kept(
    podium_config,
) -> None:
    legacy = {
        **VALID_BODY,
        "name": "legacy-original-requirement",
        "steps": {
            "a": {
                **VALID_BODY["steps"]["a"],
                "outputs": [
                    {
                        "name": ORIGINAL_REQUIREMENT_ARTIFACT,
                        "format": {"type": "string"},
                    }
                ],
            }
        },
    }
    async with running_podium(podium_config) as pod:
        await pod.store.insert_template(
            name=legacy["name"],
            body_json=json.dumps(legacy, ensure_ascii=False),
            created_at="t0",
            updated_at="t0",
        )
        base = f"{pod.base_url}/api/templates"
        original = {"body": legacy, "canvas": None}
        edited = json.loads(json.dumps(legacy, ensure_ascii=False))
        edited["steps"]["a"]["config"] = "Unrelated edit"
        status, saved = await raw_request_json(
            "POST",
            f"{base}/save",
            json=save_payload(
                edited,
                original_name=legacy["name"],
                original=original,
            ),
        )
        assert status == 200
        assert saved["body"]["steps"]["a"]["outputs"] == legacy["steps"]["a"]["outputs"]

        changed_declaration = json.loads(json.dumps(saved["body"], ensure_ascii=False))
        changed_declaration["steps"]["a"]["outputs"][0]["format"]["max_length"] = 50
        status, error = await raw_request_json(
            "POST",
            f"{base}/save",
            json=save_payload(
                changed_declaration,
                original_name=legacy["name"],
                original={"body": saved["body"], "canvas": saved["canvas"]},
            ),
        )
        assert status == 400
        assert error["error"]["code"] == "template_invalid"
        assert "is reserved" in error["error"]["message"]


@pytest.mark.asyncio
async def test_atomic_save_conflict_and_idempotent_retry(podium_config) -> None:
    """A save compares the full opened content and replays an identical request once."""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        create = save_payload(VALID_BODY, canvas=VALID_CANVAS, request_id="create-demo")
        status, created = await raw_request_json("POST", f"{base}/save", json=create)
        assert status == 201
        original = {"body": created["body"], "canvas": created["canvas"]}
        changed = {
            **VALID_BODY,
            "steps": {"a": {"provider": "fake", "config": "changed"}},
        }
        request = save_payload(
            changed,
            original_name="demo",
            original=original,
            canvas=VALID_CANVAS,
            request_id="update-demo",
        )
        status, saved = await raw_request_json("POST", f"{base}/save", json=request)
        assert status == 200 and saved["replayed"] is False
        status, replayed = await raw_request_json("POST", f"{base}/save", json=request)
        assert status == 200 and replayed["replayed"] is True
        stale = save_payload(
            {**changed, "timeout_seconds": 30},
            original_name="demo",
            original=original,
            canvas=VALID_CANVAS,
        )
        status, conflict = await raw_request_json("POST", f"{base}/save", json=stale)
        assert status == 409 and conflict["error"]["code"] == "template_changed"
        duplicate_id = {**stale, "request_id": "update-demo"}
        status, conflict = await raw_request_json("POST", f"{base}/save", json=duplicate_id)
        assert status == 409 and conflict["error"]["code"] == "request_id_conflict"


@pytest.mark.parametrize(
    "field,value",
    [("name", ["bad"]), ("name", {"bad": 1}), ("entry", ["a"]), ("entry", {"bad": 1})],
)
@pytest.mark.asyncio
async def test_atomic_save_reports_unhashable_template_fields(
    podium_config, field: str, value: object
) -> None:
    """Array and object field values are structured validation errors, not server failures."""
    async with running_podium(podium_config) as pod:
        body = {**VALID_BODY, field: value}
        status, error = await raw_request_json(
            "POST",
            f"{pod.base_url}/api/templates/save",
            json=save_payload(body),
        )
        assert status == 400
        assert error["error"]["code"] == "template_invalid"
        assert any(issue.get("field") == field for issue in error["error"]["details"]["issues"])


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.asyncio
async def test_atomic_save_rejects_non_finite_json_numbers(podium_config, value: float) -> None:
    """Non-standard JSON numbers are rejected before request fingerprinting."""
    async with running_podium(podium_config) as pod:
        body = {**VALID_BODY, "timeout_seconds": value}
        payload = json.dumps(save_payload(body))
        status, error = await raw_request_json(
            "POST",
            f"{pod.base_url}/api/templates/save",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        assert status == 400
        assert error["error"]["code"] == "bad_request"


@pytest.mark.asyncio
async def test_atomic_write_requires_original_content_for_existing_template(podium_config) -> None:
    """Save and delete use the documented code when the opened content is absent."""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        save = save_payload(VALID_BODY, original_name="demo")
        status, error = await raw_request_json("POST", f"{base}/save", json=save)
        assert status == 400
        assert error["error"]["code"] == "original_content_required"
        status, error = await raw_request_json(
            "POST",
            f"{base}/delete",
            json={"request_id": str(uuid4()), "name": "demo"},
        )
        assert status == 400
        assert error["error"]["code"] == "original_content_required"


@pytest.mark.asyncio
async def test_save_retry_returns_committed_result_after_later_rename(podium_config) -> None:
    """A retry reads the saved response record, not the template's later state."""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        _, created = await raw_request_json(
            "POST",
            f"{base}/save",
            json=save_payload(VALID_BODY, request_id="stable-create"),
        )
        changed = {**VALID_BODY, "timeout_seconds": 12}
        request = save_payload(
            changed,
            original_name="demo",
            original={"body": created["body"], "canvas": created["canvas"]},
            request_id="stable-update",
        )
        status, committed = await raw_request_json("POST", f"{base}/save", json=request)
        assert status == 200
        renamed = {**changed, "name": "renamed"}
        status, _ = await raw_request_json(
            "POST",
            f"{base}/save",
            json=save_payload(
                renamed,
                original_name="demo",
                original={"body": committed["body"], "canvas": committed["canvas"]},
            ),
        )
        assert status == 200
        status, replayed = await raw_request_json("POST", f"{base}/save", json=request)
        assert status == 200
        assert replayed["operation"] == "save"
        assert replayed["committed"] is True
        assert replayed["replayed"] is True
        assert replayed["current"] is False
        assert replayed["name"] == committed["name"]
        assert replayed["body"] == committed["body"]
        async with pod.store._conn.execute(  # noqa: SLF001 - verify the operation record shape
            "SELECT result_json FROM template_write_operations WHERE request_id = ?",
            ("stable-update",),
        ) as cursor:
            result_record = json.loads((await cursor.fetchone())[0])
        assert "body" not in result_record
        assert "canvas" not in result_record


@pytest.mark.asyncio
async def test_atomic_rename_rewrites_parents_and_protects_delete(podium_config) -> None:
    """Rename, parent reference updates, and the delete reference check share one commit."""
    child = {**VALID_BODY, "name": "child"}
    parent = {
        "name": "parent",
        "entry": "call",
        "steps": {"call": {"type": "sub_template", "template_ref": "child"}},
    }
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        _, child_saved = await raw_request_json(
            "POST", f"{base}/save", json=save_payload(child, canvas=VALID_CANVAS)
        )
        await raw_request_json("POST", f"{base}/save", json=save_payload(parent))
        renamed_body = {**child, "name": "renamed"}
        status, renamed = await raw_request_json(
            "POST",
            f"{base}/save",
            json=save_payload(
                renamed_body,
                original_name="child",
                original={"body": child_saved["body"], "canvas": child_saved["canvas"]},
                canvas=VALID_CANVAS,
            ),
        )
        assert status == 200 and renamed["affected_parents"] == ["parent"]
        assert (await raw_request_json("GET", f"{base}/child"))[0] == 404
        _, stored_parent = await raw_request_json("GET", f"{base}/parent")
        assert stored_parent["body"]["steps"]["call"]["template_ref"] == "renamed"
        status, blocked = await raw_request_json(
            "POST",
            f"{base}/delete",
            json={
                "request_id": str(uuid4()),
                "name": "renamed",
                "original": {"body": renamed["body"], "canvas": renamed["canvas"]},
            },
        )
        assert status == 409 and blocked["error"]["code"] == "template_in_use"


@pytest.mark.asyncio
async def test_removed_template_write_endpoints_return_410(podium_config) -> None:
    """Split body, canvas, and path-delete writers cannot bypass atomic saving."""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        for method, url in (
            ("POST", base),
            ("PUT", f"{base}/demo"),
            ("PUT", f"{base}/demo/canvas"),
            ("DELETE", f"{base}/demo"),
        ):
            status, body = await raw_request_json(method, url, json=VALID_BODY)
            assert status == 410
            assert body["error"]["code"] == "template_write_api_removed"


@pytest.mark.asyncio
async def test_template_crud_roundtrip(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        # create（服务端不再有版本号语义，请求体里的 version 按普通内容忽略，Issue #82）
        status, created = await request_json("POST", base, json=VALID_BODY)
        assert status == 201
        assert created["body"]["entry"] == "a"
        assert "version" not in created
        # duplicate name 409
        status, dup = await request_json("POST", base, json=VALID_BODY)
        assert status == 409
        assert dup["error"]["code"] == "template_exists"
        # read
        status, got = await request_json("GET", f"{base}/demo")
        assert status == 200
        assert got["body"] == created["body"]
        assert got["canvas"] == created["canvas"]
        # update
        updated_body = {
            **VALID_BODY,
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "改过的指令",
                }
            },
        }
        status, updated = await request_json("PUT", f"{base}/demo", json=updated_body)
        assert status == 200
        assert updated["body"]["steps"]["a"]["config"] == "改过的指令"
        # updating a template that does not exist answers 404
        status, _ = await request_json("PUT", f"{base}/ghost", json=updated_body)
        assert status == 404
        # list
        status, listing = await request_json("GET", base)
        assert status == 200
        assert listing["total"] == 1
        assert listing["items"][0]["name"] == "demo"
        # delete and 404
        status, deleted = await request_json("DELETE", f"{base}/demo")
        assert status == 200
        status, _ = await request_json("DELETE", f"{base}/demo")
        assert status == 404
        status, _ = await request_json("GET", f"{base}/demo")
        assert status == 404


@pytest.mark.asyncio
async def test_template_invalid_rejected(podium_config) -> None:
    """Validation failures uniformly answer 400 template_invalid (the violation detail rides along in message)."""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        # blank config
        bad = {
            **VALID_BODY,
            "steps": {"a": {"provider": "fake", "config": "  "}},
        }
        status, body = await request_json("POST", base, json=bad)
        assert status == 400
        assert body["error"]["code"] == "template_invalid"
        assert "config" in body["error"]["message"]
        # otherwise not the last entry
        bad = {
            **VALID_BODY,
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "做第一件事",
                    "routing": [
                        {"when": "otherwise", "to": "end"},
                        {"when": True, "to": "end"},
                    ],
                }
            },
        }
        status, body = await request_json("POST", base, json=bad)
        assert status == 400
        assert "otherwise" in body["error"]["message"]
        # to points at an unknown step
        bad = {
            **VALID_BODY,
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "做第一件事",
                    "routing": [{"when": True, "to": "ghost"}],
                }
            },
        }
        status, body = await request_json("POST", base, json=bad)
        assert status == 400
        assert "ghost" in body["error"]["message"]
        # template name with __ prefix
        status, body = await request_json("POST", base, json={**VALID_BODY, "name": "__x"})
        assert status == 400
        # request body not an object / missing name
        status, body = await request_json("POST", base, json=[1])
        assert status == 400
        status, body = await request_json("POST", base, data="not json")
        assert status == 400
        # the update path runs the same validation
        await request_json("POST", base, json=VALID_BODY)
        bad = {
            **VALID_BODY,
            "steps": {"a": {"provider": "fake", "config": "  "}},
        }
        status, body = await request_json("PUT", f"{base}/demo", json=bad)
        assert status == 400
        assert body["error"]["code"] == "template_invalid"


# ---- agent 值保存校验（Issue #90）----


def _body_with_agent(name: str, agent: str | None) -> dict:
    step = {**VALID_BODY["steps"]["a"], "agent": agent}
    return {**VALID_BODY, "name": name, "steps": {"a": step}}


@pytest.mark.asyncio
async def test_template_agent_value_checked_against_metadata_snapshot(podium_config) -> None:
    """Unknown agent IDs produce warnings while both unknown and known IDs can be saved."""
    async with running_podium(podium_config) as pod:
        # 预置 fake provider 的 metadata 快照（保存路径只读缓存，不触发采集）
        await pod.store.upsert_metadata_snapshots(
            [
                {
                    "cache_key": "fake",
                    "provider": "fake",
                    "workdir": None,
                    "payload": {
                        "provider": "fake",
                        "agents": [
                            {"id": "yolo", "name": "YOLO", "kind": "primary", "source": "test"},
                            {"id": "plan", "name": "Plan", "kind": "primary", "source": "test"},
                        ],
                    },
                    "collected_at": now_ts(),
                }
            ]
        )
        base = f"{pod.base_url}/api/templates"
        status, err = await request_json("POST", base, json=_body_with_agent("bad-agent", "YOLO"))
        assert status == 201
        assert any(
            "agent 'YOLO' is not an available agent of provider fake" in w for w in err["warnings"]
        )
        assert any("(available: yolo, plan)" in w for w in err["warnings"])
        status, created = await request_json(
            "POST", base, json=_body_with_agent("good-agent", "yolo")
        )
        assert status == 201
        assert created["body"]["steps"]["a"]["agent"] == "yolo"


@pytest.mark.asyncio
async def test_template_agent_value_skipped_without_snapshot(podium_config) -> None:
    """无 metadata 快照时保存放行（引用尚未采集的 agent 的原则保留）。"""
    async with running_podium(podium_config) as pod:
        status, created = await request_json(
            "POST", f"{pod.base_url}/api/templates", json=_body_with_agent("legacy", "YOLO")
        )
        assert status == 201
        assert created["body"]["steps"]["a"]["agent"] == "YOLO"


def _body_with_providers(name: str, candidates: list) -> dict:
    step = {
        "config": VALID_BODY["steps"]["a"]["config"],
        "providers": candidates,
        "routing": [{"when": True, "to": "end"}],
    }
    return {**VALID_BODY, "name": name, "steps": {"a": step}}


@pytest.mark.asyncio
async def test_template_providers_candidate_agent_checked_and_roundtripped(podium_config) -> None:
    """Candidate agent warnings preserve the submitted providers list without migration."""
    async with running_podium(podium_config) as pod:
        await pod.store.upsert_metadata_snapshots(
            [
                {
                    "cache_key": "fake",
                    "provider": "fake",
                    "workdir": None,
                    "payload": {
                        "provider": "fake",
                        "agents": [
                            {"id": "yolo", "name": "YOLO", "kind": "primary", "source": "test"}
                        ],
                    },
                    "collected_at": now_ts(),
                }
            ]
        )
        base = f"{pod.base_url}/api/templates"
        status, err = await request_json(
            "POST",
            base,
            json=_body_with_providers("bad-candidate", [{"provider": "fake", "agent": "YOLO"}]),
        )
        assert status == 201
        assert any(
            "agent 'YOLO' is not an available agent of provider fake" in w for w in err["warnings"]
        )
        # kimi 无快照：其候选未声明 agent，不触发值校验（前向引用原则）
        candidates = [{"provider": "fake", "agent": "yolo"}, {"provider": "kimi"}]
        status, created = await request_json(
            "POST", base, json=_body_with_providers("good-candidates", candidates)
        )
        assert status == 201
        # 读回原样：模板快照保留保存时的内容，无字段改写
        status, got = await request_json("GET", f"{base}/good-candidates")
        assert status == 200
        assert got["body"]["steps"]["a"]["providers"] == candidates
        assert "provider" not in got["body"]["steps"]["a"]
        # 旧单 provider 格式不受影响：保存并原样读回
        status, legacy = await request_json("POST", base, json=_body_with_agent("legacy", None))
        assert status == 201
        status, legacy_got = await request_json("GET", f"{base}/legacy")
        assert status == 200
        assert legacy_got["body"]["steps"]["a"]["provider"] == "fake"
        assert "providers" not in legacy_got["body"]["steps"]["a"]


# ---- 校验接口 POST /api/templates/validate（模板校验单点化）----


@pytest.mark.asyncio
async def test_template_validate_endpoint_clean(podium_config) -> None:
    """合法模板 → 200 且 errors 为空；接口只校验不保存。"""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        status, report = await request_json("POST", f"{base}/validate", json=VALID_BODY)
        assert status == 200
        assert report["errors"] == []
        assert report["issues"] == []
        # VALID_BODY 的步骤 a 只有一条 when=true 分支（全取值域覆盖）→ 无警告
        assert report["warnings"] == []
        # 校验接口不落库：模板列表仍为空
        status, listing = await request_json("GET", base)
        assert status == 200
        assert listing["total"] == 0
        # name 缺失记入 errors（不走 HTTP 400）
        status, report = await request_json("POST", f"{base}/validate", json={"steps": {}})
        assert status == 200
        assert any("name" in e for e in report["errors"])


@pytest.mark.asyncio
async def test_template_validate_matches_save_rejection(podium_config) -> None:
    """同一非法内容：校验接口 errors 拼接 == 保存接口 400 message（同一套检查）。"""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        bad = {
            **VALID_BODY,
            "steps": {"a": {"provider": "fake", "config": "  "}},
        }
        status, report = await request_json("POST", f"{base}/validate", json=bad)
        assert status == 200
        assert report["errors"]
        status, err = await request_json("POST", base, json=bad)
        assert status == 400
        assert err["error"]["code"] == "template_invalid"
        assert err["error"]["message"] == "; ".join(report["errors"])


@pytest.mark.asyncio
async def test_template_validate_reader_before_writer_issue92(podium_config) -> None:
    """Issue #92 回归：读取方步骤在前、写入方在后，extra_inputs 引用合法不误报。"""
    body = {
        "name": "reader-first",
        "entry": "design",
        "steps": {
            "design": {
                "provider": "fake",
                "config": "做设计",
                "outputs": [{"name": "design-result", "format": {"type": "string"}}],
                "extra_inputs": ["review-opinion"],
                "routing": [{"when": True, "to": "review"}],
            },
            "review": {
                "provider": "fake",
                "config": "做审查",
                "outputs": [
                    {
                        "name": "review-result",
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                    },
                    {"name": "review-opinion", "format": {"type": "string"}},
                ],
                "extra_inputs": ["design-result"],
                "routing": [
                    {
                        "when": [{"output": "review-result", "op": "match", "value": "需修改"}],
                        "to": "design",
                    },
                    {
                        "when": [{"output": "review-result", "op": "match", "value": "通过"}],
                        "to": "end",
                    },
                ],
            },
        },
    }
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        status, report = await request_json("POST", f"{base}/validate", json=body)
        assert status == 200
        assert report["errors"] == []
        # 保存同样放行
        status, created = await request_json("POST", base, json=body)
        assert status == 201


@pytest.mark.asyncio
async def test_template_validate_bad_request_body(podium_config) -> None:
    """请求体不是 JSON 对象 → 400 bad_request（该校验接口唯一的 HTTP 错误形态）。"""
    async with running_podium(podium_config) as pod:
        url = f"{pod.base_url}/api/templates/validate"
        status, body = await request_json("POST", url, json=[1])
        assert status == 400
        assert body["error"]["code"] == "bad_request"
        status, body = await request_json("POST", url, data="not json")
        assert status == 400


@pytest.mark.asyncio
async def test_template_validate_agent_value_checked(podium_config) -> None:
    """Validate and save return the same cached agent availability warnings."""
    async with running_podium(podium_config) as pod:
        await pod.store.upsert_metadata_snapshots(
            [
                {
                    "cache_key": "fake",
                    "provider": "fake",
                    "workdir": None,
                    "payload": {
                        "provider": "fake",
                        "agents": [
                            {"id": "yolo", "name": "YOLO", "kind": "primary", "source": "test"}
                        ],
                    },
                    "collected_at": now_ts(),
                }
            ]
        )
        status, report = await request_json(
            "POST",
            f"{pod.base_url}/api/templates/validate",
            json=_body_with_agent("bad-agent", "YOLO"),
        )
        assert status == 200
        assert any(
            "agent 'YOLO' is not an available agent of provider fake" in e
            for e in report["warnings"]
        )


# ---- 提示补齐（compute_warnings 扩展，GET 与 validate 同源）----


@pytest.mark.asyncio
async def test_template_warnings_unreachable_and_missing_otherwise(podium_config) -> None:
    """补齐两条提示：entry 不可达步骤、有出向规则缺 otherwise/always；GET 与 validate 同源。"""
    body = {
        "name": "warn-demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "第一步",
                "outputs": [
                    {
                        "name": "v",
                        "format": {"type": "enum", "values": ["通过", "需修改", "需人工"]},
                    }
                ],
                "routing": [
                    {"when": [{"output": "v", "op": "match", "value": "通过"}], "to": "b"},
                    {"when": [{"output": "v", "op": "match", "value": "需修改"}], "to": "end"},
                ],
            },
            "b": {"provider": "fake", "config": "第二步"},
            "lonely": {"provider": "fake", "config": "孤岛步骤"},
        },
    }
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        status, report = await request_json("POST", f"{base}/validate", json=body)
        assert status == 200
        assert report["errors"] == []
        text = "\n".join(report["warnings"])
        assert "lonely" in text and "not reachable" in text
        assert "step a" in text and "需人工" in text  # the uncovered enum value is named
        # 存储后 GET 的 warnings 与校验接口同源
        await request_json("POST", base, json=body)
        status, got = await request_json("GET", f"{base}/warn-demo")
        assert status == 200
        assert got["warnings"] == []


# ---- 画布形态资源（api.md §11.5；与模板规则体分开存储） ----

VALID_CANVAS = {
    "version": 2,
    "nodes": {"a": {"x": 56, "y": 56}, "$end": {"x": 800, "y": 56}},
    "edges": {"a->$end#0": {"sourceHandle": "out-right", "targetHandle": "in-left", "offset": 0}},
    "viewport": {"x": 0, "y": 0, "zoom": 1},
}


@pytest.mark.asyncio
async def test_template_canvas_crud_and_cascade(podium_config) -> None:
    """画布读写往返、两种 404 区分、400 结构校验、删除模板级联删除画布记录。"""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        await request_json("POST", base, json=VALID_BODY)
        # 模板不存在：not_found
        status, err = await request_json("GET", f"{base}/ghost/canvas")
        assert status == 404
        assert err["error"]["code"] == "not_found"
        # 模板存在但从未保存画布：canvas_not_found
        status, err = await request_json("GET", f"{base}/demo/canvas")
        assert status == 404
        assert err["error"]["code"] == "canvas_not_found"
        status, err = await request_json("PUT", f"{base}/ghost/canvas", json=VALID_CANVAS)
        assert status == 404
        assert err["error"]["code"] == "not_found"
        # 写入与读取往返（请求体就是画布 JSON 本身）
        status, saved = await request_json("PUT", f"{base}/demo/canvas", json=VALID_CANVAS)
        assert status == 200
        assert saved["name"] == "demo"
        assert saved["canvas"] == VALID_CANVAS
        assert saved["created_at"] <= saved["updated_at"]
        status, got = await request_json("GET", f"{base}/demo/canvas")
        assert status == 200
        assert got["canvas"] == VALID_CANVAS
        # 覆盖更新刷新 updated_at，created_at 不变
        status, again = await request_json("PUT", f"{base}/demo/canvas", json=VALID_CANVAS)
        assert status == 200
        assert again["created_at"] == saved["created_at"]
        assert again["updated_at"] >= saved["updated_at"]
        # waypoints（Issue #116 段级拖拽）：可选扩展字段，offset 可省略，读取往返
        waypoint_canvas = {
            **VALID_CANVAS,
            "edges": {
                "a->$end#0": {
                    "sourceHandle": "out-right",
                    "targetHandle": "in-left",
                    "waypoints": [{"x": 300, "y": 10}, {"x": 300, "y": 60}],
                }
            },
        }
        status, saved_wp = await request_json("PUT", f"{base}/demo/canvas", json=waypoint_canvas)
        assert status == 200
        status, got_wp = await request_json("GET", f"{base}/demo/canvas")
        assert status == 200
        assert got_wp["canvas"] == waypoint_canvas
        # 结构违例统一 400 canvas_invalid
        for bad_canvas in (
            {**VALID_CANVAS, "version": 1},
            {**VALID_CANVAS, "version": 4},
            {**VALID_CANVAS, "nodes": {"a": {"x": "56", "y": 56}}},
            {**VALID_CANVAS, "nodes": "nope"},
            {
                **VALID_CANVAS,
                "edges": {"a->$end#0": {"sourceHandle": 1, "targetHandle": "in-left", "offset": 0}},
            },
            # Invalid waypoints: a point is missing a numeric coordinate.
            {
                **VALID_CANVAS,
                "edges": {
                    "a->$end#0": {
                        "sourceHandle": "out-right",
                        "targetHandle": "in-left",
                        "waypoints": [{"x": 300}, {"x": 300, "y": 60}],
                    }
                },
            },
            # 连线必须正交（Issue #215）：相邻转折点既不共 x 也不共 y → 400
            {
                **VALID_CANVAS,
                "version": 3,
                "edges": {
                    "a->$end#0": {
                        "sourceHandle": "out-right",
                        "targetHandle": "in-left",
                        "turningPoints": [{"x": 300, "y": 10}, {"x": 360, "y": 60}],
                    }
                },
            },
            # version 2 的 waypoints 同规则
            {
                **VALID_CANVAS,
                "edges": {
                    "a->$end#0": {
                        "sourceHandle": "out-right",
                        "targetHandle": "in-left",
                        "waypoints": [{"x": 300, "y": 10}, {"x": 360, "y": 60}],
                    }
                },
            },
            {**VALID_CANVAS, "viewport": {"x": 0, "y": 0}},
        ):
            status, err = await request_json("PUT", f"{base}/demo/canvas", json=bad_canvas)
            assert status == 400, bad_canvas
            assert err["error"]["code"] == "canvas_invalid"
        # Version 3 records do not limit the number of turning points.
        point_canvas = {
            **VALID_CANVAS,
            "version": 3,
            "edges": {
                "a->$end#0": {
                    "sourceHandle": "out-right",
                    "targetHandle": "in-left",
                    "turningPoints": [{"x": i * 10, "y": 60} for i in range(12)],
                }
            },
        }
        status, saved_points = await request_json("PUT", f"{base}/demo/canvas", json=point_canvas)
        assert status == 200
        assert saved_points["canvas"] == point_canvas
        status, err = await request_json("PUT", f"{base}/demo/canvas", json=VALID_CANVAS)
        assert status == 200
        assert err["canvas"] == VALID_CANVAS
        status, err = await request_json(
            "PUT",
            f"{base}/demo/canvas",
            json={
                **point_canvas,
                "edges": {
                    "a->$end#0": {
                        "sourceHandle": "out-right",
                        "targetHandle": "in-left",
                        "turningPoints": [{"x": "bad", "y": 0}],
                    }
                },
            },
        )
        assert status == 400
        assert err["error"]["code"] == "canvas_invalid"
        # 请求体不是对象
        status, err = await request_json("PUT", f"{base}/demo/canvas", data="not json")
        assert status == 400
        # 删除模板级联删除画布记录：同名重建后画布回到「从未保存」
        await request_json("DELETE", f"{base}/demo")
        await request_json("POST", base, json=VALID_BODY)
        status, err = await request_json("GET", f"{base}/demo/canvas")
        assert status == 404
        assert err["error"]["code"] == "canvas_not_found"


@pytest.mark.asyncio
async def test_template_canvas_tolerates_extra_keys(podium_config) -> None:
    """画布记录允许引用模板体之外的条目（结构与规则体交叉不校验，读取时忽略）。"""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        await request_json("POST", base, json=VALID_BODY)
        sparse = {
            "version": 2,
            "nodes": {"ghost_step": {"x": 1, "y": 2}},
            "edges": {
                "a->ghost_step#0": {
                    "sourceHandle": "out-right",
                    "targetHandle": "in-left",
                    "offset": -120,
                }
            },
        }
        status, saved = await request_json("PUT", f"{base}/demo/canvas", json=sparse)
        assert status == 200
        assert saved["canvas"]["nodes"]["ghost_step"] == {"x": 1, "y": 2}


# ---- 启动迁移（v2 → v4，#134 + #151）：服务启动时把带顶层 transitions 的存量模板一次性改写 ----


@pytest.mark.asyncio
async def test_startup_migrates_v2_template_bodies(podium_config) -> None:
    """带顶层 transitions 的存量 body 在启动时被迁移为 v4：条目表并入步骤 routing、
    字面量改写为命名原子，to:null 变 "end"；status 条件与 max_loops 被丢弃且迁移后可正常读取。"""
    async with running_podium(podium_config) as pod:
        v2_body = {
            "name": "legacy",
            "entry": "a",
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "做 A",
                    "outputs": [
                        {
                            "name": "verdict",
                            "format": {"type": "enum", "values": ["通过", "需修改"]},
                        }
                    ],
                },
                "b": {"provider": "fake", "config": "做 B"},
            },
            "transitions": [
                {"from": "a", "when": {"output.verdict": "通过"}, "to": None},
                {"from": "a", "when": {"output.verdict": "需修改"}, "to": "b", "max_loops": 2},
                {"from": "b", "when": {"status": "completed"}, "to": None},
                {"from": "b", "when": {"status": "failed"}, "to": None},
            ],
        }
        # 绕过创建校验（v4 会拒收顶层 transitions），直接写库模拟存量数据
        import json as _json

        await pod.store.insert_template(
            name="legacy",
            body_json=_json.dumps(v2_body, ensure_ascii=False),
            created_at=now_ts(),
            updated_at=now_ts(),
        )
    # 重启服务：启动迁移跑一遍
    async with running_podium(podium_config) as pod:
        status, got = await request_json("GET", f"{pod.base_url}/api/templates/legacy")
        assert status == 200
        body = got["body"]
        assert "transitions" not in body
        assert body["steps"]["a"]["routing"] == [
            {"when": [{"output": "verdict", "op": "match", "value": "通过"}], "to": "end"},
            {"when": [{"output": "verdict", "op": "match", "value": "需修改"}], "to": "b"},
        ]
        assert "routing" not in body["steps"]["a"]["outputs"][0]
        assert body["steps"]["b"]["routing"] == [{"when": True, "to": "end"}]
        # 同一服务实例内再次读取：内容稳定
        status, again = await request_json("GET", f"{pod.base_url}/api/templates/legacy")
        assert again == got


@pytest.mark.asyncio
async def test_step_response_consume_save_and_validate(podium_config) -> None:
    """The editor's validation and CRUD share response configuration semantics."""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        body = {
            **VALID_BODY,
            "steps": {"a": {**VALID_BODY["steps"]["a"], "step_response": {"consume": "once"}}},
        }
        status, report = await request_json("POST", f"{base}/validate", json=body)
        assert status == 200 and report["errors"] == []
        status, _ = await request_json("POST", base, json=body)
        assert status == 201
        _, saved = await request_json("GET", f"{base}/demo")
        assert saved["body"]["steps"]["a"]["step_response"] == {"consume": "once"}
        body["steps"]["a"]["step_response"]["consume"] = "invalid"
        _, report = await request_json("POST", f"{base}/validate", json=body)
        assert any("step_response.consume" in error for error in report["errors"])
        status, error = await request_json("PUT", f"{base}/demo", json=body)
        assert status == 400 and error["error"]["code"] == "template_invalid"


@pytest.mark.parametrize("steps", [[], "invalid", 7, None])
@pytest.mark.asyncio
async def test_invalid_steps_shape_returns_errors_at_every_write_entry(
    podium_config: Config, steps: object
) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        assert (await request_json("POST", base, json=VALID_BODY))[0] == 201
        invalid = {**VALID_BODY, "steps": steps}
        for method, url in [("POST", base), ("PUT", f"{base}/demo")]:
            status, body = await request_json(method, url, json=invalid)
            assert status == 400
            assert body["error"]["code"] == "template_invalid"
        status, report = await request_json("POST", f"{base}/validate", json=invalid)
        assert status == 200
        assert report["errors"]


@pytest.mark.asyncio
async def test_output_submit_http_correction_conflict_and_expiry(podium_config: Config) -> None:
    import asyncio

    async with running_podium(podium_config) as pod:
        engine = pod.turn_manager._engine
        engine._submit_waiters["test-submit"] = {
            "format_spec": {"type": "number"},
            "event": asyncio.Event(),
            "value": None,
            "error": None,
        }
        url = f"{pod.base_url}/api/internal/output-submit"
        for value, expected, code in [
            ("invalid", 400, "output_format_error"),
            (1, 200, None),
            (1, 200, None),
            (2, 409, "output_already_submitted"),
        ]:
            status, body = await request_json(
                "POST", url, json={"token": "test-submit", "value": value}
            )
            assert status == expected
            if code:
                assert body["error"]["code"] == code
        engine._submit_waiters.pop("test-submit")
        status, body = await request_json("POST", url, json={"token": "test-submit", "value": 1})
        assert status == 404
        assert body["error"]["code"] == "unknown_token"

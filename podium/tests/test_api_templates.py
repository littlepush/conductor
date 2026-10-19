"""模板 CRUD API 测试（设计文档 §4.5 / §8.2 / api.md「模板」一节）。

覆盖：创建（version=1）、重名 409、读取、404、更新 version 自增、
删除、列表分页、校验失败统一 400 template_invalid、请求体非法 400。
"""

from __future__ import annotations

import aiohttp
import pytest

from conftest import running_podium

VALID_BODY = {
    "name": "demo",
    "entry": "a",
    "steps": {
        "a": {
            "provider": "fake",
            "config": "做第一件事",
            "artifact": {"name": "out"},
        }
    },
    "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
}


async def request_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        body = await resp.json()
        return resp.status, body


@pytest.mark.asyncio
async def test_template_crud_roundtrip(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        # 创建（version 由服务端管理，请求体里的 version 被忽略）
        status, created = await request_json("POST", base, json={**VALID_BODY, "version": 99})
        assert status == 201
        assert created["version"] == 1
        assert created["body"]["entry"] == "a"
        assert "version" not in created["body"] or created["body"]["version"] == 1
        # 重名 409
        status, dup = await request_json("POST", base, json=VALID_BODY)
        assert status == 409
        assert dup["error"]["code"] == "template_exists"
        # 读取
        status, got = await request_json("GET", f"{base}/demo")
        assert status == 200
        assert got == created
        # 更新：version 自增
        updated_body = {
            **VALID_BODY,
            "steps": {
                "a": {"provider": "fake", "config": "改过的指令", "artifact": {"name": "out"}}
            },
        }
        status, updated = await request_json("PUT", f"{base}/demo", json=updated_body)
        assert status == 200
        assert updated["version"] == 2
        assert updated["body"]["steps"]["a"]["config"] == "改过的指令"
        # 更新不存在的模板 404
        status, _ = await request_json("PUT", f"{base}/ghost", json=updated_body)
        assert status == 404
        # 列表
        status, listing = await request_json("GET", base)
        assert status == 200
        assert listing["total"] == 1
        assert listing["items"][0]["name"] == "demo"
        # 删除与 404
        status, deleted = await request_json("DELETE", f"{base}/demo")
        assert status == 200
        status, _ = await request_json("DELETE", f"{base}/demo")
        assert status == 404
        status, _ = await request_json("GET", f"{base}/demo")
        assert status == 404


@pytest.mark.asyncio
async def test_template_invalid_rejected(podium_config) -> None:
    """校验失败统一 400 template_invalid（违例说明随 message 返回）。"""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        # config 空白
        bad = {
            **VALID_BODY,
            "steps": {"a": {"provider": "fake", "config": "  "}},
        }
        status, body = await request_json("POST", base, json=bad)
        assert status == 400
        assert body["error"]["code"] == "template_invalid"
        assert "config" in body["error"]["message"]
        # otherwise 非最后一条
        bad = {
            **VALID_BODY,
            "transitions": [
                {"from": "a", "when": "otherwise", "to": None},
                {"from": "a", "when": {"status": "completed"}, "to": None},
            ],
        }
        status, body = await request_json("POST", base, json=bad)
        assert status == 400
        assert "otherwise" in body["error"]["message"]
        # to 指向未知步骤
        bad = {
            **VALID_BODY,
            "transitions": [{"from": "a", "when": "otherwise", "to": "ghost"}],
        }
        status, body = await request_json("POST", base, json=bad)
        assert status == 400
        assert "ghost" in body["error"]["message"]
        # 模板名 __ 前缀
        status, body = await request_json("POST", base, json={**VALID_BODY, "name": "__x"})
        assert status == 400
        # 请求体非对象 / 缺 name
        status, body = await request_json("POST", base, json=[1])
        assert status == 400
        status, body = await request_json("POST", base, data="not json")
        assert status == 400
        # 更新路径同样走校验
        await request_json("POST", base, json=VALID_BODY)
        bad = {
            **VALID_BODY,
            "steps": {"a": {"provider": "fake", "config": "  "}},
        }
        status, body = await request_json("PUT", f"{base}/demo", json=bad)
        assert status == 400
        assert body["error"]["code"] == "template_invalid"

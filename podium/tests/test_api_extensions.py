"""扩展配置五组 API 的端点测试（api.md §17–§21；设计 §8 E2.2 验证清单）。

覆盖：MCP 两层校验矩阵（机制层非空约束 / 应用层值结构与 type 一致性 / name
唯一 409）、PATCH 部分更新语义、agents-md 读写删、skills zip 上传与 SKILL.md
在线编辑、custom-agents frontmatter 校验、sync 手动触发（202）与状态查询。
鉴权走既有中间件（running_podium 默认无凭据，放行全部请求）。

写端点会调度自动同步（后台任务）；测试环境没有 baton 可执行文件，调度轮次
会以 failed 落库——这不影响本文件的断言（同步行为在 test_provisioning.py
用 fake 替身专测）。
"""

from __future__ import annotations

import asyncio
import io
import zipfile

import aiohttp
import pytest

from conftest import running_podium

BASE_VALID = {"type": "http", "url": "https://penpot.example/mcp"}
OVERRIDES_THREE = {
    "opencode": {"type": "http", "url": "https://penpot.example?userToken=oc"},
    "kimi": {"type": "http", "url": "https://penpot.example?userToken=kimi"},
    "zcode": {"type": "http", "url": "https://penpot.example?userToken=zc"},
}


async def request_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        try:
            body = await resp.json()
        except aiohttp.ContentTypeError:
            body = {}
        return resp.status, body


def skill_zip(name: str, description: str = "手册") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("SKILL.md", f"---\nname: {name}\ndescription: {description}\n---\n正文")
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_mcp_server_crud_and_validation(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/mcp-servers"
        # 创建（base 缺席、三个覆盖）：201
        status, created = await request_json(
            "POST", base, json={"name": "penpot", "overrides": OVERRIDES_THREE}
        )
        assert status == 201
        assert created["name"] == "penpot" and created["base"] is None
        assert created["overrides"]["opencode"]["url"].endswith("userToken=oc")
        assert created["enabled"] is True
        server_id = created["id"]
        # 列表
        status, listing = await request_json("GET", base)
        assert status == 200 and listing["total"] == 1
        # 名字唯一 → 409 mcp_name_taken
        status, dup = await request_json("POST", base, json={"name": "penpot", "base": BASE_VALID})
        assert status == 409 and dup["error"]["code"] == "mcp_name_taken"
        # 机制层：全空 400
        status, err = await request_json("POST", base, json={"name": "empty"})
        assert status == 400 and "至少一个非空" in err["error"]["message"]
        # 机制层：overrides 键形态
        status, err = await request_json(
            "POST", base, json={"name": "bad-key", "overrides": {"Bad_Key": BASE_VALID}}
        )
        assert status == 400 and "provider 名形态" in err["error"]["message"]
        # 应用层：http 带 command
        status, err = await request_json(
            "POST",
            base,
            json={"name": "bad-value", "base": {"type": "http", "url": "u", "command": ["x"]}},
        )
        assert status == 400 and "不允许出现 command" in err["error"]["message"]
        # 应用层：type 混用
        status, err = await request_json(
            "POST",
            base,
            json={
                "name": "mixed",
                "base": {"type": "http", "url": "u"},
                "overrides": {"opencode": {"type": "stdio", "command": ["x"]}},
            },
        )
        assert status == 400 and "type 必须一致" in err["error"]["message"]
        # PATCH：enabled 翻转（暂停）
        status, patched = await request_json(
            "PATCH", f"{base}/{server_id}", json={"enabled": False}
        )
        assert status == 200 and patched["enabled"] is False
        # PATCH：显式置空 base 后 overrides 仍非空（合法）
        status, with_base = await request_json(
            "POST",
            base,
            json={
                "name": "with-base",
                "base": BASE_VALID,
                "overrides": {"opencode": {"type": "http", "url": "https://o"}},
            },
        )
        assert status == 201
        status, patched = await request_json(
            "PATCH", f"{base}/{with_base['id']}", json={"base": None}
        )
        assert status == 200 and patched["base"] is None
        # PATCH：把 overrides 清空且 base 也空 → 400
        status, err = await request_json(
            "PATCH", f"{base}/{with_base['id']}", json={"overrides": {}}
        )
        assert status == 400
        # name 改名（同步以新名为准，旧名靠 ledger 差集清理——此处只验 API）
        status, renamed = await request_json(
            "PATCH", f"{base}/{server_id}", json={"name": "penpot-renamed"}
        )
        assert status == 200 and renamed["name"] == "penpot-renamed"
        # DELETE → 204；再删 → 404
        status, _ = await request_json("DELETE", f"{base}/{server_id}")
        assert status == 204
        status, _ = await request_json("DELETE", f"{base}/{server_id}")
        assert status == 404


@pytest.mark.asyncio
async def test_agents_md_roundtrip(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/agents-md"
        # 初始空形态
        status, got = await request_json("GET", base)
        assert status == 200 and got["global"]["content"] == "" and got["providers"] == {}
        # 写全局段 + 差异段
        status, put = await request_json("PUT", f"{base}/global", json={"content": "全局段"})
        assert status == 200 and put["content"] == "全局段"
        status, put = await request_json("PUT", f"{base}/opencode", json={"content": "差异段"})
        assert status == 200
        status, got = await request_json("GET", base)
        assert got["providers"]["opencode"]["content"] == "差异段"
        # 非法 provider 名
        status, err = await request_json("PUT", f"{base}/Bad_Name", json={"content": "x"})
        assert status == 400
        # 删差异段；再删 404
        status, _ = await request_json("DELETE", f"{base}/opencode")
        assert status == 204
        status, _ = await request_json("DELETE", f"{base}/opencode")
        assert status == 404
        # global 不可删
        status, err = await request_json("DELETE", f"{base}/global")
        assert status == 400


@pytest.mark.asyncio
async def test_skills_upload_and_edit(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/skills"
        data = aiohttp.FormData()
        data.add_field(
            "file",
            skill_zip("glab-cli", "Gitlab 使用手册"),
            filename="glab-cli.zip",
            content_type="application/zip",
        )
        status, created = await request_json("POST", f"{base}?name=glab-cli", data=data)
        assert status == 201
        assert created["name"] == "glab-cli" and created["description"] == "Gitlab 使用手册"
        assert created["file_count"] == 1
        skill_id = created["id"]
        # frontmatter name 与请求不符 → 400 skill_invalid
        data = aiohttp.FormData()
        data.add_field("file", skill_zip("other"), filename="x.zip", content_type="application/zip")
        status, err = await request_json("POST", f"{base}?name=glab-cli2", data=data)
        assert status == 400 and err["error"]["code"] == "skill_invalid"
        # 详情 + 文件清单
        status, detail = await request_json("GET", f"{base}/{skill_id}")
        assert status == 200 and detail["files"][0]["path"] == "SKILL.md"
        # 读包内文件
        status, content = await request_json("GET", f"{base}/{skill_id}/content?path=SKILL.md")
        assert status == 200 and "name: glab-cli" in content["content"]
        # 路径越界
        status, err = await request_json("GET", f"{base}/{skill_id}/content?path=../escape")
        assert status == 400
        # SKILL.md 在线编辑（name 必须一致；description 重新提取）
        status, put = await request_json(
            "PUT",
            f"{base}/{skill_id}/skill-md",
            json={"content": "---\nname: glab-cli\ndescription: 新描述\n---\n新正文"},
        )
        assert status == 200 and put["description"] == "新描述"
        # SKILL.md 编辑改成别的 name → 400
        status, err = await request_json(
            "PUT", f"{base}/{skill_id}/skill-md", json={"content": "---\nname: other\n---"}
        )
        assert status == 400
        # 全量替换（新包没有多余文件）
        data = aiohttp.FormData()
        data.add_field(
            "file",
            skill_zip("glab-cli", "替换后"),
            filename="g.zip",
            content_type="application/zip",
        )
        status, replaced = await request_json("PUT", f"{base}/{skill_id}", data=data)
        assert status == 200 and replaced["description"] == "替换后"
        # 删除
        status, _ = await request_json("DELETE", f"{base}/{skill_id}")
        assert status == 204
        status, _ = await request_json("GET", f"{base}/{skill_id}")
        assert status == 404


@pytest.mark.asyncio
async def test_custom_agents_roundtrip(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/custom-agents"
        content = "---\nname: archer\ndescription: 内网代理\n---\n提示词正文"
        status, created = await request_json(
            "POST", base, json={"name": "archer", "content": content}
        )
        assert status == 201
        assert created["description"] == "内网代理" and "提示词正文" in created["content"]
        agent_id = created["id"]
        # frontmatter name 不符 → 400
        status, err = await request_json("POST", base, json={"name": "clara", "content": content})
        assert status == 400 and err["error"]["code"] == "agent_def_invalid"
        # description 缺失 → 400
        status, err = await request_json(
            "POST", base, json={"name": "clara", "content": "---\nname: clara\n---\n正文"}
        )
        assert status == 400
        # 详情含全文；列表不含正文
        status, detail = await request_json("GET", f"{base}/{agent_id}")
        assert status == 200 and detail["content"] == content
        status, listing = await request_json("GET", base)
        assert listing["total"] == 1 and "content" not in listing["items"][0]
        # PUT 整体替换（name 不可变，frontmatter 必须仍是 archer）
        status, put = await request_json(
            "PUT",
            f"{base}/{agent_id}",
            json={"content": "---\nname: archer\ndescription: 新描述\n---\n新正文"},
        )
        assert status == 200 and put["description"] == "新描述"
        status, err = await request_json(
            "PUT",
            f"{base}/{agent_id}",
            json={"content": "---\nname: clara\ndescription: x\n---"},
        )
        assert status == 400
        # 删除
        status, _ = await request_json("DELETE", f"{base}/{agent_id}")
        assert status == 204
        status, _ = await request_json("GET", f"{base}/{agent_id}")
        assert status == 404


@pytest.mark.asyncio
async def test_sync_trigger_and_status(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/sync"
        # 手动触发（没有 baton 可执行文件：轮次后台失败落库，不影响 202 语义）
        status, started = await request_json("POST", base, json={})
        assert status == 202
        assert started["status"] in ("running", "queued") and started["run_id"]
        # providers 形态校验
        status, err = await request_json("POST", base, json={"providers": "opencode"})
        assert status == 400
        # 状态查询
        await asyncio.sleep(0.3)  # 让后台轮次落定（baton 缺失 → failed）
        status, state = await request_json("GET", base)
        assert status == 200
        assert state["running"] in (True, False)
        assert state["last_run"] is not None
        assert state["last_run"]["id"] == started["run_id"]
        assert len(state["history"]) >= 1
        # ?limit= 生效
        status, limited = await request_json("GET", f"{base}?limit=1")
        assert status == 200 and len(limited["history"]) == 1

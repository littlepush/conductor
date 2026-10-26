"""会话接口测试（设计文档 §8.3 / §10 S2）。

覆盖：创建（必带首 turn、202 响应、缺省值派生、标题截断、400 矩阵、
workdir 不存在）、列表分页、详情（active_turn）、重命名（200 且详情 / 列表一致、
400 矩阵、404、不刷新 updated_at）、删除（级联清空 / 在途 409 /
查无 404 / 取消后可删 / 删除后追加 404）、并发删除与追加互斥（D13）。
"""

import asyncio
import os
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_session, running_podium

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()  # 真实存在的目录（workdir 存在性校验用）


def fake_config(podium_config):
    """baton_exec 指向受控脚本（默认立即退出 0）。"""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


def create_body(**overrides) -> dict:
    body = {"provider": "opencode", "workdir": WORKDIR, "text": "帮我整理安装步骤"}
    body.update(overrides)
    return body


@pytest.mark.asyncio
async def test_create_session_with_first_turn(podium_config) -> None:
    """创建：202 且同时含 session_id 与 turn_id；缺省值 = 首 turn；标题截断 50 字。"""
    from conftest import wait_turn_terminal

    async with running_podium(fake_config(podium_config)) as pod:
        long_text = "这 是 一 个 用 空 格 隔 开 的 超 长 标 题 用 来 验 证 截 断 行 为 的 文 本"
        async with (
            aiohttp.ClientSession() as session,
            session.post(f"{pod.base_url}/api/sessions", json=create_body(text=long_text)) as resp,
        ):
            assert resp.status == 202
            body = await resp.json()
            assert body["status"] == "pending"
            assert body["session_id"].startswith("cs_")
            assert body["turn_id"].startswith("tn_")
            session_id, turn_id = body["session_id"], body["turn_id"]
        row = await wait_turn_terminal(pod.store, turn_id)
        assert row["status"] in ("completed", "incomplete")  # 受控 baton 立即退出
        session_row = await pod.store.get_session(session_id)
        assert session_row["default_provider"] == "opencode"
        assert session_row["default_workdir"] == WORKDIR
        assert session_row["title"] == long_text[:50]
        # user prompt 同步入库（202 返回前完成，§7.3）
        messages, total = await pod.store.list_messages_by_turn(turn_id, 50, 0)
        assert total == 1
        assert len(messages) == 1
        assert messages[0]["role"] == "user"
        assert messages[0]["origin"] == "podium"
        assert messages[0]["content_text"] == long_text


@pytest.mark.asyncio
async def test_create_session_validation_400(podium_config) -> None:
    """创建 400 矩阵：缺 provider / 缺 workdir / 无 prompt / text+prompt 同给 /
    workdir 不存在 / 非 JSON / prompt 块白名单。"""
    async with running_podium(fake_config(podium_config)) as pod:
        cases = [
            create_body(provider=None),
            create_body(provider=""),
            create_body(workdir=None),
            create_body(text=None, prompt=None),
            create_body(text="hi", prompt=[{"type": "text", "text": "hi"}]),
            create_body(workdir="/nonexistent-dir-xyz"),
            create_body(prompt=[{"type": "image", "url": "x"}]),
        ]
        async with aiohttp.ClientSession() as session:
            for body in cases:
                async with session.post(f"{pod.base_url}/api/sessions", json=body) as resp:
                    assert resp.status == 400, f"body={body}"
                    error = (await resp.json())["error"]
                    assert error["code"] == "bad_request"
            # 非 JSON
            async with session.post(f"{pod.base_url}/api/sessions", data="not-json") as resp:
                assert resp.status == 400
        # 无空会话创建：上述失败不留会话行
        rows, total = await pod.store.list_sessions(50, 0)
        assert total == 0


@pytest.mark.asyncio
async def test_create_session_thought_level(podium_config) -> None:
    """thought_level（设计 D5/D7）：合法 → 202 + 详情回显；空串/非字符串 → 400；省略 → NULL。"""
    from conftest import wait_turn_terminal

    async with running_podium(fake_config(podium_config)) as pod:
        async with aiohttp.ClientSession() as session:
            # 合法值：202 + turn 详情回显
            async with session.post(
                f"{pod.base_url}/api/sessions", json=create_body(thought_level="low")
            ) as resp:
                assert resp.status == 202
                created = await resp.json()
            await wait_turn_terminal(pod.store, created["turn_id"])
            async with session.get(
                f"{pod.base_url}/api/sessions/{created['session_id']}/turns/{created['turn_id']}"
            ) as resp:
                assert resp.status == 200
                assert (await resp.json())["thought_level"] == "low"

            # 400 矩阵：空串 / 纯空白 / 非字符串
            for bad in ("", "   ", 123, ["low"], {"value": "low"}):
                async with session.post(
                    f"{pod.base_url}/api/sessions", json=create_body(thought_level=bad)
                ) as resp:
                    assert resp.status == 400, f"thought_level={bad!r}"
                    error = (await resp.json())["error"]
                    assert error["code"] == "bad_request"

            # 省略 → 详情 thought_level 为 NULL
            async with session.post(f"{pod.base_url}/api/sessions", json=create_body()) as resp:
                assert resp.status == 202
                omitted = await resp.json()
            await wait_turn_terminal(pod.store, omitted["turn_id"])
            row = await pod.store.get_turn(omitted["turn_id"])
            assert row["thought_level"] is None
        # 400 的请求不留 turn 行
        _, total = await pod.store.list_turns(created["session_id"], 50, 0)
        assert total == 1


@pytest.mark.asyncio
async def test_create_session_empty_title_boundary(podium_config) -> None:
    """标题空文本边界：首条 prompt 纯 resource_link → 空标题（NOT NULL DEFAULT ''）。"""
    async with running_podium(fake_config(podium_config)) as pod:
        body = create_body(text=None, prompt=[{"type": "resource_link", "uri": "file:///x.pdf"}])
        async with (
            aiohttp.ClientSession() as session,
            session.post(f"{pod.base_url}/api/sessions", json=body) as resp,
        ):
            assert resp.status == 202
            session_id = (await resp.json())["session_id"]
        row = await pod.store.get_session(session_id)
        assert row["title"] == ""


@pytest.mark.asyncio
async def test_list_and_get_session(podium_config) -> None:
    """列表分页（{items,total}）；详情含 active_turn（无在途 null / 有在途快照）。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid_a = await make_session(pod.store)
        sid_b = await make_session(pod.store)
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions?limit=1") as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
            assert body["total"] == 2
            assert len(body["items"]) == 1
            assert body["items"][0]["session_id"] == sid_b  # 插入倒序
            async with session.get(f"{pod.base_url}/api/sessions/{sid_a}") as resp:
                assert resp.status == 200
                detail = await resp.json()
                assert detail["session_id"] == sid_a
                assert detail["active_turn"] is None  # 无在途
            # 有在途：开一个在途 turn 后详情能看到快照
            ctx = await pod.turn_manager.open_turn(
                session_id=sid_a,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "hi"}],
            )
            async with session.get(f"{pod.base_url}/api/sessions/{sid_a}") as resp:
                detail = await resp.json()
                assert detail["active_turn"]["turn_id"] == ctx.turn_id
            # 查无 → 404
            async with session.get(f"{pod.base_url}/api/sessions/cs_ghost") as resp:
                assert resp.status == 404


@pytest.mark.asyncio
async def test_delete_session_cascade(podium_config) -> None:
    """删除：无在途 204 且级联清空；查无 404；删除后再追加 → 404。"""
    from conftest import wait_turn_terminal

    async with running_podium(fake_config(podium_config)) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        # 造全套关联数据：turn（已终态）/ 消息 / 工具调用 / 事件 / binding
        ctx = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        await wait_turn_terminal(pod.store, ctx.turn_id)
        await pod.store.insert_message(
            turn_id=ctx.turn_id,
            session_id=session_id,
            message_id="m1",
            role="assistant",
            origin="agent",
            content_blocks=[{"type": "text", "text": "done"}],
            content_text="done",
            started_at="2026-10-16T00:00:00.000Z",
        )
        await pod.store._conn.execute(  # noqa: SLF001 - 测试直接造工具调用行
            "INSERT INTO tool_calls(turn_id, tool_call_id, session_id) VALUES (?, ?, ?)",
            (ctx.turn_id, "t1", session_id),
        )
        await pod.store._conn.commit()
        await pod.store.insert_event(
            event_id="ev_1",
            turn_id=ctx.turn_id,
            session_id=session_id,
            event="notice",
            ts="2026-10-16T00:00:00.000Z",
            payload={"frame": "event"},
        )
        await pod.store.put_binding(session_id, "fake", "sess_1", "2026-10-16T00:00:00.000Z")

        async with (
            aiohttp.ClientSession() as session,
            session.delete(f"{pod.base_url}/api/sessions/{session_id}") as resp,
        ):
            assert resp.status == 204
            # 查无 → 404
            async with session.delete(f"{pod.base_url}/api/sessions/{session_id}") as resp:
                assert resp.status == 404
            # 删除后再向该 session_id 追加 → 404
            async with session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns",
                json={"text": "hi"},
            ) as resp:
                assert resp.status == 404
        # 级联清空：会话 / turn / 消息 / 工具调用 / 事件 / binding 全部无痕
        assert await pod.store.get_session(session_id) is None
        assert await pod.store.get_turn(ctx.turn_id) is None
        assert (await pod.store.list_messages_by_turn(ctx.turn_id, 50, 0))[0] == []
        assert await pod.store.list_tool_calls(ctx.turn_id) == []
        assert await pod.store.get_events(ctx.turn_id) == []
        assert await pod.store.get_binding(session_id, "fake") is None


@pytest.mark.asyncio
async def test_delete_session_with_active_turn_409(podium_config) -> None:
    """有在途 turn → 409 session_busy（先取消再删）；取消后可删。"""
    import signal  # noqa: F401 - fake baton 需要响应 SIGTERM

    os.environ["FAKE_SLEEP"] = "30"
    config = fake_config(podium_config)
    try:
        async with running_podium(config) as pod:
            session_id = await make_session(pod.store)
            ctx = await pod.turn_manager.publish_turn(
                session_id=session_id,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "hi"}],
            )
            async with (
                aiohttp.ClientSession() as session,
                session.delete(f"{pod.base_url}/api/sessions/{session_id}") as resp,
            ):
                assert resp.status == 409
                assert (await resp.json())["error"]["code"] == "session_busy"
            # 取消（SIGTERM 兜底）→ 终态 → 可删
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/cancel"
                ) as resp,
            ):
                assert resp.status == 202
                assert (await resp.json())["cancel_via"] == "sigterm"
            assert ctx.task is not None
            await asyncio.wait_for(ctx.task, timeout=15)
            async with (
                aiohttp.ClientSession() as session,
                session.delete(f"{pod.base_url}/api/sessions/{session_id}") as resp,
            ):
                assert resp.status == 204
    finally:
        os.environ.pop("FAKE_SLEEP", None)


@pytest.mark.asyncio
async def test_concurrent_delete_and_append_mutually_exclusive(podium_config) -> None:
    """并发删除 / 追加（D13）：严格串行——删除先完成（POST 404）或
    追加先完成（DELETE 409），不出现孤儿 turn 或部分表残留。"""
    os.environ["FAKE_SLEEP"] = "30"
    config = fake_config(podium_config)
    try:
        async with running_podium(config) as pod:
            session_id = await make_session(pod.store, default_workdir=WORKDIR)

            async def do_delete():
                async with (
                    aiohttp.ClientSession() as session,
                    session.delete(f"{pod.base_url}/api/sessions/{session_id}") as resp,
                ):
                    return resp.status

            async def do_append():
                async with (
                    aiohttp.ClientSession() as session,
                    session.post(
                        f"{pod.base_url}/api/sessions/{session_id}/turns",
                        json={"text": "hi"},
                    ) as resp,
                ):
                    body = await resp.json()
                    return resp.status, body.get("turn_id")

            delete_status, (append_status, turn_id) = await asyncio.gather(do_delete(), do_append())
            # 合法组合：删先（204 + 404）或追先（202 + 409）
            assert (delete_status, append_status) in ((204, 404), (409, 202))
            if delete_status == 204:
                # 删除先完成：无孤儿（turn / 消息无残留）
                assert await pod.store.get_turn(turn_id) is None
                assert (await pod.store.list_messages_by_turn(turn_id, 50, 0))[0] == []
            else:
                # 追加先完成：在途 turn 完整存在，删除被 409 拦下
                row = await pod.store.get_turn(turn_id)
                assert row is not None and row["session_id"] == session_id
                assert pod.turn_manager.active_turn_by_id(turn_id) is not None
    finally:
        os.environ.pop("FAKE_SLEEP", None)


@pytest.mark.asyncio
async def test_rename_session_ok(podium_config) -> None:
    """重命名：200 返回详情同构对象（含 active_turn / queued_count）；标题存去空白后的值；
    updated_at 不刷新（口径：最近任务活动时间，重命名不算任务活动）；详情 / 列表一致。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        before = await pod.store.get_session(sid)
        async with aiohttp.ClientSession() as session:
            async with session.patch(
                f"{pod.base_url}/api/sessions/{sid}", json={"title": "  季度总结整理  "}
            ) as resp:
                assert resp.status == 200
                body = await resp.json()
            assert body["session_id"] == sid
            assert body["title"] == "季度总结整理"
            assert body["updated_at"] == before["updated_at"]
            assert body["active_turn"] is None
            assert body["queued_count"] == 0
            # 详情一致
            async with session.get(f"{pod.base_url}/api/sessions/{sid}") as resp:
                assert resp.status == 200
                detail = await resp.json()
            assert detail["title"] == "季度总结整理"
            assert detail["updated_at"] == before["updated_at"]
            assert detail["active_turn"] is None
            assert detail["queued_count"] == 0
            # 列表一致
            async with session.get(f"{pod.base_url}/api/sessions") as resp:
                assert resp.status == 200
                listed = await resp.json()
            item = next(i for i in listed["items"] if i["session_id"] == sid)
            assert item["title"] == "季度总结整理"
            assert item["updated_at"] == before["updated_at"]


@pytest.mark.asyncio
async def test_rename_session_validation_400(podium_config) -> None:
    """重命名 400 矩阵：title 缺省 / 非字符串 / 去空白后为空 / 超长（>100）；请求体非 JSON。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        original = (await pod.store.get_session(sid))["title"]
        long_title = "长" * 101
        async with aiohttp.ClientSession() as session:
            cases = [{}, {"title": 123}, {"title": ""}, {"title": "   "}, {"title": long_title}]
            for body in cases:
                async with session.patch(f"{pod.base_url}/api/sessions/{sid}", json=body) as resp:
                    assert resp.status == 400, f"body={body}"
                    error = (await resp.json())["error"]
                    assert error["code"] == "bad_request"
            async with session.patch(f"{pod.base_url}/api/sessions/{sid}", data="not-json") as resp:
                assert resp.status == 400
        # 全部失败：标题未被改动
        assert (await pod.store.get_session(sid))["title"] == original


@pytest.mark.asyncio
async def test_rename_session_not_found_404(podium_config) -> None:
    """重命名查无会话 → 404 not_found；已有会话不受影响。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        async with (
            aiohttp.ClientSession() as session,
            session.patch(
                f"{pod.base_url}/api/sessions/cs_nonexistent", json={"title": "x"}
            ) as resp,
        ):
            assert resp.status == 404
            error = (await resp.json())["error"]
            assert error["code"] == "not_found"
        assert (await pod.store.get_session(sid))["title"] == "测试会话"


@pytest.mark.asyncio
async def test_rename_session_created_via_api(podium_config) -> None:
    """经 API 创建的会话（标题按首条 prompt 前 50 字符派生）重命名后，
    创建派生规则不受影响，重命名覆盖派生标题。"""
    from conftest import wait_turn_terminal

    async with running_podium(fake_config(podium_config)) as pod:
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{pod.base_url}/api/sessions", json=create_body()) as resp:
                assert resp.status == 202
                created = await resp.json()
            await wait_turn_terminal(pod.store, created["turn_id"])
            sid = created["session_id"]
            assert (await pod.store.get_session(sid))["title"] == "帮我整理安装步骤"
            async with session.patch(
                f"{pod.base_url}/api/sessions/{sid}", json={"title": "改名后的会话"}
            ) as resp:
                assert resp.status == 200
                assert (await resp.json())["title"] == "改名后的会话"
        assert (await pod.store.get_session(sid))["title"] == "改名后的会话"

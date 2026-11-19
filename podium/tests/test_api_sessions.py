"""Session API tests (design doc §8.3 / §10 S2).

Coverage: creation (first turn always included, 202 response, default value
derivation, title truncation, 400 matrix, missing workdir), list paging,
detail (active_turn), last_turn_created_at (null without turns / publish time
only — terminal writes and rename do not refresh it, a new turn does),
rename (200 with detail / listing consistency, 400
matrix, 404, updated_at not refreshed), deletion (cascade cleanup / 409 with
an active turn / 404 when missing / deletable after cancel / 404 when
appending after deletion), and concurrent delete vs append mutual exclusion
(D13).
"""

import asyncio
import json
import os
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_session, running_podium, wait_turn_terminal

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()  # a real directory (for the workdir existence check)


def fake_config(podium_config):
    """baton_exec points at the controlled script (exits 0 immediately by default)."""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


def create_body(**overrides) -> dict:
    body = {"provider": "opencode", "workdir": WORKDIR, "text": "帮我整理安装步骤"}
    body.update(overrides)
    return body


@pytest.mark.asyncio
async def test_create_session_with_first_turn(podium_config) -> None:
    """Create: 202 with both session_id and turn_id; defaults come from the first turn; title truncated to 50 characters."""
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
        assert row["status"] in (
            "completed",
            "incomplete",
        )  # the controlled baton exits immediately
        session_row = await pod.store.get_session(session_id)
        assert session_row["default_provider"] == "opencode"
        assert session_row["default_workdir"] == WORKDIR
        assert session_row["title"] == long_text[:50]
        # user prompt persisted synchronously (completed before the 202 returns, §7.3)
        messages, total = await pod.store.list_messages_by_turn(turn_id, 50, 0)
        assert total == 1
        assert len(messages) == 1
        assert messages[0]["role"] == "user"
        assert messages[0]["origin"] == "podium"
        assert messages[0]["content_text"] == long_text


@pytest.mark.asyncio
async def test_create_session_validation_400(podium_config) -> None:
    """Create 400 matrix: missing provider / missing workdir / no prompt / text+prompt together /
    missing workdir / non-JSON body / prompt block whitelist."""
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
            # Non-JSON body
            async with session.post(f"{pod.base_url}/api/sessions", data="not-json") as resp:
                assert resp.status == 400
        # No empty-session creation: the failures above leave no session rows
        rows, total = await pod.store.list_sessions(50, 0)
        assert total == 0


@pytest.mark.asyncio
async def test_create_session_removes_row_when_first_turn_publish_fails(
    podium_config, monkeypatch
) -> None:
    """A first-turn failure must not leave a session without any turns."""

    async def fail_publish(**_kwargs: object) -> None:
        raise RuntimeError("test first-turn failure")

    async with running_podium(fake_config(podium_config)) as pod:
        monkeypatch.setattr(pod.turn_manager, "publish_turn", fail_publish)
        async with (
            aiohttp.ClientSession() as session,
            session.post(f"{pod.base_url}/api/sessions", json=create_body()) as resp,
        ):
            assert resp.status == 500
        rows, total = await pod.store.list_sessions(50, 0)
        assert rows == []
        assert total == 0


@pytest.mark.asyncio
async def test_create_session_workdir_tilde_expanded(podium_config, tmp_path, monkeypatch) -> None:
    """workdir 支持 ~ 写法：入口处展开为绝对路径再校验和入库（Issue #37）。"""
    target = tmp_path / "real-workdir"
    target.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    async with running_podium(fake_config(podium_config)) as pod:
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{pod.base_url}/api/sessions", json=create_body(workdir="~/real-workdir")
            ) as resp,
        ):
            assert resp.status == 202
            body = await resp.json()
        session_row = await pod.store.get_session(body["session_id"])
        assert session_row["default_workdir"] == str(target)


@pytest.mark.asyncio
async def test_create_session_thought_level(podium_config) -> None:
    """thought_level (design D5/D7): valid -> 202 + echoed in the detail; empty string / non-string -> 400; omitted -> NULL."""
    from conftest import wait_turn_terminal

    async with running_podium(fake_config(podium_config)) as pod:
        async with aiohttp.ClientSession() as session:
            # Valid value: 202 + echoed in the turn detail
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

            # 400 matrix: empty string / whitespace only / non-string
            for bad in ("", "   ", 123, ["low"], {"value": "low"}):
                async with session.post(
                    f"{pod.base_url}/api/sessions", json=create_body(thought_level=bad)
                ) as resp:
                    assert resp.status == 400, f"thought_level={bad!r}"
                    error = (await resp.json())["error"]
                    assert error["code"] == "bad_request"

            # Omitted -> NULL in the turn detail
            async with session.post(f"{pod.base_url}/api/sessions", json=create_body()) as resp:
                assert resp.status == 202
                omitted = await resp.json()
            await wait_turn_terminal(pod.store, omitted["turn_id"])
            row = await pod.store.get_turn(omitted["turn_id"])
            assert row["thought_level"] is None
        # The 400 requests leave no turn rows
        _, total = await pod.store.list_turns(created["session_id"], 50, 0)
        assert total == 1


@pytest.mark.asyncio
async def test_create_session_empty_title_boundary(podium_config) -> None:
    """Title empty-text boundary: a first prompt block that is pure resource_link -> empty title (NOT NULL DEFAULT '')."""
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
    """List paging ({items,total}); detail includes active_turn (null when idle / snapshot when busy)."""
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
            assert body["items"][0]["session_id"] == sid_b  # reverse insertion order
            async with session.get(f"{pod.base_url}/api/sessions/{sid_a}") as resp:
                assert resp.status == 200
                detail = await resp.json()
                assert detail["session_id"] == sid_a
                assert detail["active_turn"] is None  # idle
            # With an active turn: the detail shows the snapshot
            ctx = await pod.turn_manager.open_turn(
                session_id=sid_a,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "hi"}],
            )
            async with session.get(f"{pod.base_url}/api/sessions/{sid_a}") as resp:
                detail = await resp.json()
                assert detail["active_turn"]["turn_id"] == ctx.turn_id
            # Missing -> 404
            async with session.get(f"{pod.base_url}/api/sessions/cs_ghost") as resp:
                assert resp.status == 404


@pytest.mark.asyncio
async def test_last_turn_created_at_on_list_and_detail(podium_config) -> None:
    """last_turn_created_at：无 turn 为 null；建 turn 后 = 该 turn 的发布时刻；turn 到终态
    不刷新、重命名不刷新，只有新 turn 发布才刷新（列表 / 详情 / 重命名响应同口径）。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        async with aiohttp.ClientSession() as session:
            # 尚无 turn：列表项与详情都是 null
            async with session.get(f"{pod.base_url}/api/sessions") as resp:
                items = (await resp.json())["items"]
                assert items[0]["session_id"] == sid
                assert items[0]["last_turn_created_at"] is None
            async with session.get(f"{pod.base_url}/api/sessions/{sid}") as resp:
                assert (await resp.json())["last_turn_created_at"] is None
            # 建 turn：字段 = 该 turn 行的 created_at（发布即写定）
            ctx = await pod.turn_manager.publish_turn(
                session_id=sid,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "第一条"}],
            )
            first_row = await wait_turn_terminal(pod.store, ctx.turn_id)
            first_created_at = first_row["created_at"]
            async with session.get(f"{pod.base_url}/api/sessions") as resp:
                items = (await resp.json())["items"]
                assert items[0]["last_turn_created_at"] == first_created_at
            async with session.get(f"{pod.base_url}/api/sessions/{sid}") as resp:
                detail = await resp.json()
                assert detail["last_turn_created_at"] == first_created_at
                # 终态写入只改 updated_at / finished_at，不动本字段（与 updated_at 两种读法）
                assert detail["updated_at"] >= first_created_at
            # 重命名不刷新（与 updated_at 口径一致）
            async with session.patch(
                f"{pod.base_url}/api/sessions/{sid}", json={"title": "改名"}
            ) as resp:
                assert resp.status == 200
                assert (await resp.json())["last_turn_created_at"] == first_created_at
            # 新 turn 发布才刷新：值换成最新一条 turn 的 created_at
            ctx2 = await pod.turn_manager.publish_turn(
                session_id=sid,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "第二条"}],
            )
            second_row = await wait_turn_terminal(pod.store, ctx2.turn_id)
            assert second_row["created_at"] > first_created_at
            async with session.get(f"{pod.base_url}/api/sessions/{sid}") as resp:
                assert (await resp.json())["last_turn_created_at"] == second_row["created_at"]


@pytest.mark.asyncio
async def test_list_sessions_search_q(podium_config) -> None:
    """?q= searches the whole table by title / session_id substring (ASCII case-insensitive), not just the current page."""
    async with running_podium(fake_config(podium_config)) as pod:
        # 会话标题各不相同；列表页 limit=2 时“容器技术”那条根本不在第一页——
        # 搜索必须全表过滤才能命中它（这是 ?q= 的存在理由）
        await pod.store.insert_session(
            session_id="cs_aaa_gif_history",
            title="GIF 图像格式历史",
            created_at="2026-11-03T10:00:00.000Z",
        )
        await pod.store.insert_session(
            session_id="cs_bbb_container",
            title="容器技术演进史",
            created_at="2026-11-03T11:00:00.000Z",
        )
        await pod.store.insert_session(
            session_id="cs_ccc_jpeg",
            title="JPEG 图像格式历史",
            created_at="2026-11-03T12:00:00.000Z",
        )
        async with aiohttp.ClientSession() as session:
            # 标题子串（中文，精确子串）+ 全表过滤：limit=2 仍能命中第 3 条插入的“容器”
            async with session.get(f"{pod.base_url}/api/sessions?q=容器&limit=2") as resp:
                assert resp.status == 200
                body = await resp.json()
                assert body["total"] == 1
                assert [item["session_id"] for item in body["items"]] == ["cs_bbb_container"]
            # session_id 子串 + ASCII 大小写不敏感
            async with session.get(f"{pod.base_url}/api/sessions?q=CS_AAA") as resp:
                body = await resp.json()
                assert body["total"] == 1
                assert body["items"][0]["session_id"] == "cs_aaa_gif_history"
            # 多条命中：total = 命中数，顺序仍为插入倒序
            async with session.get(f"{pod.base_url}/api/sessions?q=图像格式") as resp:
                body = await resp.json()
                assert body["total"] == 2
                assert [item["session_id"] for item in body["items"]] == [
                    "cs_ccc_jpeg",
                    "cs_aaa_gif_history",
                ]
            # 无命中 → 空列表 + total 0
            async with session.get(f"{pod.base_url}/api/sessions?q=不存在的话题") as resp:
                body = await resp.json()
                assert body == {"items": [], "total": 0}
            # 用户输入里的 LIKE 通配符按字面量处理（"100%" 不变成任意匹配）
            async with session.get(
                f"{pod.base_url}/api/sessions", params={"q": "100%", "limit": 10}
            ) as resp:
                body = await resp.json()
                assert body == {"items": [], "total": 0}
            # 纯空白 = 不过滤（与缺省同口径）
            async with session.get(f"{pod.base_url}/api/sessions?q=%20%20") as resp:
                body = await resp.json()
                assert body["total"] == 3


@pytest.mark.asyncio
async def test_delete_session_cascade(podium_config) -> None:
    """Delete: 204 with cascade cleanup when idle; 404 when missing; appending after deletion -> 404."""
    from conftest import wait_turn_terminal

    async with running_podium(fake_config(podium_config)) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        # Build the full set of related data: turn (terminal) / messages / tool calls / events / binding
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
            # Missing -> 404
            async with session.delete(f"{pod.base_url}/api/sessions/{session_id}") as resp:
                assert resp.status == 404
            # Appending to the deleted session_id -> 404
            async with session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns",
                json={"text": "hi"},
            ) as resp:
                assert resp.status == 404
        # Cascade cleanup: sessions / turns / messages / events / bindings all gone without a trace
        assert await pod.store.get_session(session_id) is None
        assert await pod.store.get_turn(ctx.turn_id) is None
        assert (await pod.store.list_messages_by_turn(ctx.turn_id, 50, 0))[0] == []
        assert await pod.store.get_events(ctx.turn_id) == []
        assert await pod.store.get_binding(session_id, "fake") is None


@pytest.mark.asyncio
async def test_delete_session_with_active_turn_409(podium_config) -> None:
    """With an active turn -> 409 session_busy (cancel first, then delete); deletable after cancellation."""
    import signal  # noqa: F401 - the fake baton needs to respond to SIGTERM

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
            # Cancel (SIGTERM fallback) -> terminal -> deletable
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
    """Concurrent delete / append (D13): strictly serialized — either the delete finishes
    first (POST 404) or the append finishes first (DELETE 409); no orphan turns or
    partial table leftovers."""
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
            # Legal combinations: delete first (204 + 404) or append first (202 + 409)
            assert (delete_status, append_status) in ((204, 404), (409, 202))
            if delete_status == 204:
                # Delete finished first: no orphans (no turn / message leftovers)
                assert await pod.store.get_turn(turn_id) is None
                assert (await pod.store.list_messages_by_turn(turn_id, 50, 0))[0] == []
            else:
                # Append finished first: the active turn exists intact, the delete was blocked by 409
                row = await pod.store.get_turn(turn_id)
                assert row is not None and row["session_id"] == session_id
                assert pod.turn_manager.active_turn_by_id(turn_id) is not None
    finally:
        os.environ.pop("FAKE_SLEEP", None)


@pytest.mark.asyncio
async def test_rename_session_ok(podium_config) -> None:
    """Rename: 200 returns the detail-shaped object (including active_turn / queued_count); the title
    is stored whitespace-trimmed; updated_at is not refreshed (by definition: the most recent task
    activity time; a rename is not task activity); detail / listing consistent."""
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
            # Detail consistent
            async with session.get(f"{pod.base_url}/api/sessions/{sid}") as resp:
                assert resp.status == 200
                detail = await resp.json()
            assert detail["title"] == "季度总结整理"
            assert detail["updated_at"] == before["updated_at"]
            assert detail["active_turn"] is None
            assert detail["queued_count"] == 0
            # Listing consistent
            async with session.get(f"{pod.base_url}/api/sessions") as resp:
                assert resp.status == 200
                listed = await resp.json()
            item = next(i for i in listed["items"] if i["session_id"] == sid)
            assert item["title"] == "季度总结整理"
            assert item["updated_at"] == before["updated_at"]


@pytest.mark.asyncio
async def test_rename_session_validation_400(podium_config) -> None:
    """Rename 400 matrix: title missing / non-string / empty after trimming / too long (>100); non-JSON body."""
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
        # All failures: the title was not changed
        assert (await pod.store.get_session(sid))["title"] == original


@pytest.mark.asyncio
async def test_rename_session_not_found_404(podium_config) -> None:
    """Rename with a missing session -> 404 not_found; existing sessions are unaffected."""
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
    """A session created via the API (title derived from the first 50 characters of the first prompt) keeps its
    derivation rule unaffected after a rename; the rename overrides the derived title."""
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


# ---- 会话列表变更通知帧（api.md §7 服务器作用域）----


@pytest.mark.asyncio
async def test_create_session_broadcasts_sessions_changed(podium_config) -> None:
    """POST /api/sessions 成功 -> server 订阅者收到 sessions_changed(created) 帧，session_id 对得上。"""
    from conftest import open_server_scope_ws, recv_ws_frame

    async with running_podium(fake_config(podium_config)) as pod:
        ws, ws_session = await open_server_scope_ws(pod)
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.post(f"{pod.base_url}/api/sessions", json=create_body()) as resp,
            ):
                assert resp.status == 202
                created = await resp.json()
            frame = await recv_ws_frame(ws)
            assert frame == {
                "frame": "sessions_changed",
                "action": "created",
                "session_id": created["session_id"],
            }
        finally:
            await ws.close()
            await ws_session.close()


@pytest.mark.asyncio
async def test_delete_session_broadcasts_deleted_and_opened_removed(podium_config) -> None:
    """DELETE 成功 -> sessions_changed(deleted)；会话在已打开清单中时追加 opened_sessions_changed(removed)。"""
    from conftest import open_server_scope_ws, recv_ws_frame

    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        # sid_a 登记进清单（应多收到一条 removed）；sid 未登记（只有 deleted）
        sid_a = await make_session(pod.store)
        async with (
            aiohttp.ClientSession() as http,
            http.post(f"{pod.base_url}/api/opened-sessions", json={"session_id": sid_a}) as resp,
        ):
            assert resp.status == 200
        ws, ws_session = await open_server_scope_ws(pod)
        try:
            async with aiohttp.ClientSession() as session:
                async with session.delete(f"{pod.base_url}/api/sessions/{sid_a}") as resp:
                    assert resp.status == 204
                async with session.delete(f"{pod.base_url}/api/sessions/{sid}") as resp:
                    assert resp.status == 204
            frame = await recv_ws_frame(ws)
            assert frame == {"frame": "sessions_changed", "action": "deleted", "session_id": sid_a}
            frame = await recv_ws_frame(ws)
            assert frame == {
                "frame": "opened_sessions_changed",
                "action": "removed",
                "session_id": sid_a,
            }
            frame = await recv_ws_frame(ws)
            assert frame == {"frame": "sessions_changed", "action": "deleted", "session_id": sid}
            with pytest.raises(asyncio.TimeoutError):
                await recv_ws_frame(ws, timeout=0.5)
        finally:
            await ws.close()
            await ws_session.close()


@pytest.mark.asyncio
async def test_rename_session_broadcasts_session_title_user(podium_config) -> None:
    """PATCH 改名成功 -> session_title 帧且 source="user"；标题值未变（含只差首尾空白）不发帧。"""
    from conftest import open_server_scope_ws, recv_ws_frame

    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        ws, ws_session = await open_server_scope_ws(pod)
        try:
            async with aiohttp.ClientSession() as session:
                async with session.patch(
                    f"{pod.base_url}/api/sessions/{sid}", json={"title": "  新名字  "}
                ) as resp:
                    assert resp.status == 200
                frame = await recv_ws_frame(ws)
                assert frame == {
                    "frame": "session_title",
                    "session_id": sid,
                    "title": "新名字",
                    "source": "user",
                }
                # 标题值未变（去首尾空白后相同）-> 不发帧
                async with session.patch(
                    f"{pod.base_url}/api/sessions/{sid}", json={"title": "新名字"}
                ) as resp:
                    assert resp.status == 200
                with pytest.raises(asyncio.TimeoutError):
                    await recv_ws_frame(ws, timeout=0.5)
        finally:
            await ws.close()
            await ws_session.close()


@pytest.mark.asyncio
async def test_session_scope_subscriber_receives_no_server_frames(podium_config) -> None:
    """旧版客户端（只订阅 session 作用域）收不到服务器作用域帧（向后兼容）。"""
    from conftest import recv_ws_frame

    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        session = aiohttp.ClientSession()
        ws = await session.ws_connect(f"ws://127.0.0.1:{pod.port}/ws/client")
        try:
            await asyncio.wait_for(ws.receive(), timeout=5)  # hello
            await ws.send_str(json.dumps({"frame": "subscribe", "session_id": sid}))
            ack = await asyncio.wait_for(ws.receive(), timeout=5)
            assert json.loads(ack.data)["scope"] == {"session_id": sid}
            # 删除该会话：帧是服务器作用域，会话订阅者收不到
            async with (
                aiohttp.ClientSession() as http,
                http.delete(f"{pod.base_url}/api/sessions/{sid}") as resp,
            ):
                assert resp.status == 204
            with pytest.raises(asyncio.TimeoutError):
                await recv_ws_frame(ws, timeout=0.5)
        finally:
            await ws.close()
            await session.close()

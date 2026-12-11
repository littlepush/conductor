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
import sqlite3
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
    body = {"provider": "opencode", "workdir": WORKDIR, "text": "linden wave glade reed step"}
    body.update(overrides)
    return body


@pytest.mark.asyncio
async def test_create_session_with_first_turn(podium_config) -> None:
    """Create: 202 with both session_id and turn_id; defaults come from the first turn; title truncated to 50 characters."""
    from conftest import wait_turn_terminal

    async with running_podium(fake_config(podium_config)) as pod:
        long_text = "grove birch gold moss is one willow violet dune olive use empty cell ridge mist elm reed open of timeout long meadow dawn pine pond shore linden lake coral use frost sand spring mist meadow rose dune ridge ridge sage teal ash grove lake ridge stone fog ridge fern fog dune moon ridge sun ridge vale fir cedar of text this"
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
    """A first-turn failure removes the empty session and opened-session record."""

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
        assert await pod.store.list_opened_sessions() == []


@pytest.mark.asyncio
async def test_create_session_keeps_records_when_publish_fails_after_turn_insert(
    podium_config, monkeypatch
) -> None:
    """A publication failure after inserting the turn keeps both creation records."""
    saved_ctx = None

    async with running_podium(fake_config(podium_config)) as pod:

        async def save_turn_then_fail(**kwargs: object) -> None:
            nonlocal saved_ctx
            saved_ctx = await pod.turn_manager.open_turn(
                **kwargs,
                single_identity=f"__single__:{kwargs['provider']}",
            )
            raise RuntimeError("test failure after turn insert")

        monkeypatch.setattr(pod.turn_manager, "publish_turn", save_turn_then_fail)
        async with (
            aiohttp.ClientSession() as session,
            session.post(f"{pod.base_url}/api/sessions", json=create_body()) as resp,
        ):
            assert resp.status == 500

        assert saved_ctx is not None
        session_row = await pod.store.get_session(saved_ctx.session_id)
        assert session_row is not None
        assert await pod.store.get_opened_session(saved_ctx.session_id) is not None
        turn_row = await pod.store.get_turn(saved_ctx.turn_id)
        assert turn_row is not None

        await pod.turn_manager.cancel_unstarted_turn(saved_ctx)


@pytest.mark.asyncio
async def test_create_session_write_failure_does_not_publish_first_turn(
    podium_config, monkeypatch
) -> None:
    """A failed initial database write must not dispatch the first turn."""
    publish_called = False

    async def fail_initial_write(**_kwargs: object) -> None:
        raise RuntimeError("test initial write failure")

    async def record_publish(**_kwargs: object) -> None:
        nonlocal publish_called
        publish_called = True

    async with running_podium(fake_config(podium_config)) as pod:
        monkeypatch.setattr(
            pod.store,
            "insert_session_and_opened_registration",
            fail_initial_write,
        )
        monkeypatch.setattr(pod.turn_manager, "publish_turn", record_publish)
        async with (
            aiohttp.ClientSession() as session,
            session.post(f"{pod.base_url}/api/sessions", json=create_body()) as resp,
        ):
            assert resp.status == 500
        assert publish_called is False
        rows, total = await pod.store.list_sessions(50, 0)
        assert rows == []
        assert total == 0
        assert await pod.store.list_opened_sessions() == []


@pytest.mark.asyncio
async def test_session_and_opened_registration_writes_are_atomic(podium_config) -> None:
    """An opened-session insert failure rolls back the new session row."""
    session_id = "cs_atomic_registration"
    original_opened_at = "2026-12-11T00:00:00.000Z"

    async with running_podium(fake_config(podium_config)) as pod:
        await pod.store._conn.execute(  # noqa: SLF001 - create a conflicting record
            "INSERT INTO opened_sessions(session_id, opened_at) VALUES (?, ?)",
            (session_id, original_opened_at),
        )
        await pod.store._conn.commit()  # noqa: SLF001

        with pytest.raises(sqlite3.IntegrityError):
            await pod.store.insert_session_and_opened_registration(
                session_id=session_id,
                created_at="2026-12-11T00:00:01.000Z",
                opened_at="2026-12-11T00:00:01.000Z",
            )

        assert await pod.store.get_session(session_id) is None
        assert await pod.store.get_opened_session(session_id) == {
            "session_id": session_id,
            "opened_at": original_opened_at,
        }


@pytest.mark.asyncio
async def test_create_session_workdir_tilde_expanded(podium_config, tmp_path, monkeypatch) -> None:
    """Test that create session workdir tilde expanded."""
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
    """Test that last turn created at on list and detail."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{pod.base_url}/api/sessions") as resp:
                items = (await resp.json())["items"]
                assert items[0]["session_id"] == sid
                assert items[0]["last_turn_created_at"] is None
            async with session.get(f"{pod.base_url}/api/sessions/{sid}") as resp:
                assert (await resp.json())["last_turn_created_at"] is None

            ctx = await pod.turn_manager.publish_turn(
                session_id=sid,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "gold leaf dawn snow"}],
            )
            first_row = await wait_turn_terminal(pod.store, ctx.turn_id)
            first_created_at = first_row["created_at"]
            async with session.get(f"{pod.base_url}/api/sessions") as resp:
                items = (await resp.json())["items"]
                assert items[0]["last_turn_created_at"] == first_created_at
            async with session.get(f"{pod.base_url}/api/sessions/{sid}") as resp:
                detail = await resp.json()
                assert detail["last_turn_created_at"] == first_created_at

                assert detail["updated_at"] >= first_created_at

            async with session.patch(
                f"{pod.base_url}/api/sessions/{sid}", json={"title": "rename"}
            ) as resp:
                assert resp.status == 200
                assert (await resp.json())["last_turn_created_at"] == first_created_at

            ctx2 = await pod.turn_manager.publish_turn(
                session_id=sid,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "shore violet willow hill"}],
            )
            second_row = await wait_turn_terminal(pod.store, ctx2.turn_id)
            assert second_row["created_at"] > first_created_at
            async with session.get(f"{pod.base_url}/api/sessions/{sid}") as resp:
                assert (await resp.json())["last_turn_created_at"] == second_row["created_at"]


@pytest.mark.asyncio
async def test_list_sessions_search_q(podium_config) -> None:
    """?q= searches the whole table by title / session_id substring (ASCII case-insensitive), not just the current page."""
    async with running_podium(fake_config(podium_config)) as pod:
        await pod.store.insert_session(
            session_id="cs_aaa_gif_history",
            title="GIF format history",
            created_at="2026-11-03T10:00:00.000Z",
        )
        await pod.store.insert_session(
            session_id="cs_bbb_container",
            title="Container technology history",
            created_at="2026-11-03T11:00:00.000Z",
        )
        await pod.store.insert_session(
            session_id="cs_ccc_jpeg",
            title="JPEG format history",
            created_at="2026-11-03T12:00:00.000Z",
        )
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{pod.base_url}/api/sessions?q=technology&limit=2") as resp:
                assert resp.status == 200
                body = await resp.json()
                assert body["total"] == 1
                assert [item["session_id"] for item in body["items"]] == ["cs_bbb_container"]

            async with session.get(f"{pod.base_url}/api/sessions?q=CS_AAA") as resp:
                body = await resp.json()
                assert body["total"] == 1
                assert body["items"][0]["session_id"] == "cs_aaa_gif_history"

            async with session.get(f"{pod.base_url}/api/sessions?q=format") as resp:
                body = await resp.json()
                assert body["total"] == 2
                assert [item["session_id"] for item in body["items"]] == [
                    "cs_ccc_jpeg",
                    "cs_aaa_gif_history",
                ]

            async with session.get(f"{pod.base_url}/api/sessions?q=missing title") as resp:
                body = await resp.json()
                assert body == {"items": [], "total": 0}

            async with session.get(
                f"{pod.base_url}/api/sessions", params={"q": "100%", "limit": 10}
            ) as resp:
                body = await resp.json()
                assert body == {"items": [], "total": 0}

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
                f"{pod.base_url}/api/sessions/{sid}",
                json={"title": "  prepare the quarterly summary  "},
            ) as resp:
                assert resp.status == 200
                body = await resp.json()
            assert body["session_id"] == sid
            assert body["title"] == "prepare the quarterly summary"
            assert body["updated_at"] == before["updated_at"]
            assert body["active_turn"] is None
            assert body["queued_count"] == 0
            # Detail consistent
            async with session.get(f"{pod.base_url}/api/sessions/{sid}") as resp:
                assert resp.status == 200
                detail = await resp.json()
            assert detail["title"] == "prepare the quarterly summary"
            assert detail["updated_at"] == before["updated_at"]
            assert detail["active_turn"] is None
            assert detail["queued_count"] == 0
            # Listing consistent
            async with session.get(f"{pod.base_url}/api/sessions") as resp:
                assert resp.status == 200
                listed = await resp.json()
            item = next(i for i in listed["items"] if i["session_id"] == sid)
            assert item["title"] == "prepare the quarterly summary"
            assert item["updated_at"] == before["updated_at"]


@pytest.mark.asyncio
async def test_rename_session_validation_400(podium_config) -> None:
    """Rename 400 matrix: title missing / non-string / empty after trimming / too long (>100); non-JSON body."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        original = (await pod.store.get_session(sid))["title"]
        long_title = "long" * 101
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
        assert (await pod.store.get_session(sid))["title"] == "test session"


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
            assert (await pod.store.get_session(sid))["title"] == "linden wave glade reed step"
            async with session.patch(
                f"{pod.base_url}/api/sessions/{sid}",
                json={"title": "rename after of session"},
            ) as resp:
                assert resp.status == 200
                assert (await resp.json())["title"] == "rename after of session"
        assert (await pod.store.get_session(sid))["title"] == "rename after of session"


@pytest.mark.asyncio
async def test_create_session_broadcasts_sessions_changed(podium_config) -> None:
    """Test that create session broadcasts sessions changed."""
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
async def test_create_session_registers_opened_session_and_broadcasts_registration(
    podium_config,
) -> None:
    """Creation adds one opened-session record and sends its registration frame."""
    from conftest import open_server_scope_ws, recv_ws_frame

    async with running_podium(fake_config(podium_config)) as pod:
        ws, ws_session = await open_server_scope_ws(pod)
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(f"{pod.base_url}/api/sessions", json=create_body()) as resp:
                    assert resp.status == 202
                    created = await resp.json()
                created_frame = await recv_ws_frame(ws)
                assert created_frame == {
                    "frame": "sessions_changed",
                    "action": "created",
                    "session_id": created["session_id"],
                }
                registered_frame = await recv_ws_frame(ws)
                assert registered_frame == {
                    "frame": "opened_sessions_changed",
                    "action": "registered",
                    "session_id": created["session_id"],
                    "opened_at": registered_frame["opened_at"],
                }

                async with session.get(
                    f"{pod.base_url}/api/opened-sessions?include=session"
                ) as resp:
                    assert resp.status == 200
                    opened = await resp.json()
                assert opened["total"] == 1
                assert opened["items"][0]["session_id"] == created["session_id"]
                assert opened["items"][0]["opened_at"] == registered_frame["opened_at"]
                assert opened["items"][0]["session"]["session_id"] == created["session_id"]

                async with session.post(
                    f"{pod.base_url}/api/opened-sessions",
                    json={"session_id": created["session_id"]},
                ) as resp:
                    assert resp.status == 200
                    registered_again = await resp.json()
                assert registered_again["opened_at"] == registered_frame["opened_at"]
                with pytest.raises(asyncio.TimeoutError):
                    await recv_ws_frame(ws, timeout=0.5)

                assert await pod.store.delete_session_if_empty(created["session_id"]) is False
                assert await pod.store.get_session(created["session_id"]) is not None
                assert await pod.store.get_opened_session(created["session_id"]) is not None
        finally:
            await ws.close()
            await ws_session.close()


@pytest.mark.asyncio
async def test_delete_session_broadcasts_deleted_and_opened_removed(podium_config) -> None:
    """Test that delete session broadcasts deleted and opened removed."""
    from conftest import open_server_scope_ws, recv_ws_frame

    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)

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
    """Test that rename session broadcasts session title user."""
    from conftest import open_server_scope_ws, recv_ws_frame

    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        ws, ws_session = await open_server_scope_ws(pod)
        try:
            async with aiohttp.ClientSession() as session:
                async with session.patch(
                    f"{pod.base_url}/api/sessions/{sid}", json={"title": "  new name  "}
                ) as resp:
                    assert resp.status == 200
                frame = await recv_ws_frame(ws)
                assert frame == {
                    "frame": "session_title",
                    "session_id": sid,
                    "title": "new name",
                    "source": "user",
                }

                async with session.patch(
                    f"{pod.base_url}/api/sessions/{sid}", json={"title": "new name"}
                ) as resp:
                    assert resp.status == 200
                with pytest.raises(asyncio.TimeoutError):
                    await recv_ws_frame(ws, timeout=0.5)
        finally:
            await ws.close()
            await ws_session.close()


@pytest.mark.asyncio
async def test_session_scope_subscriber_receives_no_server_frames(podium_config) -> None:
    """Test that session scope subscriber receives no server frames."""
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

"""Test prompt summary module."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from podium.db import Database
from podium.ids import new_session_id, new_turn_id
from podium.serializers import turn_to_api
from podium.store import Store

PROMPT_BLOCKS = [
    {"type": "text", "text": "Update the README with the new installation steps."},
    {"type": "text", "text": "Keep the existing examples."},
]


async def _make_store(tmp_path: Path) -> tuple[Database, Store, str]:
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_id = new_session_id()
    await store.insert_session(session_id=session_id, created_at="t0")
    return db, store, session_id


@pytest.mark.asyncio
async def test_insert_turn_writes_prompt_summary(tmp_path: Path) -> None:
    """Test that insert turn writes prompt summary."""
    db, store, session_id = await _make_store(tmp_path)
    try:
        turn_id = new_turn_id()
        await store.insert_turn(
            turn_id=turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/w",
            prompt_blocks=PROMPT_BLOCKS,
            status="pending",
            created_at="t1",
        )
        row = await store.get_turn(turn_id)
        assert row is not None

        assert row["prompt_summary"] == "Update the README with the new installation steps."
        api = turn_to_api(row)
        assert api["prompt_summary"] == "Update the README with the new installation steps."
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_turn_to_api_derives_summary_for_legacy_null_row(tmp_path: Path) -> None:
    """Test that turn to api derives summary for legacy null row."""
    db, store, session_id = await _make_store(tmp_path)
    try:
        turn_id = new_turn_id()
        await store.insert_turn(
            turn_id=turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/w",
            prompt_blocks=PROMPT_BLOCKS,
            status="pending",
            created_at="t1",
        )

        await store._conn.execute(
            "UPDATE turns SET prompt_summary = NULL WHERE turn_id = ?",
            (turn_id,),
        )
        await store._conn.commit()
        row = await store.get_turn(turn_id)
        assert row is not None
        assert row["prompt_summary"] is None
        api = turn_to_api(row)
        assert api["prompt_summary"] == "Update the README with the new installation steps."

        await store._conn.execute(  # noqa: SLF001
            "UPDATE turns SET prompt_json = ? WHERE turn_id = ?",
            (
                json.dumps([{"type": "resource_link", "uri": "file:///a.png", "name": "a.png"}]),
                turn_id,
            ),
        )
        await store._conn.commit()
        row = await store.get_turn(turn_id)
        assert turn_to_api(row)["prompt_summary"] is None
    finally:
        await db.close()

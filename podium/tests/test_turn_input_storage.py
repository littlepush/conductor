"""Storage tests for current turn input and the original requirement."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from podium.conductor.input_protocol import ORIGINAL_REQUIREMENT_ARTIFACT
from podium.db import Database
from podium.store import Store


@pytest.mark.asyncio
async def test_turn_writes_original_requirement_and_startup_paths(tmp_path: Path) -> None:
    db = Database(tmp_path / "turn-input.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection, db.txn_connection)
    await store.insert_session(session_id="cs_input", created_at="t0")

    original_blocks = [
        {"type": "text", "text": "Build the requested page."},
        {"type": "resource_link", "uri": "file:///example.png", "name": "example.png"},
    ]
    await store.insert_turn(
        turn_id="tn_original",
        session_id="cs_input",
        provider="fake",
        agent=None,
        workdir="/work",
        prompt_blocks=original_blocks,
        status="pending",
        created_at="t1",
        mode="orchestrated",
        template_name="develop",
        template_json="{}",
        input_source="user",
        original_requirement_turn_id="tn_original",
        startup_paths=[["entry"], ["parallel_start"]],
    )

    row = await store.get_turn("tn_original")
    assert row is not None
    assert json.loads(row["prompt_json"]) == original_blocks
    assert row["input_source"] == "user"
    assert row["original_requirement_turn_id"] == "tn_original"

    artifact = await store.get_artifact("tn_original", ORIGINAL_REQUIREMENT_ARTIFACT)
    assert artifact is not None
    assert artifact["job_id"] is None
    assert artifact["source_turn_id"] == "tn_original"
    assert artifact["content"] == "Build the requested page."
    assert artifact["consume"] == "always"
    assert artifact["update_mode"] == "overwrite"

    paths = await store.list_turn_startup_paths("tn_original")
    assert [json.loads(item["path_json"]) for item in paths] == [
        ["entry"],
        ["parallel_start"],
    ]
    assert [item["input_activation_id"] for item in paths] == [None, None]
    first_activation_id = await store.create_startup_job_activation(
        turn_id="tn_original",
        seq=1,
        wave_seq=0,
        target_step_id="first_agent",
        created_at="t1",
    )
    other_activation_id = await store.create_startup_job_activation(
        turn_id="tn_original",
        seq=2,
        wave_seq=0,
        target_step_id="other_agent",
        created_at="t1",
    )
    assert await store.set_startup_input_activation(
        turn_id="tn_original",
        path_index=0,
        path=["entry", "first_agent"],
        activation_id=first_activation_id,
    )
    assert await store.set_startup_input_activation(
        turn_id="tn_original",
        path_index=0,
        path=["entry", "first_agent"],
        activation_id=first_activation_id,
    )
    assert not await store.set_startup_input_activation(
        turn_id="tn_original",
        path_index=0,
        path=["entry", "other_agent"],
        activation_id=other_activation_id,
    )
    paths = await store.list_turn_startup_paths("tn_original")
    assert json.loads(paths[0]["path_json"]) == ["entry", "first_agent"]
    assert paths[0]["input_activation_id"] == first_activation_id

    await store.insert_turn(
        turn_id="tn_restart",
        session_id="cs_input",
        provider="fake",
        agent=None,
        workdir="/work",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        status="pending",
        created_at="t2",
        mode="orchestrated",
        template_name="develop",
        template_json="{}",
        input_source="system",
        original_requirement_turn_id="tn_original",
        startup_paths=[["entry"]],
    )
    restart = await store.get_turn("tn_restart")
    assert restart is not None
    assert restart["input_source"] == "system"
    assert restart["original_requirement_turn_id"] == "tn_original"
    restarted_artifact = await store.get_artifact("tn_restart", ORIGINAL_REQUIREMENT_ARTIFACT)
    assert restarted_artifact is not None
    assert restarted_artifact["content"] == "Build the requested page."
    assert restarted_artifact["source_turn_id"] == "tn_original"
    await db.close()


@pytest.mark.asyncio
async def test_turn_input_write_rejects_unknown_source_and_protects_builtin_artifact(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "turn-input-validation.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection, db.txn_connection)
    await store.insert_session(session_id="cs_input", created_at="t0")

    with pytest.raises(ValueError, match="turn input source"):
        await store.insert_turn(
            turn_id="tn_invalid",
            session_id="cs_input",
            provider="fake",
            agent=None,
            workdir="/work",
            prompt_blocks=[],
            status="pending",
            created_at="t1",
            input_source="automatic",
        )

    await store.insert_turn(
        turn_id="tn_builtin",
        session_id="cs_input",
        provider="fake",
        agent=None,
        workdir="/work",
        prompt_blocks=[{"type": "text", "text": "Original task"}],
        status="pending",
        created_at="t1",
        input_source="user",
        original_requirement_turn_id="tn_builtin",
    )

    with pytest.raises(ValueError, match="managed by the system"):
        await store.upsert_artifact(
            turn_id="tn_builtin",
            session_id="cs_input",
            name=ORIGINAL_REQUIREMENT_ARTIFACT,
            job_id="jb_user",
            formatted=False,
            format_json=None,
            update_mode="overwrite",
            content="replacement",
            created_at="t1",
        )

    await store.insert_turn(
        turn_id="tn_legacy_name",
        session_id="cs_input",
        provider="fake",
        agent=None,
        workdir="/work",
        prompt_blocks=[{"type": "text", "text": "New task"}],
        status="pending",
        created_at="t2",
        input_source="user",
        original_requirement_turn_id="tn_legacy_name",
        create_original_requirement_artifact=False,
    )
    await store.upsert_artifact(
        turn_id="tn_legacy_name",
        session_id="cs_input",
        name=ORIGINAL_REQUIREMENT_ARTIFACT,
        job_id="jb_legacy",
        formatted=False,
        format_json=None,
        update_mode="overwrite",
        content="Legacy template value",
        created_at="t2",
    )
    legacy_artifact = await store.get_artifact("tn_legacy_name", ORIGINAL_REQUIREMENT_ARTIFACT)
    assert legacy_artifact is not None
    assert legacy_artifact["job_id"] == "jb_legacy"
    assert legacy_artifact["source_turn_id"] is None
    await db.close()

"""The two wait kinds (wait_kind) and their recovery rules (WBS P3; design doc §4.4).

Covers:
- restart recovery splits by wait_kind — declared stays waiting (there is no process, so it can
  survive a restart), agent_question becomes incomplete (there is a process, which necessarily dies on restart);
- the parsing mapping at the serialization layer — waiting_request_json in the database is exposed
  externally as the waiting_request object (question text and options).
"""

from __future__ import annotations

import json

import pytest

from conftest import make_session, running_podium
from podium.conductor.human_request import (
    WAIT_KIND_AGENT_QUESTION,
    WAIT_KIND_DECLARED,
    waiting_request_payload,
)
from podium.ids import new_job_id, new_turn_id, now_ts
from podium.serializers import job_to_api


async def _insert_waiting_job(store, session_id: str, wait_kind: str) -> tuple[str, str]:
    """Create a waiting job (and its turn); returns (turn_id, job_id)."""
    turn_id = new_turn_id()
    job_id = new_job_id()
    now = now_ts()
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        thought_level=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        status="running",
        created_at=now,
    )
    payload = waiting_request_payload(
        request_id="hr_1",
        kind="question",
        title="please confirm database type",
        description="PostgreSQL or MySQL",
        options=["PostgreSQL", "MySQL"],
    )
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id="ask",
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation="ask",
        prompt_json="[]",
        status="waiting_human",
        created_at=now,
        wait_kind=wait_kind,
    )
    await store.update_job(job_id, waiting_request_json=json.dumps(payload, ensure_ascii=False))
    return turn_id, job_id


@pytest.mark.asyncio
async def test_restart_recovery_splits_by_wait_kind(podium_config) -> None:
    """Restart recovery splits by wait_kind: declared stays waiting; agent_question becomes
    incomplete (there is a process, which necessarily dies on restart)."""
    async with running_podium(podium_config) as pod:
        store = pod.store
        session_id = await make_session(store)
        declared_turn, declared_job = await _insert_waiting_job(
            store, session_id, WAIT_KIND_DECLARED
        )
        question_turn, question_job = await _insert_waiting_job(
            store, session_id, WAIT_KIND_AGENT_QUESTION
        )
        # startup recovery (same code path as a real startup)
        await pod.turn_manager.recover_on_startup()
        # declared: the wait is kept and the turn stays running (a human can still submit)
        declared_job_row = await store.get_job(declared_job)
        assert declared_job_row["status"] == "waiting_human"
        assert declared_job_row["wait_kind"] == WAIT_KIND_DECLARED
        declared_turn_row = await store.get_turn(declared_turn)
        assert declared_turn_row["status"] == "running"
        # agent_question: becomes incomplete and the waiting info is cleared
        question_job_row = await store.get_job(question_job)
        assert question_job_row["status"] == "incomplete"
        assert question_job_row["error_code"] == "server_restarted"
        assert question_job_row["wait_kind"] is None
        assert question_job_row["waiting_request_json"] is None
        question_turn_row = await store.get_turn(question_turn)
        assert question_turn_row["status"] == "incomplete"


@pytest.mark.asyncio
async def test_legacy_waiting_job_without_wait_kind_keeps_waiting(podium_config) -> None:
    """A legacy waiting job without wait_kind (NULL) is treated as declared and keeps waiting."""
    async with running_podium(podium_config) as pod:
        store = pod.store
        session_id = await make_session(store)
        turn_id, job_id = await _insert_waiting_job(store, session_id, WAIT_KIND_DECLARED)
        await store.update_job(job_id, wait_kind=None)
        await pod.turn_manager.recover_on_startup()
        job_row = await store.get_job(job_id)
        assert job_row["status"] == "waiting_human"
        turn_row = await store.get_turn(turn_id)
        assert turn_row["status"] == "running"


@pytest.mark.asyncio
async def test_job_to_api_maps_waiting_request(podium_config) -> None:
    """The parsing mapping at the serialization layer: waiting_request_json in the database is exposed
    externally as the waiting_request object (request_id / kind / title / description / options)."""
    async with running_podium(podium_config) as pod:
        store = pod.store
        session_id = await make_session(store)
        _, job_id = await _insert_waiting_job(store, session_id, WAIT_KIND_AGENT_QUESTION)
        row = await store.get_job(job_id)
        api = job_to_api(row)
        # externally an object, not a JSON text; request_id rides along so the
        # client can bind the wait to its human_request record (Issue #226)
        assert api["waiting_request"] == {
            "request_id": "hr_1",
            "kind": "question",
            "title": "please confirm database type",
            "description": "PostgreSQL or MySQL",
            "options": ["PostgreSQL", "MySQL"],
        }
        assert "waiting_request_json" not in api
        assert api["wait_kind"] == WAIT_KIND_AGENT_QUESTION


def test_event_questions_carries_multiselect_and_option_details() -> None:
    """Issue #102: the per-question multiSelect flag and option_details (option
    descriptions) ride along through the question filter and the external view,
    so the client can render multi-select and option descriptions; entries
    without them keep the plain three-field shape."""
    from podium.conductor.human_request import event_questions, waiting_request_view

    data = {
        "questions": [
            {
                "header": "what to change",
                "question": "what to change file?",
                "options": ["a.py", "b.py"],
                "multiSelect": True,
                "option_details": [
                    {"label": "a.py", "description": "entry point file"},
                    {"label": "b.py", "description": "hill gold sky stone"},
                ],
            },
            {
                "header": "under birch harbor birch orchid",
                "question": "teal violet wood oak under maple fog sky wave?",
                "options": ["continue", "stop"],
            },
            {"header": "glade thorn snow pond", "question": "", "options": ["x"]},
        ]
    }
    questions = event_questions(data)
    assert questions is not None
    assert questions[0]["multiSelect"] is True
    assert questions[0]["option_details"] == [
        {"label": "a.py", "description": "entry point file"},
        {"label": "b.py", "description": "hill gold sky stone"},
    ]
    assert questions[1] == {
        "header": "under birch harbor birch orchid",
        "question": "teal violet wood oak under maple fog sky wave?",
        "options": ["continue", "stop"],
    }
    assert len(questions) == 2
    # The external view keeps the same per-question keys (no internal fields)
    view = waiting_request_view(
        {
            "kind": "question",
            "title": "t",
            "description": "d",
            "options": ["a.py", "b.py", "continue", "stop"],
            **data,
        }
    )
    assert view is not None
    assert view["questions"] == questions

"""The execution-records endpoint and the execution fields of the job views (api §4.2 / §4.3).

Coverage: the paginated detail endpoint (after / limit / has_more /
next_after / revision, parameter validation, the ownership 404s), the legacy
fallback (the redacted historical agent prompt on the first page, the
withheld formatter prompt, legacy staying null for recorded jobs), and the
execution fields of the jobs list (step_type derived from the turn snapshot
for an old row, availability, summary).
"""

from __future__ import annotations

import json

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.conductor.renderer import build_prompt_display_copy
from podium.store import Store

SERVER_ADDRESS = "http://127.0.0.1:4099"


async def make_turn(store, session_id: str, *, template_json: str | None = None) -> str:
    from podium.ids import new_turn_id, now_ts

    turn_id = new_turn_id()
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        status="running",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="t",
        template_json=template_json,
    )
    return turn_id


async def make_job(
    store,
    turn_id: str,
    session_id: str,
    *,
    job_id: str,
    step_id: str = "s1",
    seq: int = 1,
    kind: str = "step",
    step_type: str | None = "agent",
    provider: str = "fake",
    status: str = "completed",
    prompt_json: str = "[]",
    prompt_history_json: str | None = None,
    template_json: str | None = None,
    waiting_request: dict | None = None,
) -> str:
    from podium.ids import now_ts

    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind=kind,
        step_id=step_id,
        iteration=1,
        seq=seq,
        provider=provider,
        agent=None,
        workdir="/tmp/x",
        prompt_json=prompt_json,
        status=status,
        created_at=now_ts(),
        step_type=step_type,
        wait_kind="declared" if waiting_request is not None else None,
        waiting_request_json=(
            json.dumps(waiting_request, ensure_ascii=False) if waiting_request else None
        ),
    )
    if prompt_history_json is not None:
        # The correction hints are a job column written after creation (the
        # updatable whitelist), same as the runtime's format-retry path
        await store.update_job(job_id, prompt_history_json=prompt_history_json)
    return job_id


async def get_json(pod, path: str) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.get(f"{pod.base_url}{path}") as resp:
        return resp.status, await resp.json()


@pytest.mark.asyncio
async def test_execution_records_pagination(podium_config) -> None:
    """after is the last seen index: pages continue ascending, has_more marks
    the snapshot, next_after continues from the last row (an empty page keeps
    the cursor), and revision is the snapshot's largest index."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        turn_id = await make_turn(pod.store, session_id)
        job_id = await make_job(pod.store, turn_id, session_id, job_id="jb_page")
        for index in range(1, 6):
            await pod.store.insert_execution_record(
                job_id=job_id,
                record_index=index,
                record_type="builtin_completed",
                payload={"step_type": "for_each", "inputs": [], "output": None, "n": index},
                created_at="t",
            )
        status, page = await get_json(
            pod,
            f"/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}/execution-records?after=0&limit=2",
        )
        assert status == 200
        assert [item["record_index"] for item in page["items"]] == [1, 2]
        assert page["next_after"] == 2
        assert page["has_more"] is True
        assert page["revision"] == 5
        assert page["legacy"] is None  # a recorded job never serves legacy
        status, page = await get_json(
            pod,
            f"/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}/execution-records?after=2&limit=2",
        )
        assert [item["record_index"] for item in page["items"]] == [3, 4]
        assert page["next_after"] == 4
        assert page["has_more"] is True
        status, page = await get_json(
            pod,
            f"/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}/execution-records?after=4&limit=2",
        )
        assert [item["record_index"] for item in page["items"]] == [5]
        assert page["next_after"] == 5
        assert page["has_more"] is False
        status, page = await get_json(
            pod,
            f"/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}/execution-records?after=5&limit=2",
        )
        assert page["items"] == []
        assert page["next_after"] == 5
        assert page["has_more"] is False


@pytest.mark.asyncio
async def test_execution_records_parameter_and_ownership_errors(podium_config) -> None:
    """Bad cursors are rejected; the session / turn / job ownership checks
    answer 404 like every other endpoint."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        turn_id = await make_turn(pod.store, session_id)
        job_id = await make_job(pod.store, turn_id, session_id, job_id="jb_err")
        base = f"/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}/execution-records"
        status, _ = await get_json(pod, f"{base}?after=-1")
        assert status == 400
        status, _ = await get_json(pod, f"{base}?limit=0")
        assert status == 400
        status, _ = await get_json(pod, f"{base}?after=abc")
        assert status == 400
        status, _ = await get_json(
            pod, f"/api/sessions/cs_ghost/turns/{turn_id}/jobs/{job_id}/execution-records"
        )
        assert status == 404
        status, _ = await get_json(
            pod, f"/api/sessions/{session_id}/turns/tn_ghost/jobs/{job_id}/execution-records"
        )
        assert status == 404
        status, _ = await get_json(
            pod, f"/api/sessions/{session_id}/turns/{turn_id}/jobs/jb_ghost/execution-records"
        )
        assert status == 404


@pytest.mark.asyncio
async def test_execution_records_legacy_fallback(podium_config) -> None:
    """A job without records serves its historical input from the columns on
    the first page: the agent prompt arrives redacted, the formatter prompt is
    withheld with a reason, the hints become hint-only corrections; a
    recorded job and a later page serve no legacy."""
    async with running_podium(podium_config) as pod:
        # The deployment knows its loopback address after serve(); set it here
        # so the endpoint's known-value redaction has its real secret
        pod.turn_manager.server_base_url = pod.base_url
        session_id = await make_session(pod.store)
        turn_id = await make_turn(pod.store, session_id)
        agent_job = await make_job(
            pod.store,
            turn_id,
            session_id,
            job_id="jb_old_agent",
            step_id="review",
            seq=1,
            step_type=None,  # an old row: the kind comes from the turn snapshot
            prompt_json=json.dumps(
                [{"type": "text", "text": f"review; results at {pod.base_url}/api"}]
            ),
            prompt_history_json=json.dumps(["fix the format"]),
        )
        formatter_job = await make_job(
            pod.store,
            turn_id,
            session_id,
            job_id="jb_old_fmt",
            step_id="review",
            seq=2,
            kind="formatter",
            step_type=None,
            prompt_json=f"submit to {SERVER_ADDRESS}/submit?token=abc123",
        )
        base = f"/api/sessions/{session_id}/turns/{turn_id}/jobs"
        status, body = await get_json(pod, f"{base}/{agent_job}/execution-records")
        assert status == 200
        assert body["revision"] == 0
        legacy = body["legacy"]
        assert legacy["source"] == "job_columns"
        block_text = legacy["initial_prompt"]["blocks"][0]["text"]
        assert SERVER_ADDRESS not in block_text and "[redacted]" in block_text
        assert legacy["corrections"][0] == {
            "ordinal": 1,
            "text": "fix the format",
            "completeness": "hint_only",
            "redactions": [],
        }
        # A later page serves no legacy (first page only)
        status, body = await get_json(pod, f"{base}/{agent_job}/execution-records?after=1")
        assert body["legacy"] is None
        status, body = await get_json(pod, f"{base}/{formatter_job}/execution-records")
        legacy = body["legacy"]
        assert legacy["initial_prompt"] is None
        assert "credential" in legacy["initial_prompt_unavailable_reason"]
        assert "abc123" not in json.dumps(legacy)


@pytest.mark.asyncio
async def test_jobs_list_carries_execution_fields(podium_config, monkeypatch) -> None:
    """The jobs list (and the turn detail's embedded jobs) carry step_type,
    execution_revision, input_availability and execution_summary; an old row's
    step_type is derived from the turn's saved snapshot, never from the
    provider."""
    template = {
        "name": "t",
        "entry": "gate",
        "steps": {"gate": {"type": "human", "config": "confirm"}, "run": {"provider": "fake"}},
    }
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        turn_id = await make_turn(pod.store, session_id, template_json=json.dumps(template))
        await make_job(
            pod.store,
            turn_id,
            session_id,
            job_id="jb_view_human",
            step_id="gate",
            seq=1,
            step_type=None,  # an old human row
            provider="opencode",  # a provider that must NOT be read as the type
            status="waiting_human",
            prompt_json="(human confirmation step: waiting for a human to submit via the human-input endpoint)",
            waiting_request={
                "kind": "verdict",
                "title": "confirm",
                "description": "",
                "options": ["approve"],
            },
        )
        await make_job(
            pod.store,
            turn_id,
            session_id,
            job_id="jb_view_agent",
            step_id="run",
            seq=2,
            step_type="agent",
            prompt_json=json.dumps([{"type": "text", "text": "the task"}]),
        )
        await pod.store.insert_job_transition(
            turn_id=turn_id,
            from_job_id="jb_view_agent",
            step_id="run",
            matched=0,
            detail_json=json.dumps({"job_status": "completed"}),
            next_step_id=None,
            created_at="2026-11-18T00:00:00Z",
        )
        store_type = type(pod.store)
        original_completed_job_ids = store_type.completed_job_ids_by_turn
        batch_calls = 0
        individual_calls = 0

        async def counted_completed_job_ids(store: Store, requested_turn_id: str) -> set[str]:
            nonlocal batch_calls
            batch_calls += 1
            return await original_completed_job_ids(store, requested_turn_id)

        async def counted_completed_job(store: Store, requested_turn_id: str, job_id: str) -> bool:
            nonlocal individual_calls
            individual_calls += 1
            return False

        monkeypatch.setattr(store_type, "completed_job_ids_by_turn", counted_completed_job_ids)
        monkeypatch.setattr(store_type, "has_completed_job_transition", counted_completed_job)
        status, body = await get_json(pod, f"/api/sessions/{session_id}/turns/{turn_id}/jobs")
        assert status == 200
        assert batch_calls == 1
        assert individual_calls == 0
        jobs = {job["job_id"]: job for job in body["items"]}
        human = jobs["jb_view_human"]
        assert human["execution_data_ready"] is False
        assert human["step_type"] == "human"  # from the snapshot, not the provider
        assert human["input_availability"] == "unavailable"
        assert human["execution_summary"]["type"] == "human"
        assert human["execution_summary"]["outcome"] == "waiting_choice"
        assert human["execution_revision"] == 0
        agent = jobs["jb_view_agent"]
        assert agent["execution_data_ready"] is True
        assert agent["step_type"] == "agent"
        assert agent["input_availability"] == "legacy"
        assert agent["execution_summary"]["prompt_state"] == "legacy"
        assert agent["execution_summary"]["type"] == "agent"
        # The turn detail's embedded jobs carry the same fields
        status, detail = await get_json(pod, f"/api/sessions/{session_id}/turns/{turn_id}")
        assert batch_calls == 2
        assert individual_calls == 0
        embedded = {job["job_id"]: job for job in detail["jobs"]}
        assert embedded["jb_view_human"]["execution_summary"]["type"] == "human"
        assert embedded["jb_view_agent"]["input_availability"] == "legacy"


# ---- contract tests (todo: recording / redaction / legacy / pagination / summaries) ----


async def make_formatter_with_repairs(store, turn_id: str, session_id: str) -> tuple[str, str]:
    """A formatter job with the initial dispatch plus two format-repair reruns
    (six records: prepared + attempted per round), the submit credential
    embedded in every prepared prompt like the real formatter prompt does."""
    from podium.ids import now_ts

    job_id = await make_job(
        store,
        turn_id,
        session_id,
        job_id="jb_fmt_repairs",
        step_id="review",
        seq=3,
        kind="formatter",
        step_type=None,
        status="completed",
        prompt_json=f"submit to {SERVER_ADDRESS}/submit?token=tok-abc123",
    )
    token = "tok-abc123"
    secrets = [("submit_token", token), ("server_address", SERVER_ADDRESS)]
    rounds = [
        ("initial", f"submit to {SERVER_ADDRESS}/submit?token={token}"),
        (
            "format_retry",
            f"no result was submitted; submit to {SERVER_ADDRESS}/submit?token={token}",
        ),
        (
            "format_retry",
            f"the submitted value was invalid; submit to {SERVER_ADDRESS}/submit?token={token}",
        ),
    ]
    for purpose, text in rounds:
        # The capture site builds the display copy before appending (the store
        # stores what the capture hands it), so the helper does the same
        blocks, redactions = build_prompt_display_copy([{"type": "text", "text": text}], secrets)
        await store.append_prompt_dispatch_records(
            job_id,
            purpose=purpose,
            blocks=blocks,
            redactions=redactions,
            created_at=now_ts(),
        )
    return job_id, token


@pytest.mark.asyncio
async def test_formatter_repairs_viewable_separately_with_credential_hidden(podium_config) -> None:
    """The formatter's initial input and both repair reruns are viewable
    separately (each round's prepared record names its purpose), and the
    submit credential is hidden in every round — no read surface carries it."""
    async with running_podium(podium_config) as pod:
        pod.turn_manager.server_base_url = pod.base_url
        session_id = await make_session(pod.store)
        turn_id = await make_turn(pod.store, session_id)
        job_id, token = await make_formatter_with_repairs(pod.store, turn_id, session_id)
        base = f"/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}/execution-records"
        collected: list[dict] = []
        after = 0
        while True:
            status, body = await get_json(pod, f"{base}?after={after}&limit=2")
            assert status == 200
            collected.extend(body["items"])
            if not body["has_more"]:
                break
            after = body["next_after"]
        # Six records, three prepared rounds each with its own purpose
        prepared = [item for item in collected if item["record_type"] == "prompt_prepared"]
        assert [item["payload"]["purpose"] for item in prepared] == [
            "initial",
            "format_retry",
            "format_retry",
        ]
        attempts = [
            item for item in collected if item["record_type"] == "prompt_dispatch_attempted"
        ]
        assert [item["payload"]["prepared_record_index"] for item in attempts] == [1, 3, 5]
        # The credential is hidden in every round's display copy
        for item in prepared:
            text = item["payload"]["blocks"][0]["text"]
            assert token not in text
            assert "[redacted]" in text
        # No read surface carries the credential (each URL checked for a
        # successful response — a 404 body carries no token and would pass
        # the absence assertion silently otherwise)
        job_detail_url = base.rsplit("/execution-records", 1)[0]  # .../jobs/{job_id}
        jobs_list_url = job_detail_url.rsplit(f"/{job_id}", 1)[0]  # .../jobs
        status, detail = await get_json(pod, job_detail_url)
        assert status == 200
        assert token not in json.dumps(detail)
        status, listing = await get_json(pod, jobs_list_url)
        assert status == 200
        assert token not in json.dumps(listing)
        assert token not in json.dumps(collected)


@pytest.mark.asyncio
async def test_repeat_reads_are_identical_and_consume_nothing(podium_config) -> None:
    """GET never consumes: two reads return byte-identical bodies, and a once
    entry the records reference stays unconsumed (its consumption mark never
    moves) — the record cites the artifact the way a built-in step's inputs
    do."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        turn_id = await make_turn(pod.store, session_id)
        job_id = await make_job(pod.store, turn_id, session_id, job_id="jb_repeat")
        from podium.conductor.artifacts import write_artifact

        await write_artifact(
            pod.store,
            turn_id=turn_id,
            session_id=session_id,
            name="todos",
            job_id=job_id,
            content=json.dumps(["one", "two"]),
            formatted=False,
            format_spec=None,
            update_mode="overwrite",
            consume="once",
            created_at="t",
        )
        artifact = await pod.store.get_artifact(turn_id, "todos")
        await pod.store.insert_execution_record(
            job_id=job_id,
            record_index=1,
            record_type="builtin_completed",
            # The record cites the once entry by name and version, the same
            # shape a for_each computation record carries
            payload={
                "step_type": "for_each",
                "inputs": [{"name": "todos", "version": artifact["version"]}],
                "output": {"index": 0, "total": 2, "has_item": True, "item": "one"},
            },
            created_at="t",
        )
        base = f"/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}/execution-records"
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{pod.base_url}{base}") as first:
                assert first.status == 200
                first_body = await first.read()
            async with session.get(f"{pod.base_url}{base}") as second:
                assert second.status == 200
                second_body = await second.read()
        assert first_body == second_body
        # Reading the records that cite the once entry did not consume it
        artifact = await pod.store.get_artifact(turn_id, "todos")
        assert artifact["consumed_at"] is None


@pytest.mark.asyncio
async def test_cross_session_job_access_is_404(podium_config) -> None:
    """A job of one session is not reachable through another session's path
    (the ownership checks answer 404, not the data)."""
    async with running_podium(podium_config) as pod:
        session_a = await make_session(pod.store)
        session_b = await make_session(pod.store)
        turn_b = await make_turn(pod.store, session_b)
        job_b = await make_job(pod.store, turn_b, session_b, job_id="jb_of_b")
        status, _ = await get_json(
            pod, f"/api/sessions/{session_a}/turns/{turn_b}/jobs/{job_b}/execution-records"
        )
        assert status == 404
        status, _ = await get_json(pod, f"/api/sessions/{session_a}/turns/{turn_b}/jobs/{job_b}")
        assert status == 404
        status, body = await get_json(
            pod, f"/api/sessions/{session_b}/turns/{turn_b}/jobs/{job_b}/execution-records"
        )
        assert status == 200


@pytest.mark.asyncio
async def test_pagination_pages_are_gap_free_and_duplicate_free(podium_config) -> None:
    """Walking every page collects each record exactly once: the (job_id,
    record_index) identifiers never repeat across pages and together cover the
    job's whole sequence 1..N."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        turn_id = await make_turn(pod.store, session_id)
        job_id = await make_job(pod.store, turn_id, session_id, job_id="jb_walk")
        for _ in range(7):
            await pod.store.append_prompt_dispatch_records(
                job_id,
                purpose="initial",
                blocks=[{"type": "text", "text": "round"}],
                redactions=[],
                created_at="t",
            )
        base = f"/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}/execution-records"
        seen: list[tuple[str, int]] = []
        after = 0
        while True:
            status, body = await get_json(pod, f"{base}?after={after}&limit=3")
            assert status == 200
            for item in body["items"]:
                seen.append((item["job_id"], item["record_index"]))
            if not body["has_more"]:
                break
            after = body["next_after"]
        identifiers = [index for _, index in seen]
        # Seven rounds of prepared + attempted = fourteen records, each
        # appearing exactly once across the walk, covering 1..14 without gaps
        assert len(seen) == len(set(seen)) == 14
        assert identifiers == list(range(1, 15))

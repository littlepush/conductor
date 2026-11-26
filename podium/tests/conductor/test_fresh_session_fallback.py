"""Test fresh session fallback module."""

from __future__ import annotations

import json

import pytest
import pytest_asyncio
from test_engine import FakeRunner, make_providers_template, run_providers_turn

from baton.app import STARTUP_TIMEOUT_STDOUT_MARKER
from baton.providers.acp.rpc import RESPONSE_LINE_TOO_LARGE_MARKER
from baton.providers.codex.session import RESUME_PHASE_STDOUT_MARKER
from podium.bus import Bus
from podium.conductor.engine import Engine
from podium.conductor.jobs import ActiveTurn, JobOutcome, JobRunner, startup_failure_signature
from podium.conductor.renderer import (
    render_fresh_session_context,
    render_fresh_session_note,
)
from podium.db import Database
from podium.ids import new_turn_id, now_ts
from podium.store import Store
from podium.turn_manager import TurnManager

RESUME_LINE_FAILURE_MESSAGE = (
    f"agent session setup failed: {RESPONSE_LINE_TOO_LARGE_MARKER} the 16777216 byte"
    " stdio read limit: the line was dropped, so the pending requests can never"
    " receive their responses and the connection is closed"
)
SETUP_TIMEOUT_FAILURE_MESSAGE = (
    f"agent session setup failed: {STARTUP_TIMEOUT_STDOUT_MARKER} 120s, giving up"
    f" ({RESUME_PHASE_STDOUT_MARKER})"
)

SETUP_TIMEOUT_OTHER_PHASE_MESSAGE = (
    f"agent session setup failed: {STARTUP_TIMEOUT_STDOUT_MARKER} 120s, giving up"
    " (phase: initialize)"
)
QUOTA_FAILURE_MESSAGE = "agent session setup failed: insufficient quota for provider kimi"


@pytest_asyncio.fixture
async def store(tmp_path):
    """Storage (closed at test end so the aiosqlite worker thread does not hold the process)."""
    db = Database(tmp_path / "fresh-fallback.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


def test_signature_matches_baton_establish_failure_exit4() -> None:
    """Test that signature matches baton establish failure exit4."""
    for message in (RESUME_LINE_FAILURE_MESSAGE, SETUP_TIMEOUT_FAILURE_MESSAGE):
        assert (
            startup_failure_signature(
                status="error",
                error_code=None,
                exit_code=4,
                session_started=False,
                resumed_native_session=True,
                failure_message=message,
            )
            is True
        )


def test_signature_rejects_podium_startup_guard() -> None:
    """Test that signature rejects podium startup guard."""
    assert (
        startup_failure_signature(
            status="failed",
            error_code="startup_timeout",
            exit_code=None,
            session_started=False,
            resumed_native_session=True,
        )
        is False
    )


def test_signature_rejects_setup_failures_without_report_markers() -> None:
    """Test that signature rejects setup failures without report markers."""
    for message in (QUOTA_FAILURE_MESSAGE, "agent session setup failed: not logged in"):
        assert (
            startup_failure_signature(
                status="error",
                error_code=None,
                exit_code=4,
                session_started=False,
                resumed_native_session=True,
                failure_message=message,
            )
            is False
        )

    assert (
        startup_failure_signature(
            status="error",
            error_code=None,
            exit_code=4,
            session_started=False,
            resumed_native_session=True,
            failure_message=None,
        )
        is False
    )


def test_signature_timeout_requires_resume_phase() -> None:
    """Test that signature timeout requires resume phase."""
    assert (
        startup_failure_signature(
            status="error",
            error_code=None,
            exit_code=4,
            session_started=False,
            resumed_native_session=True,
            failure_message=SETUP_TIMEOUT_FAILURE_MESSAGE,
        )
        is True
    )

    for message in (
        SETUP_TIMEOUT_OTHER_PHASE_MESSAGE,
        f"agent session setup failed: {STARTUP_TIMEOUT_STDOUT_MARKER} 120s, giving up",
    ):
        assert (
            startup_failure_signature(
                status="error",
                error_code=None,
                exit_code=4,
                session_started=False,
                resumed_native_session=True,
                failure_message=message,
            )
            is False
        )


def test_signature_rejects_first_ever_start_failure() -> None:
    """Test that signature rejects first ever start failure."""
    assert (
        startup_failure_signature(
            status="error",
            error_code=None,
            exit_code=4,
            session_started=False,
            resumed_native_session=False,
            failure_message=RESUME_LINE_FAILURE_MESSAGE,
        )
        is False
    )
    assert (
        startup_failure_signature(
            status="failed",
            error_code="startup_timeout",
            exit_code=None,
            session_started=False,
            resumed_native_session=False,
        )
        is False
    )


def test_signature_rejects_session_already_started() -> None:
    """Test that signature rejects session already started."""
    assert (
        startup_failure_signature(
            status="error",
            error_code=None,
            exit_code=4,
            session_started=True,
            resumed_native_session=True,
            failure_message=RESUME_LINE_FAILURE_MESSAGE,
        )
        is False
    )
    assert (
        startup_failure_signature(
            status="failed",
            error_code="startup_timeout",
            exit_code=None,
            session_started=True,
            resumed_native_session=True,
        )
        is False
    )


def test_signature_rejects_task_level_errors() -> None:
    """Test that signature rejects task level errors."""
    assert (
        startup_failure_signature(
            status="error",
            error_code="quota_exceeded",
            exit_code=4,
            session_started=False,
            resumed_native_session=True,
            failure_message=RESUME_LINE_FAILURE_MESSAGE,
        )
        is False
    )
    assert (
        startup_failure_signature(
            status="error",
            error_code=None,
            exit_code=None,
            session_started=False,
            resumed_native_session=True,
            failure_message=RESUME_LINE_FAILURE_MESSAGE,
        )
        is False
    )
    assert (
        startup_failure_signature(
            status="cancelled",
            error_code=None,
            exit_code=0,
            session_started=False,
            resumed_native_session=True,
            failure_message=RESUME_LINE_FAILURE_MESSAGE,
        )
        is False
    )
    assert (
        startup_failure_signature(
            status="failed",
            error_code="startup_check_failed",
            exit_code=2,
            session_started=False,
            resumed_native_session=True,
        )
        is False
    )


def _ctx(**overrides) -> ActiveTurn:
    base = dict(
        turn_id="tn_1",
        session_id="cs_1",
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "do it"}],
        token="tk",
        created_at=now_ts(),
    )
    base.update(overrides)
    return ActiveTurn(**base)


def test_spawn_argv_omits_new_session_by_default(store) -> None:
    """Test that spawn argv omits new session by default."""
    runner = JobRunner(store=store, bus=Bus(), baton_exec="baton")
    argv = runner.build_spawn_argv(_ctx())
    assert not any(arg.startswith("--new-session") for arg in argv)


def test_spawn_argv_carries_new_session_flag(store) -> None:
    """Test that spawn argv carries new session flag."""
    runner = JobRunner(store=store, bus=Bus(), baton_exec="baton")
    argv = runner.build_spawn_argv(_ctx(new_session=True))
    assert "--new-session=true" in argv


# ---- render_fresh_session_note ----


def test_fresh_session_note_names_failed_job_and_history_entry() -> None:
    """Test that fresh session note names failed job and history entry."""
    block = render_fresh_session_note(
        previous_job_id="jb_1",
        session_id="cs_1",
        turn_id="tn_1",
        server_base_url="http://127.0.0.1:4099",
    )
    assert block["type"] == "text"
    text = block["text"]
    assert "jb_1" in text
    assert "before anything executed" in text
    assert "/api/sessions/cs_1/turns/tn_1/jobs/jb_1" in text

    assert "Saved Progress" not in text


def test_fresh_session_note_carries_progress_section() -> None:
    """Test that fresh session note carries progress section."""
    block = render_fresh_session_note(
        previous_job_id="jb_1",
        session_id="cs_1",
        turn_id="tn_1",
        server_base_url="",
        progress_text="partial output of an earlier attempt",
    )
    text = block["text"]
    assert "## Saved Progress So Far" in text
    assert "partial output of an earlier attempt" in text


def test_fresh_session_context_renders_previous_turn_sections() -> None:
    """Test that fresh session context renders previous turn sections."""
    text = render_fresh_session_context(
        prev_input="the requirement text",
        saved_result="the previous result",
        saved_result_turn_id="tn_12",
    )
    assert "## Task Input From The Previous Turn" in text
    assert "the requirement text" in text
    assert "## Most Recent Saved Result (from turn tn_12)" in text
    assert "the previous result" in text
    without_result = render_fresh_session_context(prev_input="x", saved_result=None)
    assert "(none of the earlier turns produced a result)" in without_result


@pytest.mark.asyncio
async def test_engine_appends_fresh_session_retry_after_startup_failure(store) -> None:
    """Test that engine appends fresh session retry after startup failure."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        (["done in a fresh session"], "completed"),
    )

    await store.put_binding("cs_e", "kimi", "sess_old", now_ts(), conversation="a")
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)

    assert [j["provider"] for j in jobs] == ["kimi", "kimi"]
    first, second = jobs
    assert first["status"] == "error" and first["attempt_no"] == 1
    assert second["status"] == "completed"
    assert second["attempt_no"] == 2 and second["previous_job_id"] == first["job_id"]
    assert first["step_id"] == second["step_id"] == "a"
    assert first["iteration"] == second["iteration"] == 1

    note = render_fresh_session_note(
        previous_job_id=first["job_id"],
        session_id="cs_e",
        turn_id=turn_id,
        server_base_url="",
    )
    first_blocks = json.loads(first["prompt_json"])
    second_blocks = json.loads(second["prompt_json"])
    assert all(block.get("text") != note["text"] for block in first_blocks)
    assert any(block.get("text") == note["text"] for block in second_blocks)
    assert second_blocks[0]["text"] == first_blocks[0]["text"]
    assert "do A" in second_blocks[0]["text"]


@pytest.mark.asyncio
async def test_engine_no_fresh_session_retry_without_stored_binding(store) -> None:
    """Test that engine no fresh session retry without stored binding."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        (["never runs"], "completed"),
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 1
    assert jobs[0]["status"] == "error"


@pytest.mark.asyncio
async def test_engine_fresh_session_retry_happens_only_once(store) -> None:
    """Test that engine fresh session retry happens only once."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
    )
    await store.put_binding("cs_e", "kimi", "sess_old", now_ts(), conversation="a")
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 2
    assert all(j["provider"] == "kimi" for j in jobs)


@pytest.mark.asyncio
async def test_engine_no_fresh_session_retry_on_task_error(store) -> None:
    """Test that engine no fresh session retry on task error."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": ["first gave up"], "status": "error", "error_code": "quota_exceeded"},
        (["second finished"], "completed"),
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["provider"] for j in jobs] == ["kimi", "codex"]


@pytest.mark.asyncio
async def test_engine_fresh_session_retry_runs_before_other_candidates(store) -> None:
    """Test that engine fresh session retry runs before other candidates."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        (["done in the fresh codex session"], "completed"),
    )
    await store.put_binding("cs_e", "codex", "sess_old", now_ts(), conversation="a")
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "codex"}, {"provider": "kimi"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)

    assert [j["provider"] for j in jobs] == ["codex", "codex"]
    assert jobs[1]["attempt_no"] == 2 and jobs[1]["previous_job_id"] == jobs[0]["job_id"]


@pytest.mark.asyncio
async def test_engine_fresh_session_note_carries_saved_progress(store) -> None:
    """Test that engine fresh session note carries saved progress."""

    class OutputOnFailureRunner(FakeRunner):
        """Output On Failure Runner."""

        async def _execute_once(self, ctx, key):
            rounds = self.scripts.get(key) or []
            spec = rounds[0] if rounds else ([], "completed")
            texts = spec.get("texts", []) if isinstance(spec, dict) else spec[0]
            outcome = await super()._execute_once(ctx, key)
            if outcome.status != "completed":
                for text in texts:
                    await self.store.insert_message(
                        turn_id=ctx.turn_id,
                        session_id=ctx.session_id,
                        message_id=f"m_fail_{ctx.job_id}_{id(text)}",
                        role="assistant",
                        origin="agent",
                        content_blocks=[{"type": "text", "text": text}],
                        content_text=text,
                        started_at=now_ts(),
                        ended_at=now_ts(),
                        job_id=ctx.job_id,
                    )
            return outcome

    runner = OutputOnFailureRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": ["partial work from kimi"], "status": "error", "error_code": "quota_exceeded"},
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        (["done by the fresh codex session"], "completed"),
    )
    await store.put_binding("cs_e", "codex", "sess_old", now_ts(), conversation="a")
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["provider"] for j in jobs] == ["kimi", "codex", "codex"]
    fallback_blocks = json.loads(jobs[2]["prompt_json"])
    note_blocks = [b.get("text", "") for b in fallback_blocks]
    joined = "\n".join(note_blocks)
    assert "## Saved Progress So Far" in joined
    assert "partial work from kimi" in joined

    assert "do A" in fallback_blocks[0]["text"]

    assert "## Saved Progress So Far" not in json.loads(jobs[0]["prompt_json"]).__str__()
    assert "## Saved Progress So Far" not in json.loads(jobs[1]["prompt_json"]).__str__()


@pytest.mark.asyncio
async def test_engine_fresh_session_prompt_appends_original_requirement(store) -> None:
    """Test that engine fresh session prompt appends original requirement."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        (["done in the fresh session"], "completed"),
    )
    turn_id = new_turn_id()
    session_id = "cs_req"
    requirement_blocks = [
        {"type": "text", "text": "the user's original requirement"},
        {"type": "resource_link", "uri": "file:///req/notes.md"},
    ]
    await store.insert_session(session_id=session_id, created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="kimi",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=requirement_blocks,
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        original_requirement_turn_id=turn_id,
    )
    await store.put_binding(session_id, "kimi", "sess_old", now_ts(), conversation="a")
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    if runner.submit_value is None:
        runner.submit_value = FakeRunner.AUTO_SUBMIT
    await engine.run_turn(
        turn_id=turn_id,
        session_id=session_id,
        template=make_providers_template([{"provider": "kimi"}]),
        workdir="/tmp/x",
        prompt_blocks=requirement_blocks,
        default_provider="kimi",
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["provider"] for j in jobs] == ["kimi", "kimi"]
    first_text = "\n".join(b.get("text", "") for b in json.loads(jobs[0]["prompt_json"]))
    second_text = "\n".join(b.get("text", "") for b in json.loads(jobs[1]["prompt_json"]))

    assert "# Additional Input: Original Requirement" not in first_text
    assert "# Additional Input: Original Requirement" in second_text
    assert "the user's original requirement" in second_text
    assert "file:///req/notes.md" in second_text


class RowWritingRunner:
    """Scripted runner: writes each round's terminal state into the job row (like
    the real reconcile does) and returns the matching outcome."""

    # TurnManager reads the spawn-injected server address off its runner
    server_base_url = "http://127.0.0.1:4099"

    def __init__(self, store: Store, rounds: list[dict]) -> None:
        self.store = store
        self.rounds = list(rounds)
        self.contexts: list[ActiveTurn] = []

    async def run_job(self, ctx, *, retry_decider=None) -> JobOutcome:
        self.contexts.append(ctx)
        spec = (
            self.rounds.pop(0)
            if self.rounds
            else {
                "status": "completed",
                "error_code": None,
                "exit_code": 0,
            }
        )
        if ctx.job_id is not None:
            await self.store.update_job(
                ctx.job_id,
                status=spec["status"],
                error_code=spec.get("error_code"),
                exit_code=spec.get("exit_code"),
                error_message=spec.get("error_message"),
                finished_at=now_ts(),
            )
        return JobOutcome(
            status=spec["status"],
            error_code=spec.get("error_code"),
            exit_code=spec.get("exit_code"),
        )


async def _make_simple_turn(store: Store) -> ActiveTurn:
    """Make simple turn."""
    session_id = "cs_fresh"
    turn_id = new_turn_id()
    job_id = "jb_main_1"
    await store.insert_session(session_id=session_id, created_at=now_ts())
    prompt_blocks = [{"type": "text", "text": "the original user task"}]
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=prompt_blocks,
        status="pending",
        created_at=now_ts(),
    )
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id="_main",
        iteration=1,
        seq=1,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_json=json.dumps(prompt_blocks, ensure_ascii=False),
        status="pending",
        created_at=now_ts(),
    )
    return ActiveTurn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=prompt_blocks,
        token="tk_1",
        created_at=now_ts(),
        job_id=job_id,
        job_provider="codex",
    )


@pytest.mark.asyncio
async def test_simple_turn_fresh_session_fallback_creates_linked_row(store) -> None:
    """Test that simple turn fresh session fallback creates linked row."""
    ctx = await _make_simple_turn(store)
    await store.put_binding(ctx.session_id, "codex", "sess_old", now_ts())
    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    manager._runner = RowWritingRunner(  # noqa: SLF001 - unit wiring
        store,
        [
            {
                "status": "error",
                "error_code": None,
                "exit_code": 4,
                "error_message": RESUME_LINE_FAILURE_MESSAGE,
            },
            {"status": "completed", "error_code": None, "exit_code": 0},
        ],
    )
    manager._active.setdefault(ctx.session_id, set()).add(ctx)  # noqa: SLF001
    manager._tokens[ctx.token] = ctx  # noqa: SLF001
    await manager._run_turn(ctx)  # noqa: SLF001 - unit wiring

    jobs = await store.list_jobs_by_turn(ctx.turn_id)
    assert len(jobs) == 2
    first, second = jobs

    assert first["job_id"] == ctx.job_id
    assert first["status"] == "error" and first["exit_code"] == 4

    assert second["previous_job_id"] == first["job_id"]
    assert second["attempt_no"] == 1  # (None or 0) + 1
    assert second["status"] == "completed"
    assert second["step_id"] == first["step_id"] == "_main"
    assert second["seq"] == first["seq"] == 1
    assert second["provider"] == "codex"

    second_blocks = json.loads(second["prompt_json"])
    assert second_blocks[0]["text"] == "the original user task"
    assert "Extra Execution Environment Info" in second["prompt_json"]
    assert second["prompt_json"] != first["prompt_json"]

    assert len(manager._runner.contexts) == 2  # noqa: SLF001
    assert manager._runner.contexts[0].new_session is False  # noqa: SLF001
    assert manager._runner.contexts[1].new_session is True  # noqa: SLF001
    assert manager._runner.contexts[1].job_id == second["job_id"]  # noqa: SLF001
    assert manager._runner.contexts[1].prompt_blocks[0]["text"] == "the original user task"  # noqa: SLF001

    turn = await store.get_turn(ctx.turn_id)
    assert turn["status"] == "completed"

    assert manager._tokens.get(ctx.token) is None  # noqa: SLF001


@pytest.mark.asyncio
async def test_simple_turn_fallback_prompt_carries_previous_turn_context(store) -> None:
    """Test that simple turn fallback prompt carries previous turn context."""
    session_id = "cs_fresh2"
    turn_id = new_turn_id()
    job_id = "jb_main_2"
    prev_turn_id = new_turn_id()
    await store.insert_session(session_id=session_id, created_at=now_ts())

    prev_blocks = [
        {"type": "text", "text": "the full original requirement"},
        {"type": "resource_link", "uri": "file:///task/brief.md"},
    ]
    await store.insert_turn(
        turn_id=prev_turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=prev_blocks,
        status="completed",
        created_at=now_ts(),
    )

    await store.update_turn(
        prev_turn_id, status="completed", response_text="the saved progress from the previous turn"
    )

    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "again"}],
        status="pending",
        created_at=now_ts(),
    )
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id="_main",
        iteration=1,
        seq=1,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_json=json.dumps([{"type": "text", "text": "again"}], ensure_ascii=False),
        status="pending",
        created_at=now_ts(),
    )
    ctx = ActiveTurn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "again"}],
        token="tk_2",
        created_at=now_ts(),
        job_id=job_id,
        job_provider="codex",
    )

    await store.put_binding(session_id, "codex", "sess_old", now_ts())
    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    manager._runner = RowWritingRunner(  # noqa: SLF001 - unit wiring
        store,
        [
            {
                "status": "error",
                "error_code": None,
                "exit_code": 4,
                "error_message": RESUME_LINE_FAILURE_MESSAGE,
            },
            {"status": "completed", "error_code": None, "exit_code": 0},
        ],
    )
    manager._active.setdefault(session_id, set()).add(ctx)  # noqa: SLF001
    manager._tokens[ctx.token] = ctx  # noqa: SLF001
    await manager._run_turn(ctx)  # noqa: SLF001 - unit wiring

    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 2
    second = jobs[1]
    second_blocks = json.loads(second["prompt_json"])
    texts = [b.get("text", "") for b in second_blocks]

    assert texts[0] == "again"
    joined = "\n".join(texts)

    assert "# Context From The Previous Turns" in joined
    assert "the full original requirement" in joined
    assert "the saved progress from the previous turn" in joined
    assert "file:///task/brief.md" in joined
    turn = await store.get_turn(turn_id)
    assert turn["status"] == "completed"


@pytest.mark.asyncio
async def test_simple_turn_fallback_result_skips_resultless_turn(store) -> None:
    """Test that simple turn fallback result skips resultless turn."""
    session_id = "cs_fresh3"
    turn_id = new_turn_id()
    job_id = "jb_main_3"
    failed_turn_id = new_turn_id()
    done_turn_id = new_turn_id()
    await store.insert_session(session_id=session_id, created_at=now_ts())

    await store.insert_turn(
        turn_id=done_turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "the task requirement with files"}],
        status="completed",
        created_at=now_ts(),
    )
    await store.update_turn(done_turn_id, status="completed", response_text="turn 12 saved result")

    await store.insert_turn(
        turn_id=failed_turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "the full requirement from turn 13"}],
        status="error",
        created_at=now_ts(),
    )

    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "again"}],
        status="pending",
        created_at=now_ts(),
    )
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id="_main",
        iteration=1,
        seq=1,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_json=json.dumps([{"type": "text", "text": "again"}], ensure_ascii=False),
        status="pending",
        created_at=now_ts(),
    )
    ctx = ActiveTurn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "again"}],
        token="tk_3",
        created_at=now_ts(),
        job_id=job_id,
        job_provider="codex",
    )
    await store.put_binding(session_id, "codex", "sess_old", now_ts())
    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    manager._runner = RowWritingRunner(  # noqa: SLF001 - unit wiring
        store,
        [
            {
                "status": "error",
                "error_code": None,
                "exit_code": 4,
                "error_message": RESUME_LINE_FAILURE_MESSAGE,
            },
            {"status": "completed", "error_code": None, "exit_code": 0},
        ],
    )
    manager._active.setdefault(session_id, set()).add(ctx)  # noqa: SLF001
    manager._tokens[ctx.token] = ctx  # noqa: SLF001
    await manager._run_turn(ctx)  # noqa: SLF001 - unit wiring

    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 2
    second_blocks = json.loads(jobs[1]["prompt_json"])
    joined = "\n".join(b.get("text", "") for b in second_blocks)

    assert "the full requirement from turn 13" in joined
    assert "turn 12 saved result" in joined
    assert f"(from turn {done_turn_id})" in joined
    assert "## Task Input From The Previous Turn" in joined
    turn = await store.get_turn(turn_id)
    assert turn["status"] == "completed"


@pytest.mark.asyncio
async def test_simple_turn_no_fallback_on_task_error(store) -> None:
    """Test that simple turn no fallback on task error."""
    ctx = await _make_simple_turn(store)
    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    manager._runner = RowWritingRunner(  # noqa: SLF001 - unit wiring
        store,
        [{"status": "error", "error_code": "quota_exceeded", "exit_code": None}],
    )
    manager._active.setdefault(ctx.session_id, set()).add(ctx)  # noqa: SLF001
    manager._tokens[ctx.token] = ctx  # noqa: SLF001
    await manager._run_turn(ctx)  # noqa: SLF001 - unit wiring

    jobs = await store.list_jobs_by_turn(ctx.turn_id)
    assert len(jobs) == 1
    turn = await store.get_turn(ctx.turn_id)
    assert turn["status"] == "error"
    assert turn["error_code"] == "quota_exceeded"


@pytest.mark.asyncio
async def test_simple_turn_no_fallback_after_user_cancel(store) -> None:
    """Test that simple turn no fallback after user cancel."""
    ctx = await _make_simple_turn(store)
    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    runner = RowWritingRunner(
        store,
        [{"status": "error", "error_code": None, "exit_code": 4}],
    )
    manager._runner = runner  # noqa: SLF001 - unit wiring
    ctx.stop_requested = True
    manager._active.setdefault(ctx.session_id, set()).add(ctx)  # noqa: SLF001
    manager._tokens[ctx.token] = ctx  # noqa: SLF001
    await manager._run_turn(ctx)  # noqa: SLF001 - unit wiring

    jobs = await store.list_jobs_by_turn(ctx.turn_id)
    assert len(jobs) == 1
    assert len(runner.contexts) == 1

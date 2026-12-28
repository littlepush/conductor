"""Orchestration engine full-matrix unit tests (WBS C3, fake runner; §10 C3).

Coverage: sequential advancement and terminal states / conditional branching /
loop budgets exhausted then skipped with otherwise as the fallback /
no_transition without otherwise / to=failed termination / a terminal-step job
failing wraps up per the same status / failure-condition routing / final_response
(default = the last executed step's output, referencing a key, empty on failure
terminals, the formatter not counting) / contract extraction and same-job
format-retry reruns (incremental correction prompts, prompt_history_json,
output_format_error on exhaustion) / artifact writes (overwrite/append, the
formatter's formatting, format_failed, artifact_overflow) / extra_inputs
injection and the missing-value defense / cancel propagation / the turn-level
deadline / transition auditing / human-request wrap-up (terminate: terminal
state and reply, final_response not applicable, taking precedence over the
job's failure status).
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import pytest
import pytest_asyncio

from baton.usage import TOKEN_KEYS, USAGE_STATUS_COMPLETE, build_usage_v2
from podium.bus import Bus
from podium.conductor.artifacts import write_artifact
from podium.conductor.engine import (
    SUBMIT_MISSING_HINT,
    Engine,
    OrchestrationHandle,
    _JobPosition,
)
from podium.conductor.input_protocol import ORIGINAL_REQUIREMENT_ARTIFACT
from podium.conductor.jobs import JobOutcome
from podium.conductor.renderer import (
    ASYNC_WORK_RULE,
    ENV_HINT_HEADER,
    PromptAssemblyError,
    environment_hint_block,
    escape_additional_input_title,
)
from podium.conductor.resume import ResumePlan
from podium.conductor.turn_exit import classify_turn_exit
from podium.db import Database
from podium.ids import new_job_id, new_turn_id, now_ts
from podium.serializers import job_api_view
from podium.store import Store
from podium.textutil import attachment_hint_blocks
from podium.usage import merge_usage


@pytest_asyncio.fixture
async def store(tmp_path):
    """Storage for the engine unit tests: the connection is closed at the end of the test (so the aiosqlite worker thread does not hold the process)."""
    db = Database(tmp_path / "engine.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


_MISSING = object()


@pytest.mark.asyncio
async def test_job_position_tracks_allocations_and_restores_latest_job() -> None:
    """The next allocation follows the greatest saved sequence and records its step."""
    position = _JobPosition.from_jobs(
        [
            {"seq": 3, "step_id": "third"},
            {"seq": 1, "step_id": "first"},
            {"seq": 2, "step_id": "second"},
        ]
    )

    assert position.seq == 3
    assert position.step_id == "third"
    async with position.reserve("fourth") as reservation:
        assert reservation.seq == 4
        assert reservation.previous_step_id == "third"
        assert position.seq == 3
        reservation.commit()
    assert position.seq == 4
    assert position.step_id == "fourth"


@pytest.mark.asyncio
async def test_for_each_failure_does_not_allocate_job_position(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing list fails before the for-each job receives a sequence number."""
    reservations: list[str] = []
    original_reserve = _JobPosition.reserve

    def record_reservation(position: _JobPosition, step_id: str) -> Any:
        reservations.append(step_id)
        return original_reserve(position, step_id)

    monkeypatch.setattr(_JobPosition, "reserve", record_reservation)
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    engine = Engine(store=store, bus=Bus(), runner=FakeRunner(store), manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template={
            "name": "items",
            "entry": "each",
            "steps": {
                "each": {
                    "type": "for_each",
                    "items": "missing",
                    "routing": [{"when": True, "to": "end"}],
                }
            },
        },
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "start"}],
        default_provider="fake",
    )

    turn = await store.get_turn(turn_id)
    assert turn is not None and turn["error_code"] == "for_each_missing_list"
    assert reservations == []
    assert await store.list_jobs_by_turn(turn_id) == []


@pytest.mark.asyncio
async def test_sub_template_prompt_failure_does_not_allocate_job_position(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rejected call prompt fails before the sub-template job receives a sequence number."""
    reservations: list[str] = []
    original_reserve = _JobPosition.reserve

    def record_reservation(position: _JobPosition, step_id: str) -> Any:
        reservations.append(step_id)
        return original_reserve(position, step_id)

    def reject_prompt(_prompt: str) -> None:
        raise PromptAssemblyError("too large")

    monkeypatch.setattr(_JobPosition, "reserve", record_reservation)
    monkeypatch.setattr("podium.conductor.engine.ensure_prompt_size", reject_prompt)
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    engine = Engine(store=store, bus=Bus(), runner=FakeRunner(store), manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template={
            "name": "parent",
            "entry": "work",
            "steps": {
                "work": {
                    "type": "sub_template",
                    "template_ref": "child",
                    "template": {
                        "name": "child",
                        "entry": "write",
                        "steps": {"write": {"provider": "fake", "config": "write"}},
                    },
                }
            },
        },
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "start"}],
        default_provider="fake",
    )

    turn = await store.get_turn(turn_id)
    assert turn is not None and turn["error_code"] == "prompt_assembly_error"
    assert reservations == []
    assert await store.list_jobs_by_turn(turn_id) == []


@pytest.mark.asyncio
async def test_sub_template_retry_failure_releases_job_position(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed rebuild after a transaction retry leaves the prior job position unchanged."""
    positions: list[_JobPosition] = []
    original_reserve = _JobPosition.reserve
    prompt_checks = 0

    def record_reservation(position: _JobPosition, step_id: str) -> Any:
        positions.append(position)
        return original_reserve(position, step_id)

    def reject_second_prompt(_prompt: str) -> None:
        nonlocal prompt_checks
        prompt_checks += 1
        if prompt_checks == 2:
            raise PromptAssemblyError("too large after retry")

    async def request_retry(**_call: Any) -> list[int] | None:
        return None

    monkeypatch.setattr(_JobPosition, "reserve", record_reservation)
    monkeypatch.setattr("podium.conductor.engine.ensure_prompt_size", reject_second_prompt)
    monkeypatch.setattr(store, "create_sub_template_call", request_retry)
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    engine = Engine(store=store, bus=Bus(), runner=FakeRunner(store), manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template={
            "name": "parent",
            "entry": "work",
            "steps": {
                "work": {
                    "type": "sub_template",
                    "template_ref": "child",
                    "template": {
                        "name": "child",
                        "entry": "write",
                        "steps": {"write": {"provider": "fake", "config": "write"}},
                    },
                }
            },
        },
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "start"}],
        default_provider="fake",
    )

    turn = await store.get_turn(turn_id)
    assert turn is not None and turn["error_code"] == "prompt_assembly_error"
    assert len(positions) == 1
    assert positions[0].seq == 0
    assert positions[0].step_id is None
    assert await store.list_jobs_by_turn(turn_id) == []


@pytest.mark.asyncio
async def test_agent_prompt_failure_releases_job_position(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rejected agent prompt leaves the reserved sequence available."""
    positions: list[_JobPosition] = []
    original_reserve = _JobPosition.reserve

    def record_reservation(position: _JobPosition, step_id: str) -> Any:
        positions.append(position)
        return original_reserve(position, step_id)

    def reject_prompt(_prompt: str) -> None:
        raise PromptAssemblyError("too large")

    monkeypatch.setattr(_JobPosition, "reserve", record_reservation)
    monkeypatch.setattr("podium.conductor.engine.ensure_prompt_size", reject_prompt)
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    engine = Engine(store=store, bus=Bus(), runner=FakeRunner(store), manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=make_template(steps={"a": {"provider": "fake", "config": "write"}}),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "start"}],
        default_provider="fake",
    )

    turn = await store.get_turn(turn_id)
    assert turn is not None and turn["error_code"] == "prompt_assembly_error"
    assert len(positions) == 1
    assert positions[0].seq == 0
    assert positions[0].step_id is None
    assert await store.list_jobs_by_turn(turn_id) == []


@pytest.mark.asyncio
async def test_formatter_prompt_failure_releases_job_position(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full formatter prompt rejected after hint injection keeps the prior job latest."""
    positions: list[_JobPosition] = []
    checked_prompts: list[str] = []
    original_reserve = _JobPosition.reserve

    def record_reservation(position: _JobPosition, step_id: str) -> Any:
        positions.append(position)
        return original_reserve(position, step_id)

    def reject_complete_formatter_prompt(prompt: str) -> None:
        checked_prompts.append(prompt)
        if "* Job number in this turn: 2" in prompt:
            assert "* Previous job in this turn: a" in prompt
            raise PromptAssemblyError("too large after environment hint")

    monkeypatch.setattr(_JobPosition, "reserve", record_reservation)
    monkeypatch.setattr(
        "podium.conductor.engine.ensure_prompt_size", reject_complete_formatter_prompt
    )
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["source response"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=make_template(
            steps={
                "a": {
                    "provider": "fake",
                    "config": "write",
                    "outputs": [{"name": "value", "format": {"type": "string"}}],
                }
            }
        ),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "start"}],
        default_provider="fake",
    )

    assert len(positions) == 2
    assert positions[0] is positions[1]
    assert positions[1].seq == 1
    assert positions[1].step_id == "a"
    assert len(checked_prompts) == 2
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [(job["seq"], job["kind"]) for job in jobs] == [(1, "step")]


def auto_submit_value(prompt_text: str):
    """Auto submit value."""
    enum_match = re.search(r"one of the following enum values: (.+)", prompt_text)
    if enum_match:
        first = enum_match.group(1).split(",")[0].strip()
        return first or None
    if "a JSON array" in prompt_text:
        return []
    if "a boolean" in prompt_text:
        return True
    if "a number" in prompt_text:
        return 0
    if "a string" in prompt_text:
        return "text"
    return None


class FakeRunner:
    """Scripted runner: consumes scripts by (kind, step_id) (lists of assistant message texts +
    terminal states), and fully replicates JobRunner.run_job's rerun-loop semantics (the decider
    judges after each round, same-job reruns, state resets)."""

    def __init__(self, store: Store):
        self.store = store
        self.scripts: dict[tuple[str, str], list[tuple[list[str], str]]] = {}
        self.human_requests: dict[tuple[str, str], dict] = {}
        self.executions: list[dict] = []  # observations of every execution (prompt / ctx state)
        self.retry_decider = None
        # The output-submit simulation: when a formatter prompt carries the receiving
        # endpoint, submit this value through the callback (tests bind engine.resolve_output_submit).
        # None = the agent never submits (the missing-submit path).
        self.submit_value: Any = None
        self.on_submit = None  # callable(token, value); bound to the engine under test
        # The parsed submit tokens per formatter job (the rerun round's correction prompt has no URL;
        # the token of the first round is reused)
        self._submit_tokens: dict[str, str] = {}

        self._submit_overrides: dict[str, Any] = {}

    AUTO_SUBMIT = "auto"

    def bind(self, engine) -> None:
        """Bind."""
        self.on_submit = engine.resolve_output_submit
        if self.submit_value is None:
            self.submit_value = FakeRunner.AUTO_SUBMIT

    def script(self, kind: str, step_id: str, *rounds: tuple[list[str], str]) -> None:
        self.scripts[(kind, step_id)] = list(rounds)

        first = rounds[0] if rounds else None
        if isinstance(first, dict) and "submit" in first:
            self._submit_overrides[step_id] = first["submit"]

    def human_request(self, kind: str, step_id: str, request: dict) -> None:
        """The job of this step wraps up as a human request (simulating the marker the baton_ws
        terminate decision leaves on the job context)."""
        self.human_requests[(kind, step_id)] = request

    async def run_job(self, ctx, *, retry_decider=None):
        decider = retry_decider if retry_decider is not None else self.retry_decider
        key = (self._kind_of(ctx), ctx.conversation or "_main")
        outcome = await self._execute_once(ctx, key)
        while not ctx.stop_requested and decider is not None and await decider(ctx):
            ctx.format_retry_count += 1
            ctx.stop_reason = None
            ctx.process = None
            ctx.baton_instance = None
            if ctx.job_id is not None:
                await self.store.update_job(ctx.job_id, format_retry_count=ctx.format_retry_count)
            outcome = await self._execute_once(ctx, key)
        return outcome

    async def _execute_once(self, ctx, key):
        rounds = self.scripts.get(key) or [([], "completed")]
        round_spec = rounds.pop(0) if rounds else ([], "completed")
        if isinstance(round_spec, dict):
            texts = round_spec.get("texts", [])
            status = round_spec.get("status", "completed")
            submit_override = round_spec.get("submit", _MISSING)
            script_error_code = round_spec.get("error_code")
            script_exit_code = round_spec.get("exit_code", _MISSING)
            script_error_message = round_spec.get("error_message")
        else:
            texts, status = round_spec
            submit_override = _MISSING
            script_error_code = None
            script_exit_code = _MISSING
            script_error_message = None
        prompt_text = ctx.prompt_blocks[0]["text"] if ctx.prompt_blocks else ""
        self.executions.append(
            {
                "kind": key[0],
                "step": key[1],
                "prompt": prompt_text,
                "prompt_blocks": [dict(block) for block in ctx.prompt_blocks],
                "retry": ctx.format_retry_count,
            }
        )
        # The output-submit simulation: a formatter job POSTs the value before its final message
        # (like a real curl call). submit_value: a plain value, a {step_id: value} dict, or a
        # callable(step_id, prompt_text) -> value; None = the agent never submits (the missing-submit path).
        if self.on_submit is not None and key[0] == "formatter":
            token = self._submit_tokens.get(ctx.job_id)
            if token is None:
                token_match = re.search(r"Authorization: Bearer (\S+)", prompt_text)
                token = token_match.group(1) if token_match is not None else None
                if token is not None:
                    self._submit_tokens[ctx.job_id] = token
            step_key = key[1].removesuffix("__formatter")
            if step_key in self._submit_overrides:
                submit = self._submit_overrides[step_key]
            elif submit_override is not _MISSING:
                submit = submit_override
            elif callable(self.submit_value):
                submit = self.submit_value(key[1], prompt_text)
            elif isinstance(self.submit_value, dict):
                submit = self.submit_value.get(key[1], self.submit_value.get(step_key))
            elif self.submit_value == FakeRunner.AUTO_SUBMIT:
                submit = auto_submit_value(prompt_text)
            else:
                submit = self.submit_value
            if submit is not None and token is not None:
                self.on_submit(token, submit)
        if ctx.job_id is not None:
            await self.store.update_job(ctx.job_id, status="running", started_at=now_ts())
        request = self.human_requests.get(key)
        if request is not None:
            # Human-request wrap-up marker (written on the job context after the baton_ws terminate decision)
            ctx.human_request = dict(request)
        if status == "completed":
            for text in texts:
                await self.store.insert_message(
                    turn_id=ctx.turn_id,
                    session_id=ctx.session_id,
                    message_id=f"m_{ctx.job_id}_{self.store and len(text)}_{id(text)}",
                    role="assistant",
                    origin="agent",
                    content_blocks=[{"type": "text", "text": text}],
                    content_text=text,
                    started_at=now_ts(),
                    ended_at=now_ts(),
                    job_id=ctx.job_id,
                )
        if ctx.job_id is not None:
            await self.store.update_job(
                ctx.job_id,
                status=status,
                exit_code=(
                    (0 if status == "completed" else None)
                    if script_exit_code is _MISSING
                    else script_exit_code
                ),
                error_code=script_error_code,
                error_message=script_error_message,
                finished_at=now_ts(),
            )
        return JobOutcome(status=status)

    @staticmethod
    def _kind_of(ctx) -> str:
        # The kind info lives in the job row; queryable right after the engine creates it (the formatter's
        # conversation carries the __formatter suffix, enough for the tests to distinguish)
        return "formatter" if (ctx.conversation or "").endswith("__formatter") else "step"


async def make_turn(store: Store, session_id: str, turn_id: str) -> None:
    await store.insert_session(session_id=session_id, created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "user input"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
    )


def make_template(**overrides) -> dict:
    body: dict = {
        "name": "t",
        "version": 1,
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "do A",
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {
                "provider": "fake",
                "config": "do B",
                "routing": [{"when": True, "to": "end"}],
            },
        },
    }
    body.update(overrides)
    return body


async def run_engine(store: Store, template: dict, *, prompt_blocks=None) -> dict:
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    engine = Engine(store=store, bus=Bus(), runner=FakeRunner(store), manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=prompt_blocks or [{"type": "text", "text": "user input"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row is not None and row["status"] not in ("pending", "running"), (
        "the turn must reach a terminal state"
    )
    return row


def jobs_of(store: Store, turn_id: str):
    return asyncio.get_event_loop().run_until_complete(store.list_jobs_by_turn(turn_id))


# ---- Sequential advancement / terminal states / auditing ----


@pytest.mark.asyncio
async def test_startup_path_records_first_agent_activation(store) -> None:
    turn_id = new_turn_id()
    await store.insert_session(session_id="cs_startup", created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_startup",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "Start"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        startup_paths=[["a"]],
    )
    runner = FakeRunner(store)
    runner.script("step", "a", (["Done"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_startup",
        template={
            "name": "startup",
            "entry": "a",
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "Run",
                    "routing": [{"when": True, "to": "end"}],
                }
            },
        },
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "Start"}],
        default_provider="fake",
    )

    paths = await store.list_turn_startup_paths(turn_id)
    activations = await store.list_job_activations_by_turn(turn_id)
    assert len(paths) == 1
    assert json.loads(paths[0]["path_json"]) == ["a"]
    assert len(activations) == 1
    assert activations[0]["target_step_id"] == "a"
    assert paths[0]["input_activation_id"] == activations[0]["id"]


@pytest.mark.asyncio
async def test_current_turn_input_only_reaches_starting_agent(store) -> None:
    turn_id = new_turn_id()
    await store.insert_session(session_id="cs_input_scope", created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_input_scope",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "Start this turn"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        startup_paths=[["a"]],
    )
    runner = FakeRunner(store)
    runner.script("step", "a", (["A"], "completed"))
    runner.script("step", "b", (["B"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_input_scope",
        template=make_template(),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "Start this turn"}],
        default_provider="fake",
    )

    prompts = {item["step"]: item["prompt"] for item in runner.executions}
    assert "# Current Turn Input\nStart this turn" in prompts["a"]
    assert "# Current Turn Input" not in prompts["b"]
    assert "Start this turn" not in prompts["b"]


@pytest.mark.asyncio
async def test_original_requirement_deduplicates_same_source_input_and_attachment(store) -> None:
    turn_id = new_turn_id()
    blocks = [
        {"type": "text", "text": "Original request"},
        {"type": "resource_link", "uri": "file:///work/spec.md", "name": "spec.md"},
    ]
    await store.insert_session(session_id="cs_input_dedup", created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_input_dedup",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=blocks,
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        original_requirement_turn_id=turn_id,
        startup_paths=[["a"]],
    )
    runner = FakeRunner(store)
    runner.script("step", "a", (["Done"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_input_dedup",
        template={
            "name": "dedup",
            "entry": "a",
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "Run",
                    "extra_inputs": [ORIGINAL_REQUIREMENT_ARTIFACT],
                }
            },
        },
        workdir="/tmp/x",
        prompt_blocks=blocks,
        default_provider="fake",
    )

    jobs = await store.list_jobs_by_turn(turn_id)
    prompt_blocks = json.loads(jobs[0]["prompt_json"])
    delivered = "\n".join(str(block.get("text", "")) for block in prompt_blocks)
    assert "# Current Turn Input" not in delivered
    assert "# Additional Input: OriginalRequirement\nOriginal request" in delivered
    assert delivered.count("file:///work/spec.md") == 1


@pytest.mark.asyncio
async def test_startup_path_follows_sub_template_to_first_agent(store) -> None:
    turn_id = new_turn_id()
    await store.insert_session(session_id="cs_sub_startup", created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_sub_startup",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "Start"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        startup_paths=[["work"]],
    )
    template = {
        "name": "parent",
        "entry": "work",
        "steps": {
            "work": {
                "type": "sub_template",
                "template_ref": "child",
                "template": {
                    "name": "child",
                    "entry": "write",
                    "steps": {"write": {"provider": "fake", "config": "Write"}},
                },
            }
        },
    }
    engine = Engine(store=store, bus=Bus(), runner=FakeRunner(store), manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_sub_startup",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "Start"}],
        default_provider="fake",
    )

    paths = await store.list_turn_startup_paths(turn_id)
    activations = await store.list_job_activations_by_turn(turn_id)
    child_activation = next(
        activation for activation in activations if activation["target_step_id"] == "work#0#write"
    )
    assert len(paths) == 1
    assert json.loads(paths[0]["path_json"]) == ["work", "work#0#write"]
    assert paths[0]["input_activation_id"] == child_activation["id"]


@pytest.mark.asyncio
async def test_sub_template_call_keeps_turn_input_out_of_shared_materials(store) -> None:
    session_id = "cs_sub_input_scope"
    source_turn_id = new_turn_id()
    turn_id = new_turn_id()
    original_blocks = [
        {"type": "text", "text": "Original request"},
        {"type": "resource_link", "uri": "file:///work/original.md", "name": "original.md"},
    ]
    current_blocks = [
        {"type": "text", "text": "Continue this turn"},
        {"type": "resource_link", "uri": "file:///work/current.md", "name": "current.md"},
    ]
    await store.insert_session(session_id=session_id, created_at=now_ts())
    await store.insert_turn(
        turn_id=source_turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=original_blocks,
        status="completed",
        created_at=now_ts(),
        mode="orchestrated",
        original_requirement_turn_id=source_turn_id,
    )
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=current_blocks,
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        original_requirement_turn_id=source_turn_id,
        startup_paths=[["work"]],
    )
    template = {
        "name": "parent",
        "entry": "work",
        "steps": {
            "work": {
                "type": "sub_template",
                "template_ref": "child",
                "extra_inputs": [ORIGINAL_REQUIREMENT_ARTIFACT],
                "template": {
                    "name": "child",
                    "entry": "write",
                    "steps": {
                        "write": {
                            "provider": "fake",
                            "config": "Write",
                            "extra_inputs": [ORIGINAL_REQUIREMENT_ARTIFACT],
                            "routing": [{"when": True, "to": "review"}],
                        },
                        "review": {"provider": "fake", "config": "Review"},
                    },
                },
            }
        },
    }
    engine = Engine(store=store, bus=Bus(), runner=FakeRunner(store), manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id=session_id,
        template=template,
        workdir="/tmp/x",
        prompt_blocks=current_blocks,
        default_provider="fake",
    )

    jobs = await store.list_jobs_by_turn(turn_id)
    by_step = {job["step_id"]: json.loads(job["prompt_json"]) for job in jobs}
    call_text = by_step["work"][0]["text"]
    write_text = "\n".join(block.get("text", "") for block in by_step["work#0#write"])
    review_text = "\n".join(block.get("text", "") for block in by_step["work#0#review"])
    assert "Original request" in call_text
    assert "Continue this turn" not in call_text
    assert "# Current Turn Input\nContinue this turn" in write_text
    assert "# Additional Input: OriginalRequirement\nOriginal request" in write_text
    assert write_text.count("# Additional Input: OriginalRequirement\nOriginal request") == 1
    assert write_text.count("file:///work/original.md") == 1
    assert write_text.count("file:///work/current.md") == 2
    assert "# Current Turn Input" not in review_text
    assert "Continue this turn" not in review_text
    assert "# Additional Input: OriginalRequirement\nOriginal request" in review_text
    assert review_text.count("# Additional Input: OriginalRequirement\nOriginal request") == 1
    assert review_text.count("file:///work/original.md") == 1
    assert "file:///work/current.md" not in review_text


@pytest.mark.asyncio
async def test_startup_fanout_records_each_first_agent(store) -> None:
    turn_id = new_turn_id()
    await store.insert_session(session_id="cs_fanout_startup", created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_fanout_startup",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "Start"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        startup_paths=[["split"]],
    )
    template = {
        "name": "startup-fanout",
        "entry": "split",
        "steps": {
            "split": {
                "type": "loop_count_detector",
                "watch": "left",
                "limit": 1,
                "mode": "parallel",
                "routing": [{"when": True, "to": ["left", "right"]}],
            },
            "left": {"provider": "fake", "config": "Left"},
            "right": {"provider": "fake", "config": "Right"},
        },
    }
    engine = Engine(store=store, bus=Bus(), runner=FakeRunner(store), manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_fanout_startup",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "Start"}],
        default_provider="fake",
    )

    paths = await store.list_turn_startup_paths(turn_id)
    activations = await store.list_job_activations_by_turn(turn_id)
    activation_by_target = {
        activation["target_step_id"]: activation["id"] for activation in activations
    }
    assert [json.loads(path["path_json"]) for path in paths] == [
        ["split", "left"],
        ["split", "right"],
    ]
    assert [path["input_activation_id"] for path in paths] == [
        activation_by_target["left"],
        activation_by_target["right"],
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("items", [[], ["one"], ["one", "two", "three"]])
@pytest.mark.parametrize("finish_after_loop", [False, True])
async def test_for_each_runs_each_item_once(store, items, finish_after_loop) -> None:
    """The plan runs once and a step after the list runs once, including for an empty list."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.submit_value = {"plan": items}
    runner.script("step", "plan", (["tasks"], "completed"))
    if finish_after_loop:
        runner.script("step", "finish", (["finished"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    template = {
        "name": "items",
        "entry": "plan",
        "steps": {
            "plan": {
                "provider": "fake",
                "config": "frost plum fir elm task",
                "outputs": [
                    {"name": "todos", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [{"when": True, "to": "each"}],
            },
            "each": {
                "type": "for_each",
                "items": "todos",
                "routing": [
                    {"when": [{"output": "has_item", "op": "match", "value": True}], "to": "code"},
                    {
                        "when": [{"output": "has_item", "op": "match", "value": False}],
                        "to": "finish" if finish_after_loop else "end",
                    },
                ],
            },
            "code": {
                "provider": "fake",
                "config": "handle current item",
                "extra_inputs": ["each.item"],
                "extra_input_titles": {"each.item": "Current item"},
                "conversation_scope": "item",
                "routing": [{"when": True, "to": "review"}],
            },
            "review": {
                "provider": "fake",
                "config": "check current item",
                "routing": [{"when": True, "to": "mr"}],
            },
            "mr": {
                "provider": "fake",
                "config": "submit current item",
                "routing": [{"when": True, "to": "each"}],
            },
        },
    }
    if finish_after_loop:
        template["steps"]["finish"] = {
            "provider": "fake",
            "config": "elm shore wind willow result",
            "routing": [{"when": True, "to": "end"}],
        }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "start"}],
        default_provider="fake",
    )
    turn = await store.get_turn(turn_id)
    assert turn["status"] == "completed", (turn.get("error_code"), turn.get("error_message"))
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [job["step_id"] for job in jobs if job["kind"] == "step"] == (
        ["plan"]
        + [part for _ in items for part in ("each", "code", "review", "mr")]
        + ["each"]
        + (["finish"] if finish_after_loop else [])
    )
    prompts = [
        entry["prompt"]
        for entry in runner.executions
        if entry["kind"] == "step" and entry["step"].startswith("item_")
    ]
    assert len(prompts) == len(items)
    assert all(
        f"# Additional Input: Current item\n{json.dumps(value)}" in prompt
        for value, prompt in zip(items, prompts, strict=True)
    )
    code_jobs = [job for job in jobs if job["step_id"] == "code"]
    assert all(
        json.loads(job["inputs_json"])
        == [{"name": "each.item", "present": True, "prompt_title": "Current item"}]
        for job in code_jobs
    )
    assert len({job["conversation"] for job in code_jobs}) == len(items)
    final_index = await store.get_artifact(turn_id, "each.index")
    assert json.loads(final_index["content"]) == len(items)


@pytest.mark.asyncio
@pytest.mark.parametrize("retry_target", ["coding", "get_plan_todos"])
async def test_for_each_uses_input_version_after_merge_request(store, retry_target) -> None:
    """Returning after exhaustion stays exhausted; rewriting the list starts it again."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "get_plan_todos", (["plan"], "completed"), (["plan"], "completed"))
    runner.script("step", "coding", (["code"], "completed"), (["code"], "completed"))
    runner.script("step", "code_review", (["review"], "completed"), (["review"], "completed"))
    runner.script("step", "merge_request", (["retry"], "completed"), (["done"], "completed"))
    mr_calls = 0

    def submit(step_id: str, _prompt: str):
        nonlocal mr_calls
        if step_id == "get_plan_todos__formatter":
            return ["one"]
        if step_id == "merge_request__formatter":
            mr_calls += 1
            return mr_calls == 2
        return None

    runner.submit_value = submit
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    template = {
        "name": "items",
        "entry": "get_plan_todos",
        "steps": {
            "get_plan_todos": {
                "provider": "fake",
                "config": "sage hazel river spring",
                "outputs": [
                    {
                        "name": "todo_list",
                        "format": {"type": "list", "items": {"type": "string"}},
                        "consume": "once",
                    }
                ],
                "routing": [{"when": True, "to": "todo_for_each"}],
            },
            "todo_for_each": {
                "type": "for_each",
                "items": "todo_list",
                "routing": [
                    {
                        "when": [{"output": "has_item", "op": "match", "value": True}],
                        "to": "coding",
                    },
                    {
                        "when": [{"output": "has_item", "op": "match", "value": False}],
                        "to": "merge_request",
                    },
                ],
            },
            "coding": {
                "provider": "fake",
                "config": "encode",
                "extra_inputs": ["todo_for_each.item"],
                "routing": [{"when": True, "to": "code_review"}],
            },
            "code_review": {
                "provider": "fake",
                "config": "review",
                "routing": [{"when": True, "to": "todo_for_each"}],
            },
            "merge_request": {
                "provider": "fake",
                "config": "merge",
                "outputs": [{"name": "mr_done", "format": {"type": "boolean"}}],
                "routing": [
                    {"when": [{"output": "mr_done", "op": "match", "value": True}], "to": "end"},
                    {
                        "when": [{"output": "mr_done", "op": "match", "value": False}],
                        "to": retry_target,
                    },
                ],
            },
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "start"}],
        default_provider="fake",
    )
    turn = await store.get_turn(turn_id)
    assert turn["status"] == "completed", (turn.get("error_code"), turn.get("error_message"))
    jobs = [
        job["step_id"] for job in await store.list_jobs_by_turn(turn_id) if job["kind"] == "step"
    ]
    if retry_target == "coding":
        assert jobs == [
            "get_plan_todos",
            "todo_for_each",
            "coding",
            "code_review",
            "todo_for_each",
            "merge_request",
            "coding",
            "code_review",
            "todo_for_each",
            "merge_request",
        ]
        assert (
            json.loads((await store.get_artifact(turn_id, "todo_for_each.has_item"))["content"])
            is False
        )
    else:
        assert jobs == [
            "get_plan_todos",
            "todo_for_each",
            "coding",
            "code_review",
            "todo_for_each",
            "merge_request",
            "get_plan_todos",
            "todo_for_each",
            "coding",
            "code_review",
            "todo_for_each",
            "merge_request",
        ]
        assert mr_calls == 2


@pytest.mark.asyncio
async def test_for_each_resume_keeps_failed_item_and_snapshot(store) -> None:
    """A failed second item is retried while the first item and plan stay complete."""
    first_turn = new_turn_id()
    await make_turn(store, "cs_e", first_turn)
    template = {
        "name": "items",
        "entry": "plan",
        "on_abnormal_exit": "resume",
        "steps": {
            "plan": {
                "provider": "fake",
                "config": "frost plum fir elm task",
                "outputs": [
                    {"name": "todos", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [{"when": True, "to": "each"}],
            },
            "each": {
                "type": "for_each",
                "items": "todos",
                "routing": [
                    {"when": [{"output": "has_item", "op": "match", "value": True}], "to": "code"},
                    {"when": [{"output": "has_item", "op": "match", "value": False}], "to": "end"},
                ],
            },
            "code": {
                "provider": "fake",
                "config": "handle",
                "extra_inputs": ["each.item"],
                "routing": [{"when": True, "to": "each"}],
            },
        },
    }
    runner = FakeRunner(store)
    runner.script("step", "plan", (["tasks"], "completed"))
    runner.script("step", "code", (["first done"], "completed"), ([], "failed"))
    runner.submit_value = {"plan": ["one", "two"]}
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    await engine.run_turn(
        turn_id=first_turn,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "start"}],
        default_provider="fake",
    )
    assert (await store.get_turn(first_turn))["status"] == "failed"
    assert json.loads((await store.get_artifact(first_turn, "each.index"))["content"]) == 1
    # A run started before artifact versions existed must keep its position.
    snapshot = await store.get_artifact(first_turn, "each.snapshot")
    legacy_snapshot = json.loads(snapshot["content"])
    legacy_snapshot.pop("version")
    await store.upsert_artifact(
        turn_id=first_turn,
        session_id="cs_e",
        name="each.snapshot",
        job_id=snapshot["job_id"],
        content=json.dumps(legacy_snapshot),
        formatted=False,
        format_json=None,
        update_mode="overwrite",
        consume="always",
        created_at=now_ts(),
    )

    second_turn = new_turn_id()
    await store.insert_turn(
        turn_id=second_turn,
        session_id="cs_e",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="items",
        template_json=json.dumps(template),
        resumed_from=first_turn,
    )
    resumed_runner = FakeRunner(store)
    resumed_runner.script("step", "code", (["second done"], "completed"))
    resumed_engine = Engine(store=store, bus=Bus(), runner=resumed_runner, manager=None)
    await resumed_engine.run_turn(
        turn_id=second_turn,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        default_provider="fake",
        resume_plan=ResumePlan(start_step="code", template=template),
    )
    assert (await store.get_turn(second_turn))["status"] == "completed"
    assert [
        job["step_id"]
        for job in await store.list_jobs_by_turn(second_turn)
        if job["kind"] == "step"
    ] == ["code", "each"]
    assert '"two"' in resumed_runner.executions[0]["prompt"]
    assert json.loads((await store.get_artifact(second_turn, "each.index"))["content"]) == 2


@pytest.mark.asyncio
async def test_linear_flow_completes_with_default_response(store) -> None:
    """Sequential advancement: a -> b -> successful wrap-up; the default reply = the last executed step's output."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["A of output"], "completed"))
    runner.script("step", "b", (["B of output"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template()
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "user input"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["response_text"] == "B of output"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [(j["step_id"], j["seq"], j["status"]) for j in jobs] == [
        ("a", 1, "completed"),
        ("b", 2, "completed"),
    ]

    # inputs either (no implicit previous-output section since the dataflow upgrade) —
    # a's output lives in the built-in entry (a.step_response), readable without declaration
    assert runner.executions[0]["prompt"] == (
        "# Current Turn Input\nuser input\n\n# What You Are To Do\ndo A"
    )
    assert runner.executions[1]["prompt"] == (
        "# Current Turn Input\nuser input\n\n# What You Are To Do\ndo B"
    )
    auto = await store.get_artifact(turn_id, "a.step_response")
    assert auto is not None and auto["content"] == "A of output" and auto["consume"] == "always"
    # Transition auditing: one row per job terminal state (query the audit table directly)
    async with store._conn.execute(  # noqa: SLF001 - test direct access to the audit table
        "SELECT step_id, matched, next_step_id FROM job_transitions WHERE turn_id = ? ORDER BY id",
        (turn_id,),
    ) as cursor:
        rows = await cursor.fetchall()
    assert [tuple(row) for row in rows] == [("a", 0, "b"), ("b", 0, None)]


@pytest.mark.asyncio
async def test_completed_turn_deletes_chunk_events(store) -> None:
    """Issue #331: the engine's terminal-state write deletes the turn's message_chunk
    events; the podium-generated final_response event survives."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    await store.insert_event(
        event_id="ev_ck_engine",
        turn_id=turn_id,
        session_id="cs_e",
        event="message_chunk",
        ts=now_ts(),
        payload={
            "frame": "event",
            "protocol": 1,
            "event": "message_chunk",
            "event_id": "ev_ck_engine",
            "ts": now_ts(),
            "data": {"message_id": "m1", "delta_text": "hi"},
        },
    )
    runner = FakeRunner(store)
    runner.script("step", "a", (["A of output"], "completed"))
    runner.script("step", "b", (["B of output"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=make_template(),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "user input"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert await store.list_recent_message_chunks(turn_id, limit=10) == []
    events = await store.get_events(turn_id)
    names = [event["event"] for event in events]
    assert "final_response" in names
    assert "message_chunk" not in names


@pytest.mark.asyncio
async def test_marker_condition_routes(store) -> None:
    """Conditional branching: output.verdict hits different branches."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script(
        "step", "review", (["marsh fern blue dune\nVERDICT: requires changes"], "completed")
    )
    runner.script("step", "fix", (["fix completed\nVERDICT: approve"], "completed"))
    runner.script("step", "final", (["delivery"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    runner.submit_value = {"review": "requires changes", "fix": "approve"}
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": {
                "provider": "fake",
                "config": "review",
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                        "to": "fix",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
            "fix": {
                "provider": "fake",
                "config": "fix",
                "extra_inputs": ["review.step_response"],
                "extra_input_titles": {"review.step_response": "Review result"},
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "approve"}],
                        "to": "final",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
            "final": {"provider": "fake", "config": "finalize"},
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [(j["step_id"], j["kind"]) for j in jobs] == [
        ("review", "step"),
        ("review", "formatter"),
        ("fix", "step"),
        ("fix", "formatter"),
        ("final", "step"),
    ]
    # Both steps write the entry named verdict (overwrite): the last write wins; the routing is proven
    # by the job sequence (review -> fix -> final) and the fix step reads the review output
    # via the built-in entry (review.step_response)
    artifact = await store.get_artifact(turn_id, "verdict")
    assert json.loads(artifact["content"]) == "approve"
    assert (
        "# Additional Input: Review result\nmarsh fern blue dune" in runner.executions[2]["prompt"]
    )


@pytest.mark.asyncio
async def test_loop_check_step_routes_to_manual_at_limit(store) -> None:
    """The loop check (#134 §4.4): an explicit condition step watches the review iteration count;
    below the limit the loop continues, at the limit the flow goes to the manual step.

    Replaces the removed per-rule max_loops semantics (Issue #132): the guard
    is a visible step whose Result routes like any other result."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "review", (["V1"], "completed"), (["V2"], "completed"))
    runner.script("step", "manual", (["human oak wind lake thorn"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    runner.submit_value = {"review": "requires changes"}
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": {
                "provider": "fake",
                "config": "review",
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                        "to": "loop_check",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
            # Loop-count detector (Issue #137): flat watch/limit, the built-in boolean
            # entry `loop` — routing conditions are boolean atoms on it (v4)
            "loop_check": {
                "type": "loop_count_detector",
                "watch": "review",
                "limit": 2,
                "routing": [
                    {"when": [{"output": "loop", "op": "match", "value": False}], "to": "review"},
                    {"when": [{"output": "loop", "op": "match", "value": True}], "to": "manual"},
                ],
            },
            "manual": {"provider": "fake", "config": "human report"},
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)

    assert [(j["step_id"], j["kind"], j["status"]) for j in jobs] == [
        ("review", "step", "completed"),
        ("review", "formatter", "completed"),
        ("loop_check", "step", "completed"),
        ("review", "step", "completed"),
        ("review", "formatter", "completed"),
        ("loop_check", "step", "completed"),
        ("manual", "step", "completed"),
    ]
    # The detector materializes its two built-in entries: step_response (the
    # executor output text "true"/"false") and the boolean loop (the last check reached the limit)
    assert (await store.get_artifact(turn_id, "loop_check.step_response"))["content"] == "true"
    assert json.loads((await store.get_artifact(turn_id, "loop_check.loop"))["content"]) is True
    # The detector's jobs are engine-side evaluations (provider=loop_count_detector)
    checks = [j for j in jobs if j["step_id"] == "loop_check"]
    assert all(j["provider"] == "loop_count_detector" for j in checks)


def verdict_review_step(targets_check: str = "loop_check") -> dict:
    """Verdict review step."""
    return {
        "provider": "fake",
        "config": "review",
        "outputs": [
            {
                "name": "verdict",
                "format": {"type": "enum", "values": ["approve", "requires changes"]},
            }
        ],
        "routing": [
            {
                "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                "to": targets_check,
            },
            {"when": "otherwise", "to": "end"},
        ],
    }


def detector_step(watch: str, limit: int, false_to: str, true_to: Any) -> dict:
    """Detector step."""
    return {
        "type": "loop_count_detector",
        "watch": watch,
        "limit": limit,
        "routing": [
            {"when": [{"output": "loop", "op": "match", "value": False}], "to": false_to},
            {"when": [{"output": "loop", "op": "match", "value": True}], "to": true_to},
        ],
    }


def audit_resets(audits: list[dict]) -> list[dict]:
    """Audit resets."""
    collected: list[dict] = []
    for row in audits:
        detail = json.loads(row["detail_json"])
        collected.extend(detail.get("resets") or [])
    return collected


@pytest.mark.asyncio
async def test_loop_detector_auto_reset_restarts_counting(store) -> None:
    """Test that loop detector auto reset restarts counting."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "review", *([(["R"], "completed")] * 5))
    runner.script("step", "manual", (["human maple orchid sun harbor"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    submits = iter(
        ["requires changes", "requires changes", "requires changes", "requires changes", "approve"]
    )
    runner.submit_value = lambda step_id, prompt: next(submits)
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": verdict_review_step(),
            "loop_check": detector_step("review", 2, "review", "manual"),
            "manual": {
                "provider": "fake",
                "config": "human handle",
                "routing": [{"when": "otherwise", "to": "review"}],
            },
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)

    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("review", 1),
        ("loop_check", 1),
        ("review", 2),
        ("loop_check", 2),
        ("manual", 1),
        ("review", 3),
        ("loop_check", 3),
        ("review", 4),
        ("loop_check", 4),
        ("manual", 2),
        ("review", 5),
    ]
    audits = await store.list_job_transitions_by_turn(turn_id)
    assert audit_resets(audits) == [
        {"detector": "loop_check", "watch": "review", "base": 2, "kind": "auto"},
        {"detector": "loop_check", "watch": "review", "base": 4, "kind": "auto"},
    ]

    check_jobs = [j for j in jobs if j["step_id"] == "loop_check" and j["kind"] == "step"]
    third_prompt = json.loads(check_jobs[2]["prompt_json"])[0]["text"]
    assert "ran 1 times this turn" in third_prompt and "(total 3)" in third_prompt


@pytest.mark.asyncio
async def test_loop_detector_false_detour_keeps_counting(store) -> None:
    """Test that loop detector false detour keeps counting."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "review", (["R1"], "completed"), (["R2"], "completed"))
    runner.script("step", "other", (["oak rose cloud leaf"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    submits = iter(["requires changes", "requires changes"])
    runner.submit_value = lambda step_id, prompt: next(submits)
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": verdict_review_step(),
            "loop_check": detector_step("review", 2, "other", "end"),
            "other": {
                "provider": "fake",
                "config": "oak rose cloud leaf",
                "routing": [{"when": "otherwise", "to": "review"}],
            },
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)

    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("review", 1),
        ("loop_check", 1),
        ("other", 1),
        ("review", 2),
        ("loop_check", 2),
    ]
    audits = await store.list_job_transitions_by_turn(turn_id)

    assert audit_resets(audits) == [
        {"detector": "loop_check", "watch": "review", "base": 2, "kind": "auto"}
    ]


@pytest.mark.asyncio
async def test_loop_detector_true_back_to_watch_no_reset(store) -> None:
    """Test that loop detector true back to watch no reset."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script(
        "step", "review", (["R1"], "completed"), (["R2"], "completed"), (["R3"], "completed")
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    submits = iter(["requires changes", "requires changes", "approve"])
    runner.submit_value = lambda step_id, prompt: next(submits)
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": verdict_review_step(),
            "loop_check": detector_step("review", 2, "review", "review"),
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)

    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("review", 1),
        ("loop_check", 1),
        ("review", 2),
        ("loop_check", 2),
        ("review", 3),
    ]
    assert audit_resets(await store.list_job_transitions_by_turn(turn_id)) == []


@pytest.mark.asyncio
async def test_loop_detector_true_fanout_with_watch_no_reset(store) -> None:
    """Test that loop detector true fanout with watch no reset."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script(
        "step", "review", (["R1"], "completed"), (["R2"], "completed"), (["R3"], "completed")
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    submits = iter(["requires changes", "requires changes", "approve"])
    runner.submit_value = lambda step_id, prompt: next(submits)
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": verdict_review_step(),
            "loop_check": detector_step("review", 2, "review", ["split", "review"]),
            "split": {"provider": "fake", "config": "meadow frost pine forest"},
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)

    assert sorted((j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step") == sorted(
        [
            ("review", 1),
            ("loop_check", 1),
            ("review", 2),
            ("loop_check", 2),
            ("review", 3),
            ("split", 1),
        ]
    )
    assert audit_resets(await store.list_job_transitions_by_turn(turn_id)) == []


@pytest.mark.asyncio
async def test_explicit_reset_restarts_round(store) -> None:
    """Test that explicit reset restarts round."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "review", *([(["R"], "completed")] * 4))
    runner.script("step", "manual", (["finalize"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    submits = iter(["obsolete", "requires changes", "requires changes", "requires changes"])
    runner.submit_value = lambda step_id, prompt: next(submits)
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": {
                "provider": "fake",
                "config": "review",
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {
                            "type": "enum",
                            "values": ["obsolete", "requires changes", "approve"],
                        },
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "obsolete"}],
                        "to": "scrap",
                    },
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                        "to": "loop_check",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
            "loop_check": detector_step("review", 3, "review", "manual"),
            "scrap": {
                "provider": "fake",
                "config": "sun frost fog vale",
                "routing": [{"when": "otherwise", "to": "review", "reset": True}],
            },
            "manual": {
                "provider": "fake",
                "config": "human handle",
                "routing": [{"when": "otherwise", "to": "end"}],
            },
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)

    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("review", 1),
        ("scrap", 1),
        ("review", 2),
        ("loop_check", 1),
        ("review", 3),
        ("loop_check", 2),
        ("review", 4),
        ("loop_check", 3),
        ("manual", 1),
    ]
    audits = await store.list_job_transitions_by_turn(turn_id)

    assert audit_resets(audits) == [
        {"detector": "loop_check", "watch": "review", "base": 1, "kind": "explicit"},
        {"detector": "loop_check", "watch": "review", "base": 4, "kind": "auto"},
    ]


@pytest.mark.asyncio
async def test_no_transition_fails(store) -> None:
    """Nothing hits and there is no otherwise -> turn failed(no_transition)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["output"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    runner.submit_value = {"a": "requires changes"}
    template = {
        "name": "t",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "v",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {"when": [{"output": "v", "op": "match", "value": "approve"}], "to": "end"}
                ],
            }
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "no_transition"
    assert row["response_text"] is None  # the reply is always empty on failure terminals


@pytest.mark.asyncio
async def test_failed_job_closes_mechanically_with_own_error_code(store) -> None:
    """A failed job never enters routing (the three-case model, #134 §4.3): the turn closes
    failed carrying the job's own error code (the message points at the real cause)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e2", turn_id)
    runner = FakeRunner(store)
    runner.script(
        "step", "a", {"texts": [], "status": "failed", "error_code": "startup_check_failed"}
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template()
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e2",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "startup_check_failed"
    assert "step a failed (startup_check_failed)" in (
        row["error_message"] or ""
    ) and "the orchestration stops (failures bypass routing)" in (row["error_message"] or "")
    # No routing happened for the failed job (no audit row of step a)
    async with store._conn.execute(  # noqa: SLF001
        "SELECT step_id FROM job_transitions WHERE turn_id = ?", (turn_id,)
    ) as cursor:
        assert await cursor.fetchall() == []


@pytest.mark.asyncio
async def test_business_termination_is_a_result_value(store) -> None:
    """Test that business termination is a result value."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "verify", (["cliff bay rose lake approve"], "completed"))
    runner.script(
        "step", "wrapup", (["grove coral jade maple human teal ash marsh fir"], "completed")
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    runner.submit_value = {"verify": "moss vale linden ash approve"}
    template = {
        "name": "t",
        "entry": "verify",
        "final_response": {"artifact": "wrapup.step_response"},
        "steps": {
            "verify": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "v",
                        "format": {
                            "type": "enum",
                            "values": ["approve", "moss vale linden ash approve"],
                        },
                    }
                ],
                "routing": [
                    {"when": [{"output": "v", "op": "match", "value": "approve"}], "to": "end"},
                    {
                        "when": [
                            {"output": "v", "op": "match", "value": "moss vale linden ash approve"}
                        ],
                        "to": "wrapup",
                    },
                ],
            },
            "wrapup": {
                "provider": "fake",
                "config": "finalize",
            },
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["response_text"] == "grove coral jade maple human teal ash marsh fir"


@pytest.mark.asyncio
async def test_failed_job_never_routes_even_with_tables_declared(store) -> None:
    """A failed job does not enter routing even when the step declares routing tables: the
    declared branch never fires (the manual step stays unexecuted); the turn closes failed."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", ([], "failed"))
    runner.script("step", "manual", (["failure report"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = {
        "name": "t",
        "entry": "a",
        "steps": {
            # A declared routing table must not rescue a failed job (v3: no status routing)
            "a": {"provider": "fake", "config": "c", "routing": [{"when": True, "to": "manual"}]},
            "manual": {"provider": "fake", "config": "report"},
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "step_failed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["a"]
    assert jobs[0]["status"] == "failed"

    # An errored terminal step (no tables) also closes failed mechanically (not "error")
    turn_id2 = new_turn_id()
    await make_turn(store, "cs_e2", turn_id2)
    runner2 = FakeRunner(store)
    runner2.script("step", "a", ([], "error"))
    engine2 = Engine(store=store, bus=Bus(), runner=runner2, manager=None)
    await engine2.run_turn(
        turn_id=turn_id2,
        session_id="cs_e2",
        template=make_template(steps={"a": {"provider": "fake", "config": "c"}}),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row2 = await store.get_turn(turn_id2)
    assert row2["status"] == "failed"
    assert row2["error_code"] == "step_error"
    assert row2["response_text"] is None


# ---- Human-request wrap-up (terminate) ----


@pytest.mark.asyncio
async def test_human_request_terminate_closes_turn_with_question(store) -> None:
    """A human request wrapping up per terminate: the turn's terminal state = completed + stop_reason=
    human_request (no error code), the reply = the question text, and no later steps execute."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    # The agent produced no output after receiving the terminate error code (observed: opencode's behavior)
    runner.script("step", "a", ([], "completed"))
    runner.script("step", "b", (["B of output"], "completed"))
    runner.human_request(
        "step",
        "a",
        {
            "request_id": "hr_1",
            "kind": "question",
            "title": "please confirm database type",
            "description": "PostgreSQL or MySQL",
            "action": "terminate",
        },
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=make_template(),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["stop_reason"] == "human_request"
    assert row["error_code"] is None
    # The reply = the question text (composed from the title and body in the event)
    assert row["response_text"] == "please confirm database type\nPostgreSQL or MySQL"
    # The flow stops at the asking step: later steps do not execute
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["a"]
    # Abnormal-wrap-up marker: completed + stop_reason=human_request also counts as an abnormal wrap-up
    assert classify_turn_exit(row) == "human_request"


@pytest.mark.asyncio
async def test_human_request_terminate_reply_prefers_assistant_question(store) -> None:
    """The agent wrote the question into its own final reply -> that reply is used directly (no composition)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        (["pond pond mist meadow:PostgreSQL or MySQL, please confirm"], "completed"),
    )
    runner.human_request(
        "step",
        "a",
        {
            "request_id": "hr_1",
            "kind": "question",
            "title": "please confirm database type",
            "description": "PostgreSQL or MySQL",
            "action": "terminate",
        },
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=make_template(),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["stop_reason"] == "human_request"
    assert row["response_text"] == "pond pond mist meadow:PostgreSQL or MySQL, please confirm"


@pytest.mark.asyncio
async def test_human_request_terminate_wins_over_failed_job(store) -> None:
    """The human-request wrap-up takes precedence over the job's failure status: when the agent crashes
    after the terminate error code (the job is recorded failed), the question is still delivered — the turn
    wraps up as completed + stop_reason=human_request, not as a failure."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", ([], "failed"))
    runner.human_request(
        "step",
        "a",
        {
            "request_id": "hr_1",
            "kind": "question",
            "title": "please confirm database type",
            "description": "PostgreSQL or MySQL",
            "action": "terminate",
        },
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=make_template(),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["stop_reason"] == "human_request"
    assert row["error_code"] is None
    assert row["response_text"] == "please confirm database type\nPostgreSQL or MySQL"
    # The job itself is still a failure (reconciliation records it truthfully); the flow stops at the asking step
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [(j["step_id"], j["status"]) for j in jobs] == [("a", "failed")]
    # No transition evaluation happened (not wrapped up as "no matching rule")
    async with store._conn.execute(  # noqa: SLF001 - test direct access to the audit table
        "SELECT step_id FROM job_transitions WHERE turn_id = ?", (turn_id,)
    ) as cursor:
        assert await cursor.fetchall() == []


@pytest.mark.asyncio
async def test_human_request_terminate_ignores_final_response(store) -> None:
    """A template with final_response still delivers the question text on a human-request wrap-up
    (not the artifact). The asking step did not achieve its goal (the output is only the question), so no artifact is written."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["plan body"], "completed"))
    runner.human_request(
        "step",
        "a",
        {
            "request_id": "hr_1",
            "kind": "question",
            "title": "please confirm database type",
            "description": "PostgreSQL or MySQL",
            "action": "terminate",
        },
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "do A",
                "outputs": [{"name": "plan", "format": "origin"}],
            }
        },
        final_response={"artifact": "plan"},
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["stop_reason"] == "human_request"
    # The reply is the question text, not the artifact
    assert row["response_text"] == "please confirm database type\nPostgreSQL or MySQL"
    # The asking step did not achieve its goal -> no artifact is written (the artifact is not this run's deliverable)
    assert await store.get_artifact(turn_id, "plan") is None


# ---- Contract extraction and format-retry reruns ----


@pytest.mark.asyncio
async def test_format_retry_rerun_then_pass(store, monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing submit -> the formatter job reruns (the correction prompt delivered incrementally + prompt_history) -> the second round submits and passes."""
    positions: list[_JobPosition] = []
    original_reserve = _JobPosition.reserve

    def record_reservation(position: _JobPosition, step_id: str) -> Any:
        positions.append(position)
        return original_reserve(position, step_id)

    monkeypatch.setattr(_JobPosition, "reserve", record_reservation)
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["original reply"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None, submit_grace_seconds=0.1)
    runner.on_submit = engine.resolve_output_submit

    # The first formatter round misses the submit; the rerun (whose prompt is the correction hint) submits the value
    def submit_after_missing_first_round(_step_id: str, prompt: str) -> str | None:
        position = positions[-1]
        if "[Existing Task Output]" in prompt:
            assert position.seq == 2
            assert position.step_id == "a"
            position.seq = 8
            position.step_id = "later"
            return None
        assert position.seq == 8
        assert position.step_id == "later"
        position.seq = 2
        position.step_id = "a"
        return "approve"

    runner.submit_value = submit_after_missing_first_round
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "v",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {"when": [{"output": "v", "op": "match", "value": "approve"}], "to": "b"}
                ],
            },
            "b": {"provider": "fake", "config": "do B"},
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["kind"] == "step" and jobs[0]["format_retry_count"] == 0
    assert jobs[1]["kind"] == "formatter" and jobs[1]["format_retry_count"] == 1
    # The extracted value lands in the artifacts table and drives the transition
    artifact = await store.get_artifact(turn_id, "v")
    assert json.loads(artifact["content"]) == "approve"
    # The rerun is the same formatter job (no new row): a's iteration is unchanged
    assert [(j["step_id"], j["kind"]) for j in jobs] == [
        ("a", "step"),
        ("a", "formatter"),
        ("b", "step"),
    ]
    # The correction prompt is delivered incrementally: the formatter's second-round prompt = the correction prompt
    fmt_executions = [e for e in runner.executions if e["kind"] == "formatter"]
    assert fmt_executions[1]["prompt"].startswith("You have not submitted the formatted result")
    retry_hint = fmt_executions[1]["prompt_blocks"][-1]["text"]
    assert "* Job number in this turn: 2" in retry_hint
    assert "* Previous job in this turn: a" in retry_hint
    assert "* Job number in this turn: 8" not in retry_hint
    assert "* Previous job in this turn: later" not in retry_hint
    # prompt_history_json of the formatter job records the correction prompt
    history = json.loads(jobs[1]["prompt_history_json"])
    assert history == [SUBMIT_MISSING_HINT]


@pytest.mark.asyncio
async def test_step_and_formatter_environment_hint(store) -> None:
    """The environment hint on orchestration jobs: the step job's delivered blocks end with
    the hint, whose provider is the step-resolved one (differing from the turn-level default)
    and whose step line carries the step id; the formatter job's prompt_json is the block list
    (the formatter text + the hint), the shape aligned with the step jobs by the injection."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_hint", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["original reply"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None, submit_grace_seconds=0.1)
    runner.on_submit = engine.resolve_output_submit
    # Submit on the first round: no rerun, the formatter job keeps its initial prompt
    runner.submit_value = lambda step_id, prompt: "approve"
    template = make_template(
        steps={
            "a": {
                # The step-level provider differs from the turn-level default: the hint takes the step-resolved one
                "provider": "fake2",
                "config": "c",
                "outputs": [
                    {
                        "name": "v",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {"when": [{"output": "v", "op": "match", "value": "approve"}], "to": "b"}
                ],
            },
            "b": {"provider": "fake", "config": "do B"},
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_hint",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    assert (await store.get_turn(turn_id))["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # Step job: the four-section text block first, the hint last (provider = step-level, step line rendered)
    step_blocks = json.loads(jobs[0]["prompt_json"])
    assert step_blocks[0]["type"] == "text" and step_blocks[0]["text"].startswith(
        "# Current Turn Input"
    )
    assert step_blocks[-2]["text"] == f"{ENV_HINT_HEADER}\n{ASYNC_WORK_RULE}"
    hint = step_blocks[-1]
    assert "managed by Conductor" in hint["text"] and "fake2" in hint["text"]
    assert "* Current step: a" in hint["text"]
    assert f"TurnId for this turn: {turn_id}" in hint["text"]
    assert jobs[0]["seq"] == 1
    assert "* Job number in this turn: 1" in hint["text"]
    assert "* Previous job in this turn:" not in hint["text"]
    # Formatter job: prompt_json is the block list = the formatter text block + the hint (step line = the owning step)
    fmt_blocks = json.loads(jobs[1]["prompt_json"])
    assert fmt_blocks[0]["type"] == "text" and "[Existing Task Output]" in fmt_blocks[0]["text"]
    assert fmt_blocks[-2]["text"] == f"{ENV_HINT_HEADER}\n{ASYNC_WORK_RULE}"
    assert "* Current step: a" in fmt_blocks[-1]["text"]
    assert "Current SessionId: cs_hint" in fmt_blocks[-1]["text"]
    assert jobs[1]["seq"] == 2
    assert "* Job number in this turn: 2" in fmt_blocks[-1]["text"]
    assert jobs[0]["seq"] == jobs[1]["seq"] - 1
    assert f"* Previous job in this turn: {jobs[0]['step_id']}" in fmt_blocks[-1]["text"]
    # The next step uses the immediately preceding formatter row from the same turn.
    next_step_blocks = json.loads(jobs[2]["prompt_json"])
    assert jobs[1]["seq"] == jobs[2]["seq"] - 1
    assert f"* Job number in this turn: {jobs[2]['seq']}" in next_step_blocks[-1]["text"]
    assert f"* Previous job in this turn: {jobs[1]['step_id']}" in next_step_blocks[-1]["text"]


@pytest.mark.asyncio
async def test_fixed_tenth_job_uses_ninth_job_step_id(store: Store) -> None:
    """The tenth job of the third turn reads fix_problem from the ninth saved job."""
    session_id = "cs_fixed_job_position"
    turn_ids = [new_turn_id() for _ in range(3)]
    await store.insert_session(session_id=session_id, created_at=now_ts())
    for index, turn_id in enumerate(turn_ids):
        await store.insert_turn(
            turn_id=turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": f"turn {index + 1}"}],
            status="pending" if index == 2 else "completed",
            created_at=now_ts(),
            mode="orchestrated",
        )

    current_turn_id = turn_ids[2]
    for seq in range(1, 10):
        await store.insert_job(
            job_id=new_job_id(),
            turn_id=current_turn_id,
            session_id=session_id,
            kind="step",
            step_id="fix_problem" if seq == 9 else f"saved_step_{seq}",
            iteration=1,
            seq=seq,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            prompt_json="[]",
            status="completed",
            created_at=now_ts(),
        )

    current_step = "fix_problem#2#write_code"
    runner = FakeRunner(store)
    runner.script("step", current_step, (["done"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=current_turn_id,
        session_id=session_id,
        template={
            "name": "fixed-position",
            "version": 1,
            "entry": current_step,
            "steps": {current_step: {"provider": "fake", "config": "continue"}},
        },
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        default_provider="fake",
    )

    jobs = await store.list_jobs_by_turn(current_turn_id)
    assert [(job["seq"], job["step_id"]) for job in jobs[-2:]] == [
        (9, "fix_problem"),
        (10, current_step),
    ]
    hint = json.loads(jobs[-1]["prompt_json"])[-1]["text"]
    assert "* Turn number in this session: 3\n" in hint
    assert "* Job number in this turn: 10\n" in hint
    assert "* Previous job in this turn: fix_problem\n" in hint


@pytest.mark.asyncio
async def test_format_retry_exhausted_output_format_error(store) -> None:
    """Budget exhausted (format_retries=0) -> job failed(output_format_error); no rule -> turn failed."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["shore meadow rose cedar with mark"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None, submit_grace_seconds=0.1)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "format_retries": 0,
                "outputs": [{"name": "v", "format": {"type": "enum", "values": ["approve"]}}],
            }
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # The formatter job fails: no submit arrived within the budget (format_retries=0)
    assert jobs[1]["kind"] == "formatter"
    assert jobs[1]["status"] == "failed"
    assert jobs[1]["error_code"] == "output_format_error"
    assert jobs[1]["format_retry_count"] == 0


@pytest.mark.asyncio
async def test_contract_requirement_appended(store) -> None:
    """The unified outputs model: the step prompt no longer carries any contract text (the structured
    result arrives by submit); the formatter prompt carries the schema description and the submit API."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["ok"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    runner.submit_value = {"a": "approve"}
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "do A",
                "outputs": [
                    {
                        "name": "v",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                        "routing": [{"when": "approve", "to": "end"}],
                    }
                ],
            }
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    step_prompt = runner.executions[0]["prompt"]
    assert "pond olive cliff sand" not in step_prompt
    assert "VERDICT" not in step_prompt
    # The formatter prompt carries the schema description and the submit endpoint + token
    fmt_prompt = runner.executions[1]["prompt"]
    assert "The format requirement is:" in fmt_prompt
    assert "one of the following enum values: approve, requires changes" in fmt_prompt
    assert "POST /api/internal/output-submit" in fmt_prompt
    assert "Authorization: Bearer " in fmt_prompt


@pytest.mark.asyncio
async def test_artifact_overwrite_and_extra_inputs(store) -> None:
    """The built-in entry's raw write (overwrite) + a non-adjacent step reading through extra_inputs."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["full plan PLAN"], "completed"))
    runner.script("step", "b", (["review"], "completed"))
    runner.script("step", "c", (["teal violet sky pine completed"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "plan",
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {
                "provider": "fake",
                "config": "review",
                "routing": [{"when": True, "to": "c"}],
            },
            "c": {
                "provider": "fake",
                "config": "teal violet sky pine",
                "extra_inputs": ["a.step_response"],
                "extra_input_titles": {"a.step_response": "Approved plan"},
            },
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    artifact = await store.get_artifact(turn_id, "a.step_response")
    assert artifact["content"] == "full plan PLAN"
    assert artifact["formatted"] == 0
    # Step c receives the full plan text under its configured heading. The
    # executions sequence is a, b, c (executions[2] is c).
    c_prompt = runner.executions[2]["prompt"]
    assert "# Additional Input: Approved plan\nfull plan PLAN" in c_prompt
    c_job = next(job for job in await store.list_jobs_by_turn(turn_id) if job["step_id"] == "c")
    assert json.loads(c_job["inputs_json"]) == [
        {"name": "a.step_response", "present": True, "prompt_title": "Approved plan"}
    ]


@pytest.mark.asyncio
async def test_artifact_append_accumulates(store) -> None:
    """Append mode: accumulates with the authoritative separator, and the reader gets every round."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["first round"], "completed"), (["second round"], "completed"))
    runner.script("step", "b", (["read"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    log_submits = iter(["first round", "second round"])
    verdict_submits = iter(["requires changes", "approve"])

    def take_submit(step_id, prompt):

        if "a string" in prompt:
            return next(log_submits)
        return next(verdict_submits)

    runner.submit_value = take_submit
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {"name": "log", "format": {"type": "string"}, "update_mode": "append"},
                    {
                        "name": "v",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    },
                ],
                "routing": [
                    {
                        "when": [{"output": "v", "op": "match", "value": "requires changes"}],
                        "to": "a",
                    },
                    {"when": [{"output": "v", "op": "match", "value": "approve"}], "to": "b"},
                ],
            },
            "b": {"provider": "fake", "config": "read", "extra_inputs": ["log"]},
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    artifact = await store.get_artifact(turn_id, "log")
    # A formatted entry's value lands as its JSON text; append accumulates round by round
    assert artifact["content"] == '"first round"\n\n---\n\n"second round"'
    b_prompt = runner.executions[6]["prompt"]
    assert '"first round"\n\n---\n\n"second round"' in b_prompt


@pytest.mark.asyncio
async def test_formatter_formats_artifact(store) -> None:
    """A declared format: the formatter job (slot <step>__formatter) produces the JSON-text artifact."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["original output"], "completed"))
    runner.script("step", "b", (["under birch harbor birch orchid"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    runner.submit_value = {"a": "approve"}
    template = make_template(
        formatter={"provider": "cheap"},
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "out",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {"provider": "fake", "config": "under birch harbor birch orchid"},
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [(j["kind"], j["step_id"], j["conversation"], j["provider"]) for j in jobs] == [
        ("step", "a", "a", "fake"),
        ("formatter", "a", "a__formatter", "cheap"),
        ("step", "b", "b", "fake"),
    ]
    artifact = await store.get_artifact(turn_id, "out")
    assert artifact["formatted"] == 1
    assert json.loads(artifact["content"]) == "approve"
    assert json.loads(artifact["format_json"]) == {
        "type": "enum",
        "values": ["approve", "requires changes"],
    }


@pytest.mark.asyncio
async def test_formatter_failure_is_output_format_error(store) -> None:
    """The formatter exhausted (format_retries=0, no submit) -> turn failed(output_format_error)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["original output"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None, submit_grace_seconds=0.1)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "format_retries": 0,
                "outputs": [{"name": "out", "format": {"type": "enum", "values": ["approve"]}}],
            }
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "output_format_error"
    assert "out" in row["error_message"]
    # No bad value is written into the artifact
    assert await store.get_artifact(turn_id, "out") is None


@pytest.mark.asyncio
async def test_artifact_overflow(store) -> None:
    """Artifact content over 2 MiB -> turn failed(artifact_overflow)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["character" * (2 * 1024 * 1024 + 1)], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "big", "format": "origin"}],
            }
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "artifact_overflow"
    jobs = await store.list_jobs_by_turn(turn_id)
    step_job = next(job for job in jobs if job["step_id"] == "a")
    # The overflow landed on the built-in step_response write after the agent
    # finished: the flag records the goal-not-reached fact for the resume
    # judgment (the completed row must not read as a reached goal)
    assert step_job["status"] == "completed"
    assert step_job["exit_code"] == 0
    assert step_job["output_failed"] == 1
    view = await job_api_view(store, step_job)
    assert view["execution_data_ready"] is False


@pytest.mark.asyncio
async def test_final_response_from_artifact(store) -> None:
    """final_response referencing a key: the reply takes the artifact content instead of the last verification step's output."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "report", (["full delivery report"], "completed"))
    runner.script("step", "verify", (["validate approve"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        entry="report",
        final_response={"artifact": "report.step_response"},
        steps={
            "report": {
                "provider": "fake",
                "config": "c",
                "routing": [{"when": True, "to": "verify"}],
            },
            "verify": {"provider": "fake", "config": "validate"},
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["response_text"] == "full delivery report"


@pytest.mark.asyncio
async def test_missing_extra_input_is_omitted(store) -> None:
    """A declared key without a value (a first run / rework entry) is omitted from the prompt entirely;
    the job's inputs_json records the missing key (the observability record)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={"a": {"provider": "fake", "config": "c", "extra_inputs": ["ghost"]}},
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    job = (await store.list_jobs_by_turn(turn_id))[0]
    assert "# Additional Input:" not in job["prompt_json"]
    assert json.loads(job["inputs_json"]) == [{"name": "ghost", "present": False}]


@pytest.mark.asyncio
async def test_user_cancel_propagation(store) -> None:
    """User cancellation: advancement stops after the current job's terminal state, the turn is cancelled, and the reply is empty."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)

    await store.update_turn(turn_id, started_at=now_ts())

    class CancellingRunner(FakeRunner):
        async def _execute_once(self, ctx, key):
            outcome = await super()._execute_once(ctx, key)
            # Simulate the cancel API setting the user-cancel flag mid-execution
            if ctx.orchestration is not None:
                ctx.orchestration.user_cancel_requested = True
            return outcome

    runner = CancellingRunner(store)
    runner.script("step", "a", (["A"], "completed"))
    runner.script("step", "b", (["B"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=make_template(),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "cancelled"
    assert row["response_text"] is None

    assert isinstance(row["duration_ms"], int) and row["duration_ms"] >= 0
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["a"]  # b does not execute


@pytest.mark.asyncio
async def test_turn_level_timeout(store) -> None:
    """The turn-level deadline: when the total-duration limit fires, advancement stops and the turn is failed(turn_timeout)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)

    class SlowRunner(FakeRunner):
        async def _execute_once(self, ctx, key):
            outcome = await super()._execute_once(ctx, key)
            await asyncio.sleep(0.5)  # simulate a slow execution (the process in flight)
            return outcome

    runner = SlowRunner(store)
    runner.script("step", "a", (["A"], "completed"))
    runner.script("step", "b", (["B"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(timeout_seconds=0.1)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "turn_timeout"


@pytest.mark.asyncio
async def test_step_level_timeout_closes_mechanically(store) -> None:
    """A step-level timeout: the job wraps up cancelled -> the turn closes failed mechanically
    (v3: job-level failures never route; the declared fallback branch must not fire)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)

    class HangRunner(FakeRunner):
        async def _execute_once(self, ctx, key):
            if key[1] != "a":
                return await super()._execute_once(ctx, key)
            self.executions.append({"kind": key[0], "step": key[1], "prompt": "", "retry": 0})
            if ctx.job_id is not None:
                await self.store.update_job(ctx.job_id, status="running", started_at=now_ts())
            # Simulate an in-flight process: after the step timeout (0.1s) fires, the engine terminates the
            # process and the job wraps up as cancelled at 0.3s (a real baton receives SIGTERM and cancels gracefully)
            await asyncio.sleep(0.3)
            ctx.stop_reason = "cancelled"
            if ctx.job_id is not None:
                await self.store.update_job(ctx.job_id, status="cancelled", finished_at=now_ts())
            return JobOutcome(status="cancelled")

    runner = HangRunner(store)
    runner.script("step", "a", ())
    runner.script("step", "fallback", (["fallback completed"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "timeout_seconds": 0.1,
                "routing": [{"when": True, "to": "fallback"}],
            },
            "fallback": {"provider": "fake", "config": "fallback"},
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "step_cancelled"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["a"]
    assert jobs[0]["status"] == "cancelled"


# ---- Pure functions ----


def test_merge_usage_accumulates_canonical_fields() -> None:
    """Usage merging adds token fields without adding schema and status values."""

    first = build_usage_v2(
        {key: 10 if key == "input_tokens" else 0 for key in TOKEN_KEYS},
        status=USAGE_STATUS_COMPLETE,
        error=None,
    )
    second = build_usage_v2(
        {key: 5 if key == "output_tokens" else 0 for key in TOKEN_KEYS},
        status=USAGE_STATUS_COMPLETE,
        error=None,
    )
    merged = merge_usage(first, second)
    assert merged is not None
    assert merged["usage_schema_version"] == 2
    assert merged["usage_status"] == USAGE_STATUS_COMPLETE
    assert merged["input_tokens"] == 10
    assert merged["output_tokens"] == 5
    assert merged["total_tokens"] == 15
    assert merge_usage(None, None) is None


# ---- C3 review-fix regressions ----


@pytest.mark.asyncio
async def test_loop_check_counts_are_independent_per_watched_step(store) -> None:
    """Loop checks watch per-step iteration counts: two checks on different steps stay
    independent (the successor of the removed per-(step, rule) budgets, Issue #132)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script(
        "step",
        "review",
        (["R1\nVERDICT: requires changes"], "completed"),
        (["R2\nVERDICT: approve"], "completed"),
    )
    runner.script(
        "step",
        "recheck",
        (["C1\nVERDICT: requires changes"], "completed"),
        (["C2\nVERDICT: approve"], "completed"),
    )
    runner.script("step", "final", (["delivery"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    submits = iter(["requires changes", "approve", "requires changes", "approve"])

    def take_submit(step_id, prompt):
        return next(submits)

    runner.submit_value = take_submit

    def verdict_outputs() -> list[dict]:
        return [
            {
                "name": "verdict",
                "format": {"type": "enum", "values": ["approve", "requires changes"]},
            }
        ]

    def verdict_routing(targets: list[str]) -> list[dict]:
        return [
            {
                "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                "to": targets[0],
            },
            {"when": [{"output": "verdict", "op": "match", "value": "approve"}], "to": targets[1]},
        ]

    def loop_check(watch, back, done):
        return {
            "type": "loop_count_detector",
            "watch": watch,
            "limit": 2,
            "routing": [
                {"when": [{"output": "loop", "op": "match", "value": False}], "to": back},
                {"when": [{"output": "loop", "op": "match", "value": True}], "to": done},
            ],
        }

    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": {
                "provider": "fake",
                "config": "review",
                "outputs": verdict_outputs(),
                "routing": verdict_routing(["review_check", "recheck"]),
            },
            "review_check": loop_check("review", "review", "recheck"),
            "recheck": {
                "provider": "fake",
                "config": "reed teal shore frost",
                "outputs": verdict_outputs(),
                "routing": verdict_routing(["recheck_check", "final"]),
            },
            "recheck_check": loop_check("recheck", "recheck", "final"),
            "final": {"provider": "fake", "config": "finalize"},
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # Each watch count is its own: review reworks once (1 < 2, back to review), recheck
    # reworks once likewise — the first loop's count does not bleed into the second
    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("review", 1),
        ("review_check", 1),
        ("review", 2),
        ("recheck", 1),
        ("recheck_check", 1),
        ("recheck", 2),
        ("final", 1),
    ]


@pytest.mark.asyncio
async def test_formatter_provider_reuses_step_provider(store) -> None:
    """The formatter provider: the template-level formatter declares its own (required at write time);
    a step-level format without one reuses the step's own provider. The session-default fallback is
    gone — write time is the only validation point (Issue #201)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["original output"], "completed"))
    runner.script("formatter", "a__formatter", (['```json\n"approve"\n```'], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": {"type": "enum", "values": ["approve"]}}],
            }
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fallback",
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    formatter = [j for j in jobs if j["kind"] == "formatter"][0]
    # The step's own declaration wins; the session default ("fallback") is not consulted
    assert formatter["provider"] == "fake"


@pytest.mark.asyncio
async def test_cancel_during_formatter_wins_over_format_failed(store) -> None:
    """A user cancellation during the formatter execution -> turn cancelled (not format_failed)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)

    class CancelInFormatter(FakeRunner):
        async def _execute_once(self, ctx, key):
            if key[0] == "formatter" and ctx.orchestration is not None:
                ctx.orchestration.user_cancel_requested = True
            return await super()._execute_once(ctx, key)

    runner = CancelInFormatter(store)
    runner.script("step", "a", (["original output"], "completed"))
    runner.script("formatter", "a__formatter", (['```json\n"approve"\n```'], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": {"type": "enum", "values": ["approve"]}}],
            }
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "cancelled"
    assert row["error_code"] is None


@pytest.mark.asyncio
async def test_turn_timeout_during_formatter_wins(store) -> None:
    """The turn timeout firing during the formatter execution -> failed(turn_timeout) (not format_failed)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)

    class SlowFormatter(FakeRunner):
        async def _execute_once(self, ctx, key):
            outcome = await super()._execute_once(ctx, key)
            if key[0] == "formatter":
                await asyncio.sleep(
                    1.0
                )  # the turn's total duration fires while the formatter is in flight
            return outcome

    runner = SlowFormatter(store)
    runner.script("step", "a", (["original output"], "completed"))
    runner.script("formatter", "a__formatter", (['```json\n"approve"\n```'], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        timeout_seconds=0.2,
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": {"type": "enum", "values": ["approve"]}}],
            }
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "turn_timeout"


@pytest.mark.asyncio
async def test_artifact_without_response_fails_artifact_not_found(store) -> None:
    """An artifact declared but the job has no assistant message -> turn failed(artifact_not_found), and no empty artifact is written."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", ([], "completed"))  # no assistant messages at all
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": "origin"}],
            }
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "artifact_not_found"
    assert await store.get_artifact(turn_id, "out") is None
    # The agent finished on its own, but the output processing failed at the
    # missing-response defense: the flag records the goal-not-reached fact for
    # the resume judgment (the completed row must not read as a reached goal)
    jobs = await store.list_jobs_by_turn(turn_id)
    step_job = next(job for job in jobs if job["step_id"] == "a" and job["kind"] == "step")
    assert step_job["status"] == "completed"
    assert step_job["exit_code"] == 0
    assert step_job["output_failed"] == 1


@pytest.mark.asyncio
async def test_attachment_hint_counts_into_prompt_budget(store) -> None:
    """The attachment-appended section and the environment hint both count into the 1 MiB budget
    (W3 review fix + the env-hint injection): the same config executes normally without
    attachments, and with an attachment the combined "prompt + appended section + environment
    hint" goes over the limit -> prompt_assembly_error."""
    # The budget reservation adapts to the actually-sized environment hint (counted into
    # the delivered full text since the env-hint injection): reserve env + half the
    # attachment section, so the control group (base + env hint) stays within the limit
    # and the experimental group (plus the attachment section) goes over. The uri/name are
    # made long (400 chars) so the over-limit signal stays thick.
    env_size = len(f"{ENV_HINT_HEADER}\n{ASYNC_WORK_RULE}".encode()) + len(
        environment_hint_block(
            session_id="cs_e",
            turn_id=new_turn_id(),
            provider="fake",
            server_base_url="http://127.0.0.1:40999",
            step_id="a",
        )["text"].encode("utf-8")
    )
    attach_size = len(
        attachment_hint_blocks(
            [{"type": "resource_link", "uri": "file:///" + "a" * 400, "name": "a" * 400}]
        )[0]["text"].encode("utf-8")
    )
    config = "x" * (1024 * 1024 - 200 - env_size - attach_size // 2)
    template = make_template(
        steps={"a": {"provider": "fake", "config": config}},
    )
    # Control group: no attachment, the base assembly within the limit -> completes normally
    turn_ok = new_turn_id()
    await make_turn(store, "cs_e", turn_ok)
    runner_ok = FakeRunner(store)
    await Engine(store=store, bus=Bus(), runner=runner_ok, manager=None).run_turn(
        turn_id=turn_ok,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    assert (await store.get_turn(turn_ok))["status"] == "completed"
    # Experimental group: the same config + a long-uri attachment; the appended section pushes the combined size over the limit -> failure
    # (make_turn inserts the session row; inserting the same session twice hits the primary key, so switch the session id)
    turn_over = new_turn_id()
    await make_turn(store, "cs_e2", turn_over)
    runner_over = FakeRunner(store)
    await Engine(store=store, bus=Bus(), runner=runner_over, manager=None).run_turn(
        turn_id=turn_over,
        session_id="cs_e2",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[
            {"type": "text", "text": "x"},
            {"type": "resource_link", "uri": "file:///" + "a" * 400, "name": "a" * 400},
        ],
        default_provider="fake",
    )
    row = await store.get_turn(turn_over)
    assert row["status"] == "failed"
    assert row["error_code"] == "prompt_assembly_error"
    assert runner_over.executions == []  # no execution was spawned


def test_orchestration_handle_defaults() -> None:
    """The initial handle flags: not cancelled, not timed out, and an empty context registry."""
    handle = OrchestrationHandle()
    assert handle.user_cancel_requested is False
    assert handle.deadline_exceeded is False
    assert handle.contexts == []


# ---- The consume=once golden loop (design doc §6) ----


@pytest.mark.asyncio
async def test_consume_once_serial_loop_freshness(store) -> None:
    """The eight-hop golden loop: design→review→design→review→human_confirm→design→review→design→review→null.

    review-opinion (string, consume=once) and human-verdict (enum, consume=once)
    are both consume=once entries:
    - design(1): additional input sections are omitted entirely (neither key has a value)
    - design(2): only review-opinion v1 (the first read marks the reader cohort)
    - design(3): only human-verdict (review-opinion v2 was consumed by the human
      banner's snapshot read — the value shown to the confirming human is delivered)
    - design(4): only review-opinion v3 (review(3)'s rewrite re-armed the slot;
      human-verdict stays consumed — the human submit wrote it exactly once)
    """
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    template = make_template(
        entry="design",
        steps={
            "design": {
                "provider": "fake",
                "config": "vale thorn field spring",
                "extra_inputs": ["review-opinion", "human-verdict"],
                "extra_input_titles": {
                    "review-opinion": "Review notes",
                    "human-verdict": "Human decision",
                },
            },
            "review": {
                "provider": "fake",
                "config": "review",
                "extra_inputs": ["design.step_response"],
                "outputs": [
                    {
                        "name": "review-result",
                        "format": {
                            "type": "enum",
                            "values": [
                                "approve",
                                "requires changes",
                                "frost olive linden rain human confirm",
                            ],
                        },
                    },
                    {"name": "review-opinion", "format": {"type": "string"}, "consume": "once"},
                ],
            },
            "human_confirm": {
                "type": "human",
                "config": "please human confirm",
                "extra_inputs": ["review-opinion"],
                "extra_input_titles": {"review-opinion": "Review notes"},
                "outputs": [
                    {
                        "name": "human-verdict",
                        "format": {"type": "enum", "values": ["return for changes", "approve"]},
                        "consume": "once",
                    },
                ],
            },
        },
    )
    template["steps"]["design"]["routing"] = [{"when": True, "to": "review"}]
    template["steps"]["review"]["routing"] = [
        {
            "when": [{"output": "review-result", "op": "match", "value": "requires changes"}],
            "to": "design",
        },
        {
            "when": [
                {
                    "output": "review-result",
                    "op": "match",
                    "value": "frost olive linden rain human confirm",
                }
            ],
            "to": "human_confirm",
        },
        {"when": [{"output": "review-result", "op": "match", "value": "approve"}], "to": "end"},
    ]
    template["steps"]["human_confirm"]["routing"] = [
        {
            "when": [{"output": "human-verdict", "op": "match", "value": "return for changes"}],
            "to": "design",
        },
        {
            "when": [{"output": "human-verdict", "op": "match", "value": "approve"}],
            "to": "end",
        },
    ]
    runner.script(
        "step",
        "design",
        (["design output 1"], "completed"),
        (["design output 2"], "completed"),
        (["design output 3"], "completed"),
        (["design output 4"], "completed"),
    )
    runner.script(
        "step",
        "review",
        (["feedback v1: requires changes"], "completed"),
        (["feedback v2: frost olive linden rain human confirm"], "completed"),
        (["feedback v3: requires changes"], "completed"),
        (["sage ash rain linden: approve"], "completed"),
    )
    # The review formatter submits two values per round in declaration order:
    # the review-result enum first, followed by the review-opinion string.
    runner.script(
        "formatter",
        "review__formatter",
        {"submit": "requires changes"},
        {"submit": "feedback v1: requires changes"},
        {"submit": "frost olive linden rain human confirm"},
        {"submit": "feedback v2: frost olive linden rain human confirm"},
        {"submit": "requires changes"},
        {"submit": "feedback v3: requires changes"},
        {"submit": "approve"},
        {"submit": "sage ash rain linden: approve"},
    )
    task = asyncio.get_running_loop().create_task(
        engine.run_turn(
            turn_id=turn_id,
            session_id="cs_e",
            template=template,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "sage maple dawn sand"}],
            default_provider="fake",
        )
    )
    # Wait until human_confirm has persisted its request and registered its waiter.
    for _ in range(200):
        job = await store.get_waiting_human_job(turn_id)
        if job is not None and engine.has_human_waiter(turn_id):
            break
        await asyncio.sleep(0.01)
    else:
        raise AssertionError("the human job did not enter waiting_human")
    for _ in range(200):
        if engine.has_human_waiter(turn_id):
            break
        await asyncio.sleep(0.01)
    else:
        raise AssertionError("the engine did not register the human waiter")
    # The banner snapshot consumes v2 when the wait begins. Formatted string
    # values are stored as JSON text.
    banner = json.loads(job["waiting_request_json"])
    expected_human_input = {
        "name": "review-opinion",
        "content": '"feedback v2: frost olive linden rain human confirm"',
        "prompt_title": "Review notes",
    }
    assert banner["inputs"] == [expected_human_input]
    assert json.loads(job["inputs_json"]) == [
        {"name": "review-opinion", "present": True, "prompt_title": "Review notes"}
    ]
    records = await store.list_execution_records(job["job_id"])
    assert records[0]["record_type"] == "human_requested"
    assert records[0]["payload"]["inputs"] == [expected_human_input]
    # Reproduce the submit endpoint writes: the verdict uses its declared
    # consume setting, and the engine writes the submitted text to the built-in output.
    await write_artifact(
        store,
        turn_id=turn_id,
        session_id="cs_e",
        name="human-verdict",
        job_id=job["job_id"],
        content=json.dumps("return for changes", ensure_ascii=False),
        formatted=True,
        format_spec={"type": "enum", "values": ["return for changes", "approve"]},
        update_mode="overwrite",
        consume="once",
        created_at=now_ts(),
    )
    assert await store.complete_human_job(job["job_id"], finished_at=now_ts())
    await store.insert_message(
        turn_id=turn_id,
        session_id="cs_e",
        message_id=f"hu_{job['job_id']}",
        role="user",
        origin="human",
        content_blocks=[{"type": "text", "text": "human mist bay shore wind"}],
        content_text="human mist bay shore wind",
        started_at=now_ts(),
        ended_at=now_ts(),
        job_id=job["job_id"],
    )
    assert engine.resolve_human_input(
        turn_id, {"text": "human mist bay shore wind", "verdict": "return for changes"}
    )
    await asyncio.wait_for(task, timeout=10)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed", (row["error_code"], row["error_message"])

    def design_prompts() -> list[str]:
        return [
            e["prompt"] for e in runner.executions if e["kind"] == "step" and e["step"] == "design"
        ]

    prompts = design_prompts()
    assert len(prompts) == 4, prompts
    # design(1): no additional input has a value.
    assert "# Additional Input:" not in prompts[0]
    # design(2): only review-opinion v1 is available.
    assert '# Additional Input: Review notes\n"feedback v1: requires changes"' in prompts[1]
    assert "# Additional Input: Human decision" not in prompts[1]
    # design(3): only human-verdict is available because the banner consumed v2.
    assert '# Additional Input: Human decision\n"return for changes"' in prompts[2]
    assert "# Additional Input: Review notes" not in prompts[2]
    # design(4): review(3) rewrote review-opinion, while human-verdict remains
    # consumed because it was submitted only once.
    assert '# Additional Input: Review notes\n"feedback v3: requires changes"' in prompts[3]
    assert "# Additional Input: Human decision" not in prompts[3]
    # Every entry stores the ordered input snapshot and its configured titles.
    design_jobs = [
        j
        for j in await store.list_jobs_by_turn(turn_id)
        if j["step_id"] == "design" and j["kind"] == "step"
    ]
    assert len(design_jobs) == 4
    assert json.loads(design_jobs[0]["inputs_json"]) == [
        {
            "name": "review-opinion",
            "present": False,
            "prompt_title": "Review notes",
        },
        {
            "name": "human-verdict",
            "present": False,
            "prompt_title": "Human decision",
        },
    ]
    assert json.loads(design_jobs[2]["inputs_json"]) == [
        {
            "name": "review-opinion",
            "present": False,
            "prompt_title": "Review notes",
        },
        {
            "name": "human-verdict",
            "present": True,
            "prompt_title": "Human decision",
        },
    ]

    human_auto = await store.get_artifact(turn_id, "human_confirm.step_response")
    assert human_auto is not None and human_auto["content"] == "human mist bay shore wind"


@pytest.mark.asyncio
@pytest.mark.parametrize("consume", [None, "always", "once"])
async def test_builtin_human_response_loop_consumption(store: Store, consume: str | None) -> None:
    """Two human inputs expire independently across loops; new writes become readable again."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.bind(engine)
    keys = [
        "human_input.step_response",
        "human_more_requirement.step_response",
        "review.step_response",
    ]
    human = {
        "type": "human",
        "config": "feedback",
        "routing": [{"when": True, "to": "design"}],
    }
    if consume is not None:
        human["step_response"] = {"consume": consume}
    template = make_template(
        entry="human_input",
        final_response={"artifact": "human_input.step_response"},
        steps={
            "human_input": dict(human),
            "human_more_requirement": dict(human),
            "design": {
                "provider": "fake",
                "config": "vale thorn field spring",
                "extra_inputs": keys,
                "routing": [{"when": True, "to": "review"}],
            },
            "review": {
                "provider": "fake",
                "config": "review",
                "extra_inputs": ["design.step_response"],
                "outputs": [
                    {
                        "name": "decision",
                        "format": {"type": "enum", "values": ["again", "more", "input", "done"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "decision", "op": "match", "value": "again"}],
                        "to": "design",
                    },
                    {
                        "when": [{"output": "decision", "op": "match", "value": "more"}],
                        "to": "human_more_requirement",
                    },
                    {
                        "when": [{"output": "decision", "op": "match", "value": "input"}],
                        "to": "human_input",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
        },
    )
    runner.script("step", "design", *(([f"D{i}"], "completed") for i in range(6)))
    runner.script("step", "review", *(([f"R{i}"], "completed") for i in range(6)))
    runner.script(
        "formatter",
        "review__formatter",
        *({"submit": value} for value in ["again", "more", "again", "input", "again", "done"]),
    )
    task = asyncio.create_task(
        engine.run_turn(
            turn_id=turn_id,
            session_id="cs_e",
            template=template,
            workdir=".",
            prompt_blocks=[{"type": "text", "text": "request"}],
            default_provider="fake",
        )
    )
    try:
        for index, text in enumerate(["H1", "H2", "H3"]):
            for _ in range(300):
                job = await store.get_waiting_human_job(turn_id)
                if job is not None and engine.has_human_waiter(turn_id):
                    break
                await asyncio.sleep(0.01)
            else:
                raise AssertionError("human step did not enter waiting state")
            assert job["step_id"] == ("human_more_requirement" if index == 1 else "human_input")
            assert await store.complete_human_job(job["job_id"], finished_at=now_ts())
            await store.insert_message(
                turn_id=turn_id,
                session_id="cs_e",
                message_id=f"human_{index}",
                role="user",
                origin="human",
                content_blocks=[{"type": "text", "text": text}],
                content_text=text,
                started_at=now_ts(),
                ended_at=now_ts(),
                job_id=job["job_id"],
            )
            assert engine.resolve_human_input(turn_id, {"text": text})
        await asyncio.wait_for(task, 10)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed", row["error_message"]
    assert (
        row["response_text"] == "H3"
    )  # final_response reads consumed content without consuming again
    prompts = [
        e["prompt"] for e in runner.executions if e["kind"] == "step" and e["step"] == "design"
    ]
    assert len(prompts) == 6
    expected = (
        [("H1", None), (None, None), (None, "H2"), (None, None), ("H3", None), (None, None)]
        if consume == "once"
        else [("H1", None), ("H1", None), ("H1", "H2"), ("H1", "H2"), ("H3", "H2"), ("H3", "H2")]
    )
    design_jobs = [j for j in await store.list_jobs_by_turn(turn_id) if j["step_id"] == "design"]
    for index, (prompt, values, job) in enumerate(zip(prompts, expected, design_jobs, strict=True)):
        snapshot = json.loads(job["inputs_json"])
        for key, value in zip(keys[:2], values, strict=True):
            escaped_key = escape_additional_input_title(key)
            heading = f"# Additional Input: {escaped_key}\n"
            assert (f"{heading}{value}" in prompt) if value else (heading not in prompt)
        assert [item["present"] for item in snapshot[:2]] == [value is not None for value in values]
        if index:
            assert f"# Additional Input: review\\.step\\_response\nR{index - 1}" in prompt
    artifact = await store.get_artifact(turn_id, keys[0])
    assert artifact["consume"] == (consume or "always")
    assert (artifact["consumed_at"] is not None) == (consume == "once")


@pytest.mark.asyncio
async def test_builtin_agent_once_and_detector_loop_independent(store: Store) -> None:
    """Built-in agent and detector responses honor once without changing loop routing values."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["original"], "completed"))
    runner.script("step", "b", (["b"], "completed"))
    runner.script("step", "c", (["c"], "completed"))
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "a",
                "step_response": {"consume": "once"},
                "routing": [{"when": True, "to": "check"}],
            },
            "check": {
                "type": "loop_count_detector",
                "watch": "a",
                "limit": 1,
                "step_response": {"consume": "once"},
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {
                "provider": "fake",
                "config": "b",
                "extra_inputs": ["a.step_response", "check.step_response"],
                "routing": [{"when": True, "to": "c"}],
            },
            "c": {
                "provider": "fake",
                "config": "c",
                "extra_inputs": ["a.step_response", "check.step_response"],
            },
        },
        final_response={"artifact": "a.step_response"},
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir=".",
        prompt_blocks=[{"type": "text", "text": "request"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed", row["error_message"]
    assert row["response_text"] == "original"
    b_prompt, c_prompt = runner.executions[1]["prompt"], runner.executions[2]["prompt"]
    assert "# Additional Input: a\\.step\\_response\noriginal" in b_prompt
    assert "# Additional Input: check\\.step\\_response\ntrue" in b_prompt
    assert "# Additional Input:" not in c_prompt
    assert (await store.get_artifact(turn_id, "check.loop"))["consume"] == "always"


def make_providers_template(candidates: list, *, step_overrides: dict | None = None) -> dict:
    """Make providers template."""
    step = {
        "providers": candidates,
        "config": "do A",
        "routing": [{"when": True, "to": "end"}],
    }
    step.update(step_overrides or {})
    return {"name": "t", "entry": "a", "steps": {"a": step}}


async def run_providers_turn(store: Store, runner, template: dict) -> str:
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    if runner.submit_value is None:
        runner.submit_value = FakeRunner.AUTO_SUBMIT
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    return turn_id


@pytest.mark.asyncio
async def test_provider_switch_on_error_tries_next_candidate(store) -> None:
    """Test that provider switch on error tries next candidate."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": ["first provider gave up"], "status": "error", "error_code": "quota_exceeded"},
        (["second provider finished the step"], "completed"),
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["provider"] for j in jobs] == ["kimi", "codex"]
    first, second = jobs
    assert first["status"] == "error" and first["error_code"] == "quota_exceeded"
    assert first["attempt_no"] == 1 and first["previous_job_id"] is None
    assert second["status"] == "completed"
    assert second["attempt_no"] == 2
    assert second["previous_job_id"] == first["job_id"]
    assert first["iteration"] == second["iteration"] == 1
    assert first["step_id"] == second["step_id"] == "a"

    artifact = await store.get_artifact(turn_id, "a.step_response")
    assert artifact["content"] == "second provider finished the step"

    assert "as the kimi agent" in first["prompt_json"]
    assert "as the codex agent" in second["prompt_json"]


@pytest.mark.asyncio
async def test_provider_switch_on_failed_startup_error(store) -> None:
    """Test that provider switch on failed startup error."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": [], "status": "failed", "error_code": "startup_check_failed"},
        (["recovered"], "completed"),
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["status"] for j in jobs] == ["failed", "completed"]


@pytest.mark.asyncio
async def test_provider_switch_on_unexpected_incomplete(store) -> None:
    """Test that provider switch on unexpected incomplete."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": [], "status": "incomplete"},
        (["done by the second provider"], "completed"),
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["status"] for j in jobs] == ["incomplete", "completed"]


@pytest.mark.asyncio
async def test_provider_no_switch_on_max_tokens_completion(store) -> None:
    """Test that provider no switch on max tokens completion."""
    runner = FakeRunner(store)
    runner.script("step", "a", (["reached the length cap"], "completed"))
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 1 and jobs[0]["provider"] == "kimi"
    assert jobs[0]["attempt_no"] == 1


@pytest.mark.asyncio
async def test_provider_no_switch_on_step_timeout(store) -> None:
    """Test that provider no switch on step timeout."""
    runner = FakeRunner(store)
    runner.script("step", "a", (["too slow"], "cancelled"), (["never runs"], "completed"))
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "step_cancelled"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 1 and jobs[0]["provider"] == "kimi"


@pytest.mark.asyncio
async def test_provider_no_switch_on_user_cancel(store) -> None:
    """Test that provider no switch on user cancel."""

    class CancellingRunner(FakeRunner):
        async def _execute_once(self, ctx, key):
            outcome = await super()._execute_once(ctx, key)
            if ctx.orchestration is not None:
                ctx.orchestration.user_cancel_requested = True
            return outcome

    runner = CancellingRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": [], "status": "error", "error_code": "quota_exceeded"},
        (["never runs"], "completed"),
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "cancelled"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 1 and jobs[0]["provider"] == "kimi"


@pytest.mark.asyncio
async def test_provider_no_switch_on_turn_deadline(store) -> None:
    """Test that provider no switch on turn deadline."""

    class DeadlineRunner(FakeRunner):
        async def _execute_once(self, ctx, key):
            outcome = await super()._execute_once(ctx, key)
            if ctx.orchestration is not None:
                ctx.orchestration.deadline_exceeded = True
            return outcome

    runner = DeadlineRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": [], "status": "error", "error_code": "quota_exceeded"},
        (["never runs"], "completed"),
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 1 and jobs[0]["provider"] == "kimi"


@pytest.mark.asyncio
async def test_provider_all_candidates_failed_lists_every_attempt(store) -> None:
    """Test that provider all candidates failed lists every attempt."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": [], "status": "error", "error_code": "quota_exceeded"},
        {"texts": [], "status": "failed", "error_code": "startup_check_failed"},
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "startup_check_failed"
    message = row["error_message"] or ""
    assert "after 2 provider attempts" in message
    assert "kimi: quota_exceeded" in message
    assert "codex: startup_check_failed" in message
    assert "the orchestration stops (failures bypass routing)" in message
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[1]["attempt_no"] == 2 and jobs[1]["previous_job_id"] == jobs[0]["job_id"]


@pytest.mark.asyncio
async def test_provider_switch_success_feeds_downstream_and_usage(store) -> None:
    """Both provider attempts receive the same input; downstream reads the successful result."""
    runner = FakeRunner(store)
    runner.script("step", "seed", (["stable context"], "completed"))
    runner.script(
        "step",
        "a",
        {"texts": [], "status": "error", "error_code": "quota_exceeded"},
        (["step a done"], "completed"),
    )
    runner.script("step", "b", (["step b saw the artifact"], "completed"))
    template = {
        "name": "t",
        "entry": "seed",
        "steps": {
            "seed": {
                "provider": "fake",
                "config": "Prepare context",
                "routing": [{"when": True, "to": "a"}],
            },
            "a": {
                "providers": [{"provider": "kimi"}, {"provider": "codex"}],
                "config": "do A",
                "extra_inputs": ["seed.step_response"],
                "extra_input_titles": {"seed.step_response": "Stable context"},
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {
                "provider": "fake",
                "config": "do B",
                "extra_inputs": ["a.step_response"],
                "extra_input_titles": {"a.step_response": "Successful provider result"},
                "routing": [{"when": True, "to": "end"}],
            },
        },
    }
    turn_id = await run_providers_turn(store, runner, template)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    attempt_prompts = [
        execution["prompt"]
        for execution in runner.executions
        if execution["kind"] == "step" and execution["step"] == "a"
    ]
    expected_input = "# Additional Input: Stable context\nstable context"
    assert len(attempt_prompts) == 2
    assert all(prompt.count(expected_input) == 1 for prompt in attempt_prompts)
    b_prompt = runner.executions[-1]["prompt"]
    assert "# Additional Input: Successful provider result\nstep a done" in b_prompt
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["seed", "a", "a", "b"]


@pytest.mark.asyncio
async def test_provider_reentry_restarts_from_first_candidate(store) -> None:
    """Test that provider reentry restarts from first candidate."""
    runner = FakeRunner(store)

    runner.script(
        "step",
        "a",
        {"texts": [], "status": "error", "error_code": "quota_exceeded"},
        (["done by the second candidate"], "completed"),
        (["done again by the first candidate"], "completed"),
    )
    template = {
        "name": "t",
        "entry": "loop",
        "steps": {
            "loop": {
                "type": "loop_count_detector",
                "watch": "a",
                "limit": 2,
                "routing": [
                    {
                        "when": [{"output": "loop", "op": "match", "value": False}],
                        "to": "a",
                    },
                    {"when": [{"output": "loop", "op": "match", "value": True}], "to": "end"},
                ],
            },
            "a": {
                "providers": [{"provider": "kimi"}, {"provider": "codex"}],
                "config": "do A",
                "routing": [{"when": True, "to": "loop"}],
            },
        },
    }
    turn_id = await run_providers_turn(store, runner, template)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed", row["error_message"]
    jobs = await store.list_jobs_by_turn(turn_id)
    step_jobs = [j for j in jobs if j["step_id"] == "a"]
    assert [j["provider"] for j in step_jobs] == ["kimi", "codex", "kimi"]
    assert [j["iteration"] for j in step_jobs] == [1, 1, 2]
    assert [j["attempt_no"] for j in step_jobs] == [1, 2, 1]
    assert step_jobs[2]["previous_job_id"] is None


@pytest.mark.asyncio
async def test_provider_formatter_uses_successful_provider(store) -> None:
    """Test that provider formatter uses successful provider."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": [], "status": "error", "error_code": "quota_exceeded"},
        (["the value"], "completed"),
    )
    runner.submit_value = FakeRunner.AUTO_SUBMIT
    template = make_providers_template(
        [{"provider": "kimi"}, {"provider": "codex"}],
        step_overrides={
            "outputs": [{"name": "v", "format": {"type": "enum", "values": ["the value", "other"]}}]
        },
    )
    turn_id = await run_providers_turn(store, runner, template)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed", row["error_message"]
    formatter_jobs = [j for j in await store.list_jobs_by_turn(turn_id) if j["kind"] == "formatter"]
    assert len(formatter_jobs) == 1
    assert formatter_jobs[0]["provider"] == "codex"


@pytest.mark.asyncio
async def test_provider_step_timeout_deadline_carries_across_attempts(store) -> None:
    """Test that provider step timeout deadline carries across attempts."""

    class TimedRunner(FakeRunner):
        """Timed Runner."""

        async def _execute_once(self, ctx, key):
            if ctx.provider == "kimi":
                await asyncio.sleep(0.2)
            return await super()._execute_once(ctx, key)

    runner = TimedRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": [], "status": "error", "error_code": "quota_exceeded"},
        (["second attempt"], "completed"),
    )
    template = make_providers_template(
        [{"provider": "kimi"}, {"provider": "codex"}],
        step_overrides={"timeout_seconds": 0.25},
    )
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit

    timeouts_seen: list[float | None] = []
    original_run_with_timeout = engine._run_with_step_timeout

    async def spying_run_with_timeout(jctx, decider, timeout_seconds):
        timeouts_seen.append(timeout_seconds)
        return await original_run_with_timeout(jctx, decider, timeout_seconds)

    engine._run_with_step_timeout = spying_run_with_timeout  # noqa: SLF001
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed", row["error_message"]
    assert len(timeouts_seen) == 2
    assert timeouts_seen[0] is not None and timeouts_seen[0] <= 0.25

    assert timeouts_seen[1] is not None and timeouts_seen[1] < 0.15


@pytest.mark.asyncio
async def test_provider_single_format_writes_attempt_fields(store) -> None:
    """Test that provider single format writes attempt fields."""
    runner = FakeRunner(store)
    runner.script("step", "a", (["done"], "completed"))
    template = {
        "name": "t",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "do A",
                "routing": [{"when": True, "to": "end"}],
            }
        },
    }
    turn_id = await run_providers_turn(store, runner, template)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 1
    assert jobs[0]["provider"] == "fake"
    assert jobs[0]["attempt_no"] == 1
    assert jobs[0]["previous_job_id"] is None


@pytest.mark.asyncio
async def test_provider_switch_appends_continuation_note(store) -> None:
    """Test that provider switch appends continuation note."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": [], "status": "error", "error_code": "quota_exceeded"},
        (["done by the second provider"], "completed"),
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    first_prompt_blocks = json.loads(jobs[0]["prompt_json"])
    second_prompt_blocks = json.loads(jobs[1]["prompt_json"])

    assert "# Continuation Note" not in first_prompt_blocks[0]["text"]
    assert first_prompt_blocks[0]["text"].startswith("# Current Turn Input")

    assert second_prompt_blocks[0]["text"].startswith("# Current Turn Input")
    note_index = next(
        index
        for index, block in enumerate(second_prompt_blocks)
        if block["text"].startswith("# Continuation Note")
    )
    assert 0 < note_index < len(second_prompt_blocks) - 2
    note = second_prompt_blocks[note_index]["text"]

    assert "The previous provider, kimi, stopped before completing this step (step a)" in note
    assert "quota_exceeded" in note
    assert f"Its job ID is {jobs[0]['job_id']}" in note

    assert f"GET /api/sessions/cs_e/turns/{turn_id} " in f" {note}" or (
        f"/api/sessions/cs_e/turns/{turn_id}" in note
    )
    assert f"/api/sessions/cs_e/turns/{turn_id}/jobs/{jobs[0]['job_id']}" in note
    assert f"/api/sessions/cs_e/turns/{turn_id}/messages" in note
    assert f"/api/sessions/cs_e/turns/{turn_id}/snapshot" in note
    assert f"/api/sessions/cs_e/turns/{turn_id}/events?after_seq=0&limit=200" in note

    assert "returns 401, do not retry it" in note
    assert "do not repeat completed actions without checking" in note


@pytest.mark.asyncio
async def test_provider_continuation_note_counts_into_prompt_budget(store) -> None:
    """Test that provider continuation note counts into prompt budget."""
    from podium.conductor.renderer import render_continuation_note

    turn_id = new_turn_id()
    env_size = len(
        environment_hint_block(
            session_id="cs_e",
            turn_id=turn_id,
            provider="codex",
            server_base_url="",
            step_id="a",
        )["text"].encode("utf-8")
    )
    note_size = len(
        render_continuation_note(
            previous_provider="kimi",
            error_summary="quota_exceeded",
            previous_job_id=new_job_id(),
            session_id="cs_e",
            turn_id=turn_id,
            step_id="a",
            server_base_url="",
        )["text"].encode("utf-8")
    )

    config = "x" * (1024 * 1024 - 1000 - env_size - note_size // 2)
    template = make_providers_template(
        [{"provider": "kimi"}, {"provider": "codex"}],
        step_overrides={"config": config},
    )
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": [], "status": "error", "error_code": "quota_exceeded"},
        (["never runs"], "completed"),
    )
    turn_id = await run_providers_turn(store, runner, template)
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "prompt_assembly_error"

    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 1 and jobs[0]["provider"] == "kimi"


@pytest.mark.asyncio
async def test_provider_summaries_kept_on_late_step_timeout(store) -> None:
    """Test that provider summaries kept on late step timeout."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": [], "status": "error", "error_code": "quota_exceeded"},
        (["too slow"], "cancelled"),
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "step_cancelled"
    message = row["error_message"] or ""
    assert "after 1 provider attempt" in message
    assert "kimi: quota_exceeded" in message


@pytest.mark.parametrize(
    "budget,success_at", [(n, success) for n in range(3) for success in [*range(n + 1), None]]
)
@pytest.mark.asyncio
async def test_formatter_checks_every_attempt_and_keeps_one_job(
    store: Store, budget: int, success_at: int | None
) -> None:
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["source text"], "completed"))
    runner.script(
        "formatter",
        "a__formatter",
        *[
            {
                "texts": [],
                "status": "completed",
                "submit": 1 if attempt == success_at else "invalid",
            }
            for attempt in range(budget + 1)
        ],
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None, submit_grace_seconds=0.001)
    runner.on_submit = engine.resolve_output_submit
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "Extract a number",
                "format_retries": budget,
                "outputs": [{"name": "number", "format": {"type": "number"}}],
            }
        }
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir=".",
        prompt_blocks=[{"type": "text", "text": "input"}],
        default_provider="fake",
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 2
    formatter = jobs[1]
    executions = [item for item in runner.executions if item["kind"] == "formatter"]
    expected_retries = budget if success_at is None else success_at
    assert len(executions) == expected_retries + 1
    assert formatter["format_retry_count"] == expected_retries
    assert formatter["status"] == ("failed" if success_at is None else "completed")
    if success_at is None:
        assert formatter["error_code"] == "output_format_error"
    assert not engine._submit_waiters


# ---- step_type persistence (schema v23: the template step kind at creation) ----


@pytest.mark.asyncio
async def test_step_type_marks_agent_and_leaves_formatter_unset(store) -> None:
    """An agent step job carries step_type='agent'; the formatter job stays NULL
    (kind='formatter' already identifies it, and the serializer prefers kind)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "solo", (["answer"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    runner.submit_value = "approve"
    template = make_template(
        entry="solo",
        steps={
            "solo": {
                "provider": "fake",
                "config": "answer",
                "outputs": [
                    {"name": "verdict", "format": {"type": "enum", "values": ["approve", "reject"]}}
                ],
            }
        },
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [(j["step_id"], j["kind"], j["step_type"]) for j in jobs] == [
        ("solo", "step", "agent"),
        ("solo", "formatter", None),
    ]


@pytest.mark.asyncio
async def test_step_type_marks_for_each_jobs(store) -> None:
    """Every entry of a for_each step writes step_type='for_each' (each entry is
    its own job row; the type comes from the template branch, not the provider)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.submit_value = {"plan": ["one", "two"]}
    runner.script("step", "plan", (["tasks"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    template = {
        "name": "items",
        "entry": "plan",
        "steps": {
            "plan": {
                "provider": "fake",
                "config": "frost plum fir elm task",
                "outputs": [
                    {"name": "todos", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [{"when": True, "to": "each"}],
            },
            "each": {
                "type": "for_each",
                "items": "todos",
                "routing": [
                    {"when": [{"output": "has_item", "op": "match", "value": True}], "to": "echo"},
                    {"when": [{"output": "has_item", "op": "match", "value": False}], "to": "end"},
                ],
            },
            "echo": {
                "provider": "fake",
                "config": "handle current item",
                "routing": [{"when": True, "to": "each"}],
            },
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    # The plan step's list output runs its formatter (kind identifies it, no
    # step_type); two list items: each runs twice with an item and once
    # exhausted (N+1 evaluations), echo runs once per item
    assert [(j["step_id"], j["kind"], j["step_type"]) for j in jobs] == [
        ("plan", "step", "agent"),
        ("plan", "formatter", None),
        ("each", "step", "for_each"),
        ("echo", "step", "agent"),
        ("each", "step", "for_each"),
        ("echo", "step", "agent"),
        ("each", "step", "for_each"),
    ]


@pytest.mark.asyncio
async def test_step_type_marks_loop_count_detector_jobs(store) -> None:
    """A loop_count_detector job writes step_type='loop_count_detector' (the
    engine-side evaluation branch is the type fact, same as its provider)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "review", (["V1"], "completed"), (["V2"], "completed"))
    runner.script("step", "manual", (["human report"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    runner.submit_value = {"review": "requires changes"}
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": verdict_review_step(),
            "loop_check": detector_step("review", 2, "review", "manual"),
            "manual": {"provider": "fake", "config": "human report"},
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed", (row.get("error_code"), row.get("error_message"))
    jobs = await store.list_jobs_by_turn(turn_id)
    step_types = {(j["step_id"], j["kind"]): j["step_type"] for j in jobs}
    assert step_types[("review", "step")] == "agent"
    assert step_types[("review", "formatter")] is None
    assert step_types[("loop_check", "step")] == "loop_count_detector"
    assert step_types[("manual", "step")] == "agent"


@pytest.mark.asyncio
async def test_builtin_jobs_record_their_computation(store) -> None:
    """A for_each / loop_count_detector job writes its computation as a
    builtin_completed record together with the completed state: the actual
    input parameters and the computed output (for_each keeps the current item
    only, the detector keeps the count it computed)."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.submit_value = {"plan": ["one"]}
    runner.script("step", "plan", (["tasks"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    template = {
        "name": "items",
        "entry": "plan",
        "steps": {
            "plan": {
                "provider": "fake",
                "config": "frost plum fir elm task",
                "outputs": [
                    {"name": "todos", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [{"when": True, "to": "each"}],
            },
            "each": {
                "type": "for_each",
                "items": "todos",
                "routing": [
                    {"when": [{"output": "has_item", "op": "match", "value": True}], "to": "echo"},
                    {"when": [{"output": "has_item", "op": "match", "value": False}], "to": "end"},
                ],
            },
            "echo": {
                "provider": "fake",
                "config": "handle current item",
                "routing": [{"when": True, "to": "each"}],
            },
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    each_records = []
    for job in jobs:
        if job["step_id"] != "each":
            continue
        records = await store.list_execution_records(job["job_id"])
        assert [(r["record_index"], r["record_type"]) for r in records] == [
            (1, "builtin_completed")
        ]
        each_records.append(records[0]["payload"])
    # Two list entries: the first has the item, the last is exhausted
    assert [p["step_type"] for p in each_records] == ["for_each", "for_each"]
    assert [p["inputs"] for p in each_records] == [
        [{"name": "todos", "version": each_records[0]["inputs"][0]["version"]}],
        [{"name": "todos", "version": each_records[0]["inputs"][0]["version"]}],
    ]
    assert [p["output"]["has_item"] for p in each_records] == [True, False]
    assert each_records[0]["output"]["item"] == "one"
    assert each_records[0]["output"]["index"] == 0
    assert each_records[1]["output"]["index"] == 1


@pytest.mark.asyncio
async def test_detector_job_records_the_actual_count(store) -> None:
    """The loop_count_detector's builtin_completed record keeps the watch
    parameters and the count this entry computed — reads never recompute it."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "review", (["V1"], "completed"), (["V2"], "completed"))
    runner.script("step", "manual", (["human report"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    runner.submit_value = {"review": "requires changes"}
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": verdict_review_step(),
            "loop_check": detector_step("review", 2, "review", "manual"),
            "manual": {"provider": "fake", "config": "human report"},
        },
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    checks = [job for job in jobs if job["step_id"] == "loop_check"]
    assert len(checks) == 2
    payloads = []
    for job in checks:
        records = await store.list_execution_records(job["job_id"])
        assert len(records) == 1 and records[0]["record_type"] == "builtin_completed"
        payloads.append(records[0]["payload"])
    assert all(p["step_type"] == "loop_count_detector" for p in payloads)
    assert all(p["inputs"] == [{"watch": "review", "limit": 2, "round_base": 0}] for p in payloads)
    assert [p["output"]["count"] for p in payloads] == [1, 2]
    assert [p["output"]["reached"] for p in payloads] == [False, True]
